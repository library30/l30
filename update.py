#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check, apply or reverse an app-only release on a guided L30 installation."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from install import (COMPOSE, ENV, ROOT, STATE, check_ready, clear_overrides,
                     guided_settings, output, run)

RELEASE = STATE / "release.json"
SERVICES = {"l30-backend": "backend", "frontend": "frontend", "nginx": "."}


def stop(message):
    raise SystemExit("Update paused. " + message)


def save(state):
    # Preserve the recovery point across interruptions, including partial tag changes.
    with tempfile.NamedTemporaryFile(mode="w", dir=RELEASE.parent, delete=False) as handle:
        json.dump(state, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(handle.name, RELEASE)


def validate_target(current, target):
    # Accept a local release tag or a full commit ID, never a moving branch.
    if not re.fullmatch("[0-9a-f]{40}", target):
        run("git", "check-ref-format", "refs/tags/" + target)
        target = "refs/tags/" + target
    revision = output("git", "rev-parse", "--verify", "--end-of-options", target + "^{commit}")
    if not re.fullmatch("[0-9a-f]{40}", current):
        stop("Invalid installed revision.")
    if revision == current:
        stop("This release is already active.")
    run("git", "merge-base", "--is-ancestor", current, revision)
    files = output("git", "diff", "--no-renames", "--name-only", "-z", current, revision, "--")
    for name in files.rstrip("\0").split("\0"):
        if name.startswith(("backend/app/models/", "backend/app/core/database", "backend/app/seeds/")):
            stop(f"{name} requires a reviewed migration plan.")
        if not (name.startswith(("frontend/", "backend/app/", "backend/tests/", "nginx/", "public/", "docs/"))
                or name.endswith(".md")):
            stop(f"{name} requires a manual update. No services changed.")
    return revision


def image_id(name):
    image = output("docker", "image", "inspect", "--format", "{{.Id}}", name)
    if not re.fullmatch("sha256:[0-9a-f]{64}", image):
        stop("Docker did not return a valid image ID.")
    return image


def running(project):
    images = {}
    for service in SERVICES:
        cid = output(*COMPOSE, "ps", "-q", service)
        if not cid:
            stop(f"{service} is not running.")
        tag = project + "-" + service
        actual = output("docker", "inspect", "--format", "{{.Image}}", cid)
        if actual != image_id(tag):
            stop(f"{service} has an unexpected image. Check for manual changes.")
        images[service] = actual
    return images


def build(project, revision):
    with tempfile.TemporaryDirectory(dir=STATE) as directory:
        source = Path(directory) / "source"
        source.mkdir()
        archive = Path(directory) / "source.tar"
        run("git", "archive", "--format=tar", "-o", str(archive), revision)
        # Keep staging private, but preserve read access inside non-root images.
        run("tar", "-xf", str(archive), "-C", str(source), umask=0o022)
        services = {
            name: {"image": f"{project}-{name}:candidate",
                   "build": {"context": str(source / folder)}}
            for name, folder in SERVICES.items()
        }
        override = Path(directory) / "build.json"
        override.write_text(json.dumps({"services": services}))
        run(*COMPOSE, "-f", str(override), "build", *SERVICES)
        return {name: image_id(config["image"]) for name, config in services.items()}


def retain(project, images):
    for name, image in images.items():
        run("docker", "image", "tag", image, f"{project}-{name}:saved-{image[7:19]}")


def activate(project, release):
    images = release["images"]
    if set(images) != set(SERVICES):
        stop("Incomplete image set.")
    for image in images.values():
        if not re.fullmatch("sha256:[0-9a-f]{64}", image) or image_id(image) != image:
            stop("A saved image is missing.")
    for name, image in images.items():
        run("docker", "image", "tag", image, project + "-" + name + ":latest")
    run(*COMPOSE, "up", "-d", "--no-deps", "--no-build", "--pull", "never",
        "--force-recreate", "--wait", "--wait-timeout", "420", *SERVICES)
    if running(project) != images:
        stop("The running images do not match the requested release.")


def recover(project, state):
    try:
        activate(project, state["active"])
        check_ready()
    except (OSError, subprocess.CalledProcessError, ValueError, SystemExit, KeyboardInterrupt):
        stop("Recovery could not be verified. Keep the saved images and run ./update.py recover after fixing the error.")
    save({key: value for key, value in state.items() if key != "pending"})
    print("Restored and verified the previous app images.")


def switch(project, state, target):
    pending = {**state, "pending": target}
    save(pending)
    try:
        activate(project, target)
        check_ready()
    except (OSError, subprocess.CalledProcessError, ValueError, SystemExit, KeyboardInterrupt) as error:
        print(f"Release failed ({error}). Restoring the previous app.")
        recover(project, pending)
        stop("The requested release was not activated.")
    save({"active": target, "previous": state["active"]})
    print("Verified active release", target["revision"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    for cmd in ("check", "apply"):
        sub = commands.add_parser(cmd)
        sub.add_argument("target", help="Trusted local release tag or full commit ID")
    for cmd in ("status", "rollback", "recover"):
        commands.add_parser(cmd)
    args = parser.parse_args()
    os.chdir(ROOT)
    os.umask(0o077)
    if (Path(".env.prod").exists() or not STATE.is_dir()
            or any(path.is_symlink() for path in (ENV, STATE, RELEASE, ROOT / "branding.json"))):
        stop("Use a guided source installation in its original directory.")
    with (STATE / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            stop("Another installation or recovery is running.")
        clear_overrides()
        project, trial = guided_settings()
        if RELEASE.exists():
            state = json.loads(RELEASE.read_text())
        else:
            if not (STATE / "base").exists():
                stop("No recorded source revision. Follow the manual update guide.")
            state = {"active": {"revision": (STATE / "base").read_text().strip()}}
        for key in ("active", "previous", "pending"):
            if key in state:
                print(key.capitalize(), state[key]["revision"])
        if args.command == "status":
            return
        if "pending" in state:
            if args.command != "recover":
                stop("An interrupted switch needs ./update.py recover.")
            return recover(project, state)
        if args.command == "recover":
            stop("No interrupted switch.")
        active = state["active"]
        if args.command == "rollback":
            if "previous" not in state:
                stop("No saved release.")
            retain(project, active["images"])
            return switch(project, state, state["previous"])

        revision = validate_target(active["revision"], args.target)
        if output("git", "rev-parse", "HEAD") != (STATE / "base").read_text().strip():
            stop("The original installation checkout moved. Review it before updating.")
        if output("git", "status", "--porcelain"):
            stop("Local edits found. Keep them separate from the installed checkout.")
        check_ready()
        images = running(project)
        if active.get("images", images) != images:
            stop("Running images differ from the saved release.")
        print("Eligible app release", revision)
        if trial:
            print("Trial installation. No database backup. Use fictional data only.")
        if args.command == "check":
            return
        active["images"] = images
        candidate = build(project, revision)
        if not trial:
            run("./scripts/automated-backup.sh")
        if running(project) != images:
            stop("Services changed during the build.")
        retain(project, images)
        switch(project, state, {"revision": revision, "images": candidate})


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as error:
        stop(f"{error}. Check ./update.py status before retrying.")

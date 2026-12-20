#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Install an isolated, private L30 distribution from a trusted source checkout."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".l30-install"
ENV = ROOT / ".env"
RECIPIENT = STATE / "recipient"
COMPOSE = ["docker", "compose", "--env-file", ".env", "-f", "docker-compose.dist.yml"]
URL = "http://localhost:8081"


def stop(message):
    raise SystemExit("Installation paused. " + message)


def run(*cmd, **kwargs):
    return subprocess.run(cmd, text=True, check=True, **kwargs)


def output(*cmd):
    return run(*cmd, stdout=subprocess.PIPE).stdout.strip()


def prerequisites(packages, trial):
    if packages:
        if (platform.system() != "Linux" or platform.freedesktop_os_release().get("ID") != "ubuntu"
                or os.geteuid() != 0):
            stop("Package installation requires root on Ubuntu. See INSTALL.md.")
        needed = ["ca-certificates", "curl", "openssl"]
        if not trial:
            needed += ["age", "cron"]
        if not shutil.which("docker"):
            needed += ["docker.io", "docker-compose-v2"]
        elif subprocess.run(["docker", "compose", "version"], capture_output=True).returncode:
            stop("Install Compose v2 for your existing Docker engine using INSTALL.md Step 2.")
        run("apt-get", "update")
        run("apt-get", "install", "-y", "--no-remove", *needed)
        run("systemctl", "enable", "--now", "docker")
        if not trial:
            run("systemctl", "enable", "--now", "cron")

    for tool in ["docker", "openssl", "curl"] + ([] if trial else ["age", "crontab", "systemctl"]):
        if not shutil.which(tool):
            stop(f"Missing {tool}. On Ubuntu run ./install.py --install-deps as root or see INSTALL.md.")
    if "--wait-timeout" not in output("docker", "compose", "up", "--help"):
        stop("Update Docker Compose to a version with up --wait-timeout.")
    run("docker", "info", "--format", "{{.ServerVersion}}", stdout=subprocess.DEVNULL)
    if not trial:
        run("systemctl", "is-active", "--quiet", "cron")


def ask(value, prompt):
    if value is None:
        if not sys.stdin.isatty():
            stop("Missing information. Run ./install.py --help for unattended options.")
        value = input(prompt)
    return value.strip()


def configure(args):
    name = ask(args.name, "Library name: ")
    domain = ask(args.domain, "Library domain, without https:// (e.g. books.example.org): ").lower()
    email = ask(args.email, "Public contact email: ")
    host = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
    if not name or len(name) > 255 or not name.isprintable():
        stop("Enter a library name of 1 to 255 printable characters.")
    if len(domain) > 249 or not re.fullmatch(host, domain):
        stop("Enter just the domain, such as books.example.org.")
    if (len(email) > 254 or not re.fullmatch(r"[a-z0-9_+.-]{1,64}@" + host, email, re.I)
            or ".." in email or email.startswith(".") or ".@" in email):
        stop("Check the public email address.")
    key = None
    if not args.trial:
        key = ask(args.backup_recipient, "Public age backup key (age1… from a separate computer): ")
        if not re.fullmatch("age1[a-z0-9]{58}", key):
            stop("Supply a public age recipient. Keep the private key off this server.")
        run("age", "-r", key, input="", stdout=subprocess.DEVNULL)
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 8081))
        except PermissionError:
            stop("Allow a local listener on 127.0.0.1 port 8081 and retry.")
        except OSError:
            stop("Port 8081 is busy. Leave the existing service running and use a free host.")

    project = "l30-" + secrets.token_hex(6)
    # Generate privately, then publish complete files without replacing existing settings.
    with tempfile.TemporaryDirectory(dir=STATE) as folder:
        staging = Path(folder)
        for file in ("setup.sh", ".env.dist", "branding.json.example"):
            shutil.copy2(file, staging)
        run("bash", "setup.sh", "--name", name, "--domain", domain, "--email", email,
            cwd=staging, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        with (staging / ".env").open("a") as env:
            env.write(f"\nCOMPOSE_PROJECT_NAME={project}\nL30_CONTAINER_PREFIX={project}\nL30_GUIDED_INSTALL=true\n")
            if key:
                RECIPIENT.write_text(key + "\n")
                env.write(f'BACKUP_AGE_RECIPIENTS_FILE="{RECIPIENT}"\n')
        if not Path("branding.json").exists():
            os.link(staging / "branding.json", "branding.json")
        (STATE / "project").write_text(project)
        os.link(staging / ".env", ENV)


def schedule():
    # Use the installing user's crontab, preserving unrelated jobs and variables.
    result = subprocess.run(["crontab", "-l"], capture_output=True, text=True,
                            env={**os.environ, "LC_ALL": "C"})
    if result.returncode and not (result.returncode == 1 and "no crontab for" in result.stderr):
        stop("Could not read the backup schedule. Existing jobs were left alone.")
    command = shlex.quote(str(ROOT / "scripts/automated-backup.sh"))
    log = shlex.quote(str(ROOT / "backups/backup.log"))
    line = f"0 2 * * * {command} >> {log} 2>&1"
    if line not in result.stdout.splitlines():
        run("crontab", "-", input=result.stdout.rstrip("\n") + "\n" + line + "\n")
    if line not in output("crontab", "-l").splitlines():
        stop("Could not verify the nightly backup schedule.")
    print("Encrypted database backup saved. Nightly backups run at 02:00 server time.")
    print("Keep an off-site copy. Save .env and uploads separately and test a restore before using real records.")


def probe(path):
    return output("curl", "-q", "--noproxy", "*", "-fsS", "--max-time", "15",
                  "--retry", "3", "--retry-connrefused", URL + path)


def check_ready():
    # A healthy web server can still be missing a table used late in the wizard.
    required = ("users", "library_systems", "branches", "system_settings", "library_branding",
                "organization_features", "ai_configurations", "catalog_items", "item_copies",
                "circulation_policy", "checkouts")
    sql = "SELECT " + ", ".join(f"'{table}'::regclass" for table in required)
    run(*COMPOSE, "exec", "-T", "database", "sh", "-c",
        'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"',
        "check-schema", sql, stdout=subprocess.DEVNULL)
    status = json.loads(probe("/api/v1/setup/status"))
    if (not isinstance(status, dict) or type(status.get("setup_required")) is not bool
            or 'id="root"' not in probe("/welcome")):
        stop("The library did not answer the setup checks. See INSTALL.md.")
    return status


def clear_overrides():
    # Compose gives inherited variables precedence over .env. Use only this installation's values.
    for key in list(os.environ):
        if key.startswith(("COMPOSE_", "L30_", "BACKUP_")) or key == "ALLOW_UNENCRYPTED_BACKUP":
            del os.environ[key]
    for line in Path(".env.dist").read_text().splitlines():
        if re.match(r"^[A-Z0-9_]+=", line):
            os.environ.pop(line.split("=", 1)[0], None)


def guided_settings():
    marker = STATE / "project"
    if not marker.is_file() or not re.fullmatch("l30-[0-9a-f]{12}", marker.read_text()):
        stop("Existing .env left intact. Use the manual guide for this installation.")
    project = marker.read_text()
    lines = ENV.read_text().splitlines()
    if not {f"COMPOSE_PROJECT_NAME={project}", f"L30_CONTAINER_PREFIX={project}",
            "L30_GUIDED_INSTALL=true"}.issubset(lines):
        stop("Settings do not match this guided installation.")
    trial = not any(line.startswith("BACKUP_AGE_RECIPIENTS_FILE=") for line in lines)
    if trial == RECIPIENT.exists() or (not trial and f'BACKUP_AGE_RECIPIENTS_FILE="{RECIPIENT}"' not in lines):
        stop("The backup recipient and saved settings no longer match. Restore the original files.")
    if any("=CHANGE_ME" in line for line in lines if not line.startswith("#")):
        stop("Restore the complete .env before restarting this installation.")
    return project, trial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-deps", action="store_true", help="Install Ubuntu packages and enable services as root")
    parser.add_argument("--domain")
    parser.add_argument("--name")
    parser.add_argument("--email")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--backup-recipient", help="Public age1… recipient for nightly database backups")
    mode.add_argument("--trial", action="store_true", help="Fictional data only, without backups")
    args = parser.parse_args()
    os.chdir(ROOT)
    if any(c in str(ROOT) for c in '\r\n%"$\\'):
        stop("Use a simple installation path such as /opt/l30.")
    if any(Path(p).is_symlink() for p in (ENV, STATE, "branding.json", ".env.prod")) or Path(".env.prod").exists():
        stop("Use a separate checkout without production settings or linked configuration files.")
    STATE.mkdir(mode=0o700, exist_ok=True)
    lock = (STATE / "lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stop("Another installer is running here.")
    release = STATE / "release.json"
    if release.exists() and "pending" in json.loads(release.read_text()):
        stop("Finish the interrupted app switch with ./update.py recover first.")
    fresh = not ENV.exists()
    trial = args.trial
    marker = STATE / "project"
    if fresh and marker.exists():
        stop("The original .env is missing. Restore it before restarting this installation.")
    if not fresh:
        _, trial = guided_settings()
        if any([args.domain, args.name, args.email, args.backup_recipient]) or (args.trial and not trial):
            stop("Run ./install.py with no library details to resume using your saved settings.")
    elif not args.trial and not args.backup_recipient and sys.stdin.isatty():
        trial = input("Type TRIAL for fictional data only, or press Enter for encrypted backups: ").strip() == "TRIAL"

    clear_overrides()
    print("Checking Docker and installation tools…", flush=True)
    prerequisites(args.install_deps, trial)
    os.umask(0o077)
    if fresh:
        configure(args)
        # Record only a clean source revision. A source archive has no Git history.
        if (ROOT / ".git").exists() and shutil.which("git") and not output("git", "status", "--porcelain"):
            (STATE / "base").write_text(output("git", "rev-parse", "HEAD"))
    if not trial and not RECIPIENT.is_file():
        stop("Restore the original public backup recipient before continuing.")
    run(*COMPOSE, "config", "--quiet")
    print("Starting five private services. The first build takes several minutes.", flush=True)
    run(*COMPOSE, "up", "-d", "--build" if fresh else "--no-recreate", "--wait", "--wait-timeout", "600")
    status = check_ready()
    if trial:
        print("Trial only. Backups are off. Use fictional records only.")
    else:
        if not (STATE / "backup-tested").exists():
            run("./scripts/automated-backup.sh")
            (STATE / "backup-tested").touch()
        schedule()
    print("If connected by SSH, open a second terminal on your computer and run")
    print("ssh -N -L 8081:127.0.0.1:8081 YOUR_SSH_DESTINATION")
    if status["setup_required"]:
        print(f"Open {URL}/welcome and choose Set Up My Library. Keep access private until setup is complete.")
    else:
        print(f"Open {URL}/login to sign in. If setup was interrupted, return to /setup.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError, EOFError) as error:
        tool = error.cmd[0] if isinstance(error, subprocess.CalledProcessError) else type(error).__name__
        stop(f"{tool} failed. Check the message above and INSTALL.md. Retry with ./install.py.")

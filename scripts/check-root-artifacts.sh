#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
set -euo pipefail

# Read the Git index so a local check and CI inspect the same snapshot.
root=$(git rev-parse --show-toplevel)
cd "$root"
exec python3 - <<'PY'
import os
import re
import subprocess
import sys

def git(*args):
    return subprocess.check_output(["git", *args])

paths = {os.fsdecode(p) for p in git("ls-files", "-z").split(b"\0") if p}
allow = ".root-artifact-whitelist"
allowed = set(git("show", ":" + allow).decode().splitlines()) if allow in paths else set()
root = re.compile(r"SUMMARY|VERIFICATION|ANALYSIS|REPORT|DELIVERABLE|CHECKLIST", re.I)
handoff = re.compile(
    r"(^|/)(\.claude/|CLAUDE\.md$|.*(IMPLEMENTATION_SUMMARY|ARCHITECTURE_DIAGRAM|"
    r"CONSOLIDATION_CHANGES|START_HERE)\.(md|txt)$|setup-claude-skills\.sh$)", re.I,
)
failed = False
for path in sorted(paths):
    if handoff.search(path) or ("/" not in path and root.search(path) and path not in allowed):
        print(f"{path}: internal handoff or report")
        failed = True

# Report only the location. Source lines can contain unrelated private data.
rules = r"(feedback|project|reference|user)_l30_[[:alnum:]_]+|claude(\.md|/| memo|(-code-review)?\.yml)|docs/superpowers/"
scan = subprocess.run(
    ["git", "grep", "--cached", "-I", "-i", "-n", "-z", "-E", "-e", rules, "--"],
    stdout=subprocess.PIPE,
)
if scan.returncode not in (0, 1):
    sys.exit("Source scan failed. Check git grep and the repository index.")
# Exempt only the patterns that keep private files out of the distribution.
for record in scan.stdout.split(b"\n"):
    if not record:
        continue
    path, number, content = record.decode(errors="replace").split("\0", 2)
    if path == "scripts/check-root-artifacts.sh" and content.startswith(("rules = ", "    r\"", "    if path ", "        \"")):
        continue
    if path in {".gitignore", ".dockerignore"} and content.strip() in {
        ".claude/worktrees/", ".claude/", "CLAUDE.md", "docs/superpowers/",
    }:
        continue
    print(f"{path}:{number}: replace the private reference with a public explanation")
    failed = True
if failed:
    sys.exit(1)
print("Repository artifact hygiene: clean.")
PY

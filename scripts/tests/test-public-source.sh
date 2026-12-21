#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
set -euo pipefail
check="$(cd "$(dirname "$0")/.." && pwd)/check-root-artifacts.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
git init -q
mkdir -p docs staff
echo 'A class on ChatGPT and Claude' > docs/workshop.md
echo '# Morning shift' > staff/shift_handoff.py
git add .
bash "$check"
reject() {
    if bash "$check" > "$tmp/output" 2>&1; then
        echo "Unexpected success for $1"
        exit 1
    fi
    grep -Fq "$1" "$tmp/output" || { cat "$tmp/output"; exit 1; }
}
printf '# note\n# feedback_%s_sample\n' l30 >> staff/shift_handoff.py
git add staff
echo '# uncommitted replacement' > staff/shift_handoff.py
reject 'staff/shift_handoff.py:3'
git add staff
name=CLAUDE
touch "docs/$name.md"
git add docs
reject "docs/$name.md"
git rm --cached -q "docs/$name.md"
echo 'Read the developer instructions in' "$name.md" > docs/guide.md
git add docs/guide.md
reject 'docs/guide.md:1'
git rm --cached -q docs/guide.md
touch STATUS_REPORT.md
git add STATUS_REPORT.md
reject STATUS_REPORT.md
git rm --cached -q STATUS_REPORT.md
bash "$check"
mkdir bin
printf '#!/bin/sh\nexit 2\n' > bin/git
chmod +x bin/git
if PATH="$tmp/bin:$PATH" bash "$check" >/dev/null 2>&1; then
    echo 'Failed scanner reported success'
    exit 1
fi

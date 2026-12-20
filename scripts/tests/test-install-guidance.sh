#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
set -eu
cd "$(dirname "$0")/../.."
page=frontend/src/pages/InstallPage.tsx
for instruction in './install.py' 'https://github.com/library30/l30.git' './setup.sh' 'docker compose -f docker-compose.dist.yml up -d --build' 'http://localhost:8081'; do
    grep -Fq "$instruction" README.md
    grep -Fq "$instruction" "$page"
done
if grep -Eq 'l30-dist.git|cp .env.example|docker compose (pull|up|exec)|automatic SSL' "$page"; then exit 1; fi

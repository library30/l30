#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Standalone integration drill. Only disposable containers, no live library data.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
tmp=$(mktemp -d /tmp/l30-check5.XXXXXXXX)
tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
cp update.py install.py rollback.sh .env.dist .gitignore "$tmp"
mkdir -p "$tmp/scripts/lib"
cp scripts/lib/{backup-compose,daily-restore}.sh "$tmp/scripts/lib"
cp scripts/automated-backup.sh "$tmp/scripts/"
cd "$tmp"
git init -q
git config user.email test@cedar.example
git config user.name Trial
unset COMPOSE_PROJECT_NAME COMPOSE_FILE COMPOSE_PROFILES
project=l30-$(openssl rand -hex 6)
mkdir .l30-install backend frontend nginx
printf '%s' "$project" > .l30-install/project
age-keygen -o "$tmp/.l30-install/key" 2>/dev/null
age-keygen -y .l30-install/key > .l30-install/recipient
cat > .env <<ENV
COMPOSE_PROJECT_NAME=$project
L30_CONTAINER_PREFIX=$project
L30_GUIDED_INSTALL=true
BACKUP_AGE_RECIPIENTS_FILE="$tmp/.l30-install/recipient"
POSTGRES_PASSWORD=$(openssl rand -hex 22)
ENV
cat > docker-compose.dist.yml <<'YAML'
services:
  database:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      POSTGRES_USER: test
      POSTGRES_DB: books
    tmpfs: /var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U test -d books"]
      interval: 1s
  l30-backend:
    build: ./backend
  frontend:
    build: ./frontend
  nginx:
    build: .
    ports: ["127.0.0.1::80"]
YAML
# Keep the loopback port stable during Compose recreations.
port=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
sed "s/1::80/1:$port:80/" docker-compose.dist.yml > compose.tmp
mv compose.tmp docker-compose.dist.yml
cat > Dockerfile <<'DOCKER'
FROM nginx:alpine
COPY nginx/ /usr/share/nginx/html/
HEALTHCHECK --interval=1s --timeout=2s CMD curl -fsS http://127.0.0.1/ || exit 1
DOCKER
for svc in backend frontend; do echo 'FROM nginx:alpine' > "$svc/Dockerfile"; done
mkdir -p nginx/api/v1/setup
echo '{"setup_required":false}' > nginx/api/v1/setup/status
echo '<div id="root">one</div>' > nginx/welcome
echo '*' > .dockerignore
echo '!nginx/' >> .dockerignore
chmod -R a+rX nginx
git add .
git commit -qm base
git rev-parse HEAD > .l30-install/base
dc() { docker compose -f docker-compose.dist.yml "$@"; }
cleanup() {
    dc down --timeout 2 --rmi local >/dev/null 2>&1 || return 1
    rm -rf "$tmp"
}
trap cleanup EXIT
dc up -d --build --wait --wait-timeout 90
sql() { dc exec -T database psql -Atq -v ON_ERROR_STOP=1 -U test -d books -c "$1"; }
for t in users library_systems branches system_settings library_branding organization_features ai_configurations catalog_items item_copies circulation_policy checkouts; do sql "create table $t (id int)"; done
sql "insert into checkouts values (1)"
db=$(dc ps -q database)
echo '<div id="root">two</div>' > nginx/welcome
chmod a+r nginx/welcome
git commit -qam two
git tag two
echo 'broken page' > nginx/welcome
git commit -qam broken
git tag broken
git checkout -q --detach "$(cat .l30-install/base)"
updater() { python3 -c "import install; install.URL='http://localhost:$port'; import update; update.main()" "$@"; }
page() { curl -fsS "http://localhost:$port/welcome" | grep -q "$1"; }
updater check two
page one
updater apply two
page two
sql "insert into checkouts values (2)"
BACKUP_AGE_IDENTITY_FILE="$tmp/.l30-install/key" ./rollback.sh --verify
updater rollback
page one
[[ $(sql 'select count(*) from checkouts') = 2 ]]
if updater apply broken; then exit 1; fi
page one
[[ $(sql 'select count(*) from checkouts') = 2 ]]
[[ $(dc ps -q database) = "$db" ]]
updater status
echo 'PASS Docker update, recovery drill, rollback and automatic failure recovery with loans intact'

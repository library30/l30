#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Real pg_dump/psql and age, with a private, socket-only disposable database.
# Docker is stubbed so this can never target an existing Compose stack.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d /tmp/l30-test.XXXXXXXX)
cleanup() {
    if [[ -f "$tmp/pg/postmaster.pid" ]]; then
        pg_ctl -D "$tmp/pg" -m immediate -w stop >/dev/null || return 1
    fi
    rm -rf "$tmp"
}
trap cleanup EXIT
mkdir -p "$tmp/library fork/scripts/lib" "$tmp/bin"
cd "$tmp/library fork"
cp "$root"/{.env.dist,setup.sh,branding.json.example,rollback.sh,docker-compose.{prod,dist}.yml} .
cp "$root/scripts/automated-backup.sh" scripts/
cp "$root"/scripts/lib/*.sh scripts/lib/
cat > "$tmp/bin/docker" <<'STUB'
#!/usr/bin/env bash
set -eu
echo "$*" >> "$PGHOST/calls"
[[ $1 = compose ]] || exit 10
shift
while [[ $1 = --env-file || $1 = -f ]]; do shift 2; done
case "$1" in
    config) grep '^BACKUP_' .env || true ;;
    exec)
        [[ $2 = -T && $3 = database ]] || exit 11
        shift 3
        if [[ $1 == pg_dump && ${FAIL_DUMP:-} == yes ]]; then echo partial; exit 1; fi
        exec "$@" ;;
    ps) printf 'l30-backend\nfrontend\nnginx\n' ;;
    stop|start) echo "$1" >> "$PGHOST/services" ;;
    *) exit 12 ;;
esac
STUB
chmod +x "$tmp/bin/docker"
export PATH="$tmp/bin:$PATH" PGHOST="$tmp" PGUSER=librarian POSTGRES_USER=librarian POSTGRES_DB=town_library
unset PGDATABASE PGSERVICE PGPORT BACKUP_AGE_IDENTITY_FILE BACKUP_AGE_RECIPIENTS_FILE ALLOW_UNENCRYPTED_BACKUP
unset BACKUP_WEBHOOK_URL BACKUP_S3_BUCKET BACKUP_RCLONE_REMOTE
name='Arts & Sciences | "East" Library'
./setup.sh --name "$name" --domain books.example --email admin@books.example >/dev/null
python3 - "$name" <<'PY'
import json,sys
from pathlib import Path
assert json.loads(Path('branding.json').read_text())['library_name']==sys.argv[1]
assert 'LIBRARY_NAME='+sys.argv[1] in Path('.env').read_text().splitlines()
PY
echo 'LIBRARY_NOTE=$(touch should-not-run)' >> .env
if scripts/automated-backup.sh > "$tmp/refusal" 2>&1; then exit 1; fi
test ! -e should-not-run
grep -q 'Refusing to write unencrypted' "$tmp/refusal"
initdb -D "$tmp/pg" -U "$PGUSER" -A trust >/dev/null
pg_ctl -D "$tmp/pg" -l "$tmp/pg.log" -o "-k $tmp -c listen_addresses=''" -w start >/dev/null
createdb "$POSTGRES_DB"
sql() { psql -X -Atq -v ON_ERROR_STOP=1 -d "$POSTGRES_DB" -c "$1"; }
sql "CREATE TABLE users(id int); CREATE TABLE checkouts(id int); CREATE TABLE catalog_items(id int); CREATE TABLE books(title text); INSERT INTO books VALUES ('Lantern');"
ALLOW_UNENCRYPTED_BACKUP=1 scripts/automated-backup.sh
grep -q docker-compose.dist.yml "$tmp/calls"
if FAIL_DUMP=yes ALLOW_UNENCRYPTED_BACKUP=1 scripts/automated-backup.sh; then exit 1; fi
[[ $(find backups/daily -type f | wc -l) -eq 1 ]]
mkdir -p backups/database
cp backups/daily/*.sql.gz backups/database/lsc_database_legacy.sql.gz
./rollback.sh --list > "$tmp/list"
grep -q lsc_database_legacy "$tmp/list"
grep -q l30_backup_ "$tmp/list"
age-keygen -o "$tmp/key" 2>/dev/null
age-keygen -y "$tmp/key" > "$tmp/recipients"
echo "BACKUP_AGE_RECIPIENTS_FILE=$tmp/recipients" >> .env
sleep 1
scripts/automated-backup.sh
sql 'DELETE FROM books'
if ./rollback.sh --latest <<< ROLLBACK; then exit 1; fi
test ! -e "$tmp/services"
export BACKUP_AGE_IDENTITY_FILE="$tmp/key"
./rollback.sh --verify
[[ $(sql 'SELECT count(*) FROM books') = 0 ]]
[[ $(sql "SELECT count(*) FROM pg_database WHERE datname LIKE 'l30_restore_%'") = 0 ]]
test ! -e "$tmp/services"
./rollback.sh --latest <<< ROLLBACK
[[ $(sql 'SELECT title FROM books') = Lantern ]]
[[ $(cat "$tmp/services") = $'stop\nstart' ]]
sleep 1
printf 'CREATE TABLE books(title text);\ninvalid sql;\n' | gzip > backups/daily/l30_backup_broken.sql.gz
if ./rollback.sh --verify; then exit 1; fi
./rollback.sh --verify "$(basename "$(find backups/daily -name '*.age' -print -quit)")"
if ./rollback.sh --verify ../not-an-archive; then exit 1; fi
if ./rollback.sh --latest <<< ROLLBACK; then exit 1; fi
[[ $(sql 'SELECT title FROM books') = Lantern ]]
[[ $(cat "$tmp/services") = $'stop\nstart' ]]
sleep 1
touch backups/database/lsc_database_legacy.sql.gz
sql 'DELETE FROM books'
if ./rollback.sh --latest <<< CANCEL; then exit 1; fi
[[ $(sql 'SELECT count(*) FROM books') = 0 ]]
./rollback.sh --restore lsc_database_legacy.sql.gz <<< ROLLBACK
[[ $(sql 'SELECT title FROM books') = Lantern ]]
[[ $(sql "SELECT count(*) FROM pg_database WHERE datname LIKE 'l30_previous_%'") = 2 ]]
[[ $(sql "SELECT count(*) FROM pg_database WHERE datname LIKE 'l30_restore_%'") = 0 ]]
echo "PASS: installer, backup policy, encrypted restore, and failed restore isolation"

#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# No daemon, real Compose parsing, real age encryption, isolated cron and HTTP.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export test_dir="$tmp" real_docker
real_docker="$(command -v docker)"
mkdir -p "$tmp/bin" "$tmp/my library/scripts/lib"
cd "$tmp/my library"
cp "$root"/{setup.sh,.env.dist,branding.json.example,docker-compose.dist.yml} .
cp "$root/scripts/automated-backup.sh" scripts/
cp "$root/scripts/lib/backup-compose.sh" scripts/lib/
cat > "$tmp/bin/python" <<'SH'
#!/bin/sh
echo "$*" >> "$test_dir/boot"
if [ "$1" = scripts/init_db.py ] && [ -f "$test_dir/fail" ]; then exit 1; fi
SH
chmod +x "$tmp/bin/python"
for cmd in gunicorn sleep; do ln -s python "$tmp/bin/$cmd"; done
export PATH="$tmp/bin:$PATH"
L30_GUIDED_INSTALL=true SKIP_SEEDS=true bash "$root/backend/entrypoint.sh" >/dev/null
grep -q init_db.py "$tmp/boot"
if grep -q 'seeds.cli' "$tmp/boot"; then echo 'Guided installs ran sample branch bootstrap'; exit 1; fi
touch "$tmp/fail"
if L30_GUIDED_INSTALL=true bash "$root/backend/entrypoint.sh" >"$tmp/failed-init" 2>&1; then exit 1; fi
grep -q "Database initialization failed" "$tmp/failed-init"
cp "$root/install.py" .
# Exercise the fresh Ubuntu package plan without changing the host.
python3 - <<'PYTHON'
from unittest.mock import patch, call
import install
with patch("install.platform.system", return_value="Linux"), \
     patch("install.platform.freedesktop_os_release", return_value={"ID": "ubuntu"}), \
     patch("install.os.geteuid", return_value=0), \
     patch("install.shutil.which", side_effect=[None] + ["installed"] * 6), \
     patch("install.output", return_value="--wait-timeout"), patch("install.run") as run:
    install.prerequisites(True, False)
    assert run.call_args_list[0] == call("apt-get", "update")
    assert {"docker.io", "docker-compose-v2", "cron", "age", "--no-remove"} <= set(run.call_args_list[1].args)
    run.assert_any_call("systemctl", "enable", "--now", "docker")
    run.assert_any_call("systemctl", "enable", "--now", "cron")
PYTHON
cat > "$tmp/bin/docker" <<'SH'
#!/bin/bash
set -eu
echo "$*" >> "$test_dir/calls"
case "$*" in
  'info'*) exit 0 ;;
  *'version'*) echo '2.40.3' ;;
  *'up --help'*) echo '--wait-timeout' ;;
  *'config '*) exec "$real_docker" "$@" ;;
  *' up '*) [[ ! -e "$test_dir/fail" ]] ;;
  *'printenv POSTGRES_USER'*) echo l30 ;;
  *'printenv POSTGRES_DB'*) echo l30_library ;;
  *psql*) [[ ! -e "$test_dir/incomplete-schema" ]] ;;
  *pg_dump*) [[ ! -e "$test_dir/fail-backup" ]] || exit 8; echo 'SELECT 481;' ;;
  *) exit 20 ;;
esac
SH
cat > "$tmp/bin/curl" <<'SH'
#!/bin/sh
case "$*" in
  *setup/status*) cat "$test_dir/status";;
  *welcome*) echo '<html><div id="root"></div></html>';;
  *) exit 1;;
esac
SH
cat > "$tmp/bin/crontab" <<'SH'
#!/bin/sh
case "$1" in
  -l) cat "$test_dir/cron" ;;
  -) cat > "$test_dir/cron" ;;
  *) exit 1 ;;
esac
SH
printf '#!/bin/sh\nexit 0\n' > "$tmp/bin/systemctl"
chmod +x "$tmp"/bin/*
age-keygen -o "$tmp/key" 2>/dev/null
public=$(age-keygen -y "$tmp/key")
printf '0 1 * * * /existing\n' > "$tmp/cron"
args=(--name 'Cedar & Pines' --email desk@cedar.example --domain cedar.example)
installer() {
  python3 - "$@" <<'PYTHON'
import runpy
from unittest.mock import patch
with patch("socket.socket.bind") as bind:
    runpy.run_path("install.py", run_name="__main__")
PYTHON
}
reject() {
  if installer "$@" > "$tmp/log" 2>&1; then echo 'Unexpected success'; exit 1; fi
  ! grep -q 'http://localhost:8081' "$tmp/log" || exit 1
}
reject "${args[@]}" --backup-recipient age1invalid
reject "${args[@]}" --trial --domain https://cedar.example/
reject "${args[@]}" --trial --email bad
[[ ! -e .env ]]
echo 'EXISTING=1' > .env
reject "${args[@]}" --trial
grep -qx EXISTING=1 .env
mv .env "$tmp/previous"
reject "${args[@]}" --backup-recipient "$public"
grep -q ' up .*--wait' "$tmp/calls" || { cat "$tmp/log"; exit 1; }
cp .env "$tmp/before"
mv "$tmp/fail" "$tmp/recovered"
echo '<html>not an API</html>' > "$tmp/status"
reject
echo '{"setup_required":true}' > "$tmp/status"
touch "$tmp/incomplete-schema"
reject
mv "$tmp/incomplete-schema" "$tmp/fixed-schema"
touch "$tmp/fail-backup"
reject
if grep -q automated-backup "$tmp/cron"; then exit 1; fi
mv "$tmp/fail-backup" "$tmp/backup-recovered"
installer > "$tmp/result"
grep -q 'http://localhost:8081' "$tmp/result"
cmp .env "$tmp/before"
grep -q '/existing' "$tmp/cron"
grep -q 'automated-backup.sh' "$tmp/cron"
age -d -i "$tmp/key" backups/daily/*.age | gzip -dc | grep -q 'SELECT 481'
"$real_docker" compose -f docker-compose.dist.yml config --format json | python3 -c '
import json,sys
c=json.load(sys.stdin)
assert c["name"].startswith("l30-")
assert all(v["container_name"].startswith(c["name"]+"-") for v in c["services"].values())
assert c["services"]["l30-backend"]["environment"]["L30_GUIDED_INSTALL"]=="true"
assert c["services"]["nginx"]["ports"][0]["host_ip"]=="127.0.0.1"
'
echo '{"setup_required":false}' > "$tmp/status"
installer > "$tmp/result"
grep -q 'login' "$tmp/result"
[[ $(grep -c automated-backup.sh "$tmp/cron") == 1 ]]
cmp .env "$tmp/before"
mv .env "$tmp/saved-environment"
reject "${args[@]}" --trial
[[ ! -e .env ]]
cmp "$tmp/before" "$tmp/saved-environment"
mkdir "$tmp/trial"
cp setup.sh .env.dist branding.json.example docker-compose.dist.yml install.py "$tmp/trial"
cd "$tmp/trial"
cp "$root/.gitignore" .
git init -q
git add .
git -c user.name=Test -c user.email=test@cedar.example commit -qm original
echo '{"setup_required":true}' > "$tmp/status"
installer "${args[@]}" --trial > "$tmp/trial.log"
grep -qi 'fictional' "$tmp/trial.log"
[[ ! -e backups ]]
[[ $(cat .l30-install/base) = "$(git rev-parse HEAD)" ]]
echo '{"pending":{}}' > .l30-install/release.json
reject
grep -q 'update.py recover' "$tmp/log"
echo 'PASS guided installation, safe retry, private startup, encrypted backup, schedule and trial'

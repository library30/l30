#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -R frontend/index.html frontend/public "$tmp/"
cd "$tmp"
name='Arts & "Books" </script> $&'
export L30_LIBRARY_NAME="$name" L30_PUBLIC_URL=https://cedar.example
node "$root/frontend/scripts/prepare-library.mjs"
python3 - <<'PY'
import html, json, os, re
from pathlib import Path
for file in ['index.html','public/robots.txt','public/sitemap.xml','public/sitemap-pages.xml','public/.well-known/security.txt']:
    data = Path(file).read_text()
    assert 'https://cedar.example' in data and 'l30.org' not in data, file
page = Path('index.html').read_text()
assert 'data-website-id' not in page and 'fictional' not in page
name = os.environ['L30_LIBRARY_NAME']
assert html.escape(name) in page
graph = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1])
assert graph['@graph'][0]['name'] == name
assert json.loads(Path('public/manifest.json').read_text())['name'] == name
PY
if L30_PUBLIC_URL='https://cedar.example/path' node "$root/frontend/scripts/prepare-library.mjs" 2>/dev/null; then exit 1; fi

cp "$root"/{setup.sh,.env.dist,branding.json.example,docker-compose.dist.yml} .
./setup.sh --domain cedar.example --name "$name" --email desk@cedar.example >/dev/null
python3 - <<'PY'
import json, os, subprocess
from pathlib import Path
branding = json.loads(Path('branding.json').read_text())
for field in ["address_line1", "address_line2", "phone", "city", "state", "zip_code"]:
    assert branding[field] == "", field
for role in ['contact','privacy','indie','giving','events','print','makerspace']:
    assert branding[role + '_email'] == 'desk@cedar.example', role
assert Path('branding.json').stat().st_mode & 0o004
assert not Path('.env').stat().st_mode & 0o077
services = json.loads(subprocess.check_output(
    ['docker','compose','-f','docker-compose.dist.yml','config','--format','json']))['services']
args = services['frontend']['build']['args']
assert args['L30_SELF_HOSTED'] == 'true'
# Compose escapes literal dollars when exporting a reusable configuration.
assert args['L30_LIBRARY_NAME'].replace('$$', '$') == os.environ['L30_LIBRARY_NAME']
assert args['L30_PUBLIC_URL'] == os.environ['L30_PUBLIC_URL']
assert args['VITE_TURNSTILE_SITE_KEY'] == 'disabled' and not args['VITE_SENTRY_DSN']
assert services['l30-backend']['environment']['DOMAIN'] == args['L30_PUBLIC_URL']
assert any(v['target'] == '/app/branding.json' and v['read_only'] for v in services['l30-backend']['volumes'])
PY

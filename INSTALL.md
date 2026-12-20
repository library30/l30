<!--
  SPDX-FileCopyrightText: 2026 Luminary Nerds
  SPDX-License-Identifier: AGPL-3.0-or-later
-->
# Install L30 on a Sunday Afternoon

A practical guide for librarians who want to run their own library system.
No programming required. You need a computer, an internet connection, and
about 2 hours.

## What you are setting up

L30 is a complete library management system: catalog, circulation, patron
accounts, events, reading programs, and more. It runs on a server (a
computer that stays on) and your patrons access it through a web browser.

## What you need

- A server running Ubuntu 22.04 or 24.04 (a $20/month VPS from DigitalOcean,
  Hetzner, or Linode works fine. 2 CPU, 4 GB RAM minimum.)
- A domain name pointing to your server (like yourlibrary.org)
- SSH access to your server (your VPS provider will give you this)
- About 2 hours on a quiet Sunday

Everything builds from the source code in this repository -- there is no
separate download and nothing to compile by hand. Docker does the building.

## Guided installation

Start with a dedicated Ubuntu server, Python 3, Git and a trusted copy of
this repository. Keep port 8081 free. The first build needs internet
access. For a remote server, use the SSH connection in Step 1. Download
the code as in Step 4. Run the following from the repository directory.

**Trying it out with fictional records?** On a computer that already has
Docker running with Compose v2, OpenSSL and curl, run

```bash
./install.py --trial
```

The trial skips backups. Keep it private and use a separate fresh install
for real records.

**Setting up a library?** Create an age recovery key on a separate,
trusted computer with age installed. Run `age-keygen -o l30-recovery.key`
once. Store that private file securely off the server. Copy only the
public key starting with `age1` to the installer. You can display it
again with `age-keygen -y l30-recovery.key`.

On a fresh Ubuntu server, use a root-owned checkout such as `/opt/l30`
and run as root

```bash
./install.py --install-deps
```

This permits Ubuntu package installation and starts Docker and cron at
boot. If your Ubuntu package sources lack Docker Compose v2, follow Step 2
and run the command again. With Docker, Compose v2, OpenSSL, curl, age
and cron already running or installed, use `./install.py` as the account
that will run the backups. Use the same account for retries.

1. Enter the library name, domain and public contact email. For encrypted
   backups, paste the public key when prompted.
2. Wait for five services, the browser page and the setup API to respond.
   The installer creates a separate Docker project, generates private
   settings and initializes the database. It leaves public access closed.
3. For a remote server, follow [First boot on a private connection](#first-boot-on-a-private-connection).
   On the same computer, open <http://localhost:8081/welcome>.
4. Choose **Set Up My Library**. Follow [Check out your first book](#check-out-your-first-book).
   Configure public HTTPS separately in Step 7.

For a library installation, check the encrypted database archive in
`backups/daily/`. The installer schedules the existing backup script in
your crontab for 02:00 server time. Review `backups/backup.log` after the
first scheduled run. Store off-site copies and protect uploads and
`.env` separately. [Test a restore](SELF_HOSTING.md#backups) before
importing real records.

### Updates and recovery

For a guided Git installation, run `./update.py status` to see the
recorded version. See [guided app updates](SELF_HOSTING.md#guided-app-updates)
before installing a release. Use `./update.py rollback` for an app problem.
For a database problem, [verify a backup](SELF_HOSTING.md#rehearse-a-daily-restore)
before deciding whether to replace records.

### If installation stops

Keep the checkout, `.env`, `.l30-install/` and Docker volumes together.
After correcting the reported problem, run `./install.py` again without
library details. It keeps existing secrets and resumes the same project.
If no settings were written, repeat the original command. For an existing
manual installation, follow the manual steps below. Never overwrite a
library's settings to retry.

Use `docker compose -f docker-compose.dist.yml ps` to see which services
are ready. For startup errors, use
`docker compose -f docker-compose.dist.yml logs --tail 50 l30-backend`.
Keep logs private. A ready server still needs a founding administrator.

## Manual installation

## Step 1: Connect to your server

Open Terminal (Mac) or PowerShell (Windows) and connect:

```
ssh root@your-server-ip
```

Your VPS provider gave you the IP address when you created the server.

## Step 2: Install Docker

Copy and paste these commands one at a time:

```
apt update && apt upgrade -y
apt install -y ca-certificates curl gnupg git
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | tee /etc/apt/sources.list.d/docker.list > /dev/null
apt update
apt install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
```

Verify it worked:

```
docker --version
```

You should see something like "Docker version 27.x.x".

## Step 3: Set up a firewall

```
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable
```

Type "y" when it asks to confirm. This allows SSH, web traffic, and
nothing else. L30's own containers bind only to the loopback interface
(127.0.0.1), so the database and cache are never reachable from the
internet regardless.

## Step 4: Download L30

```
cd /opt
git clone https://github.com/library30/l30.git l30
cd l30
```

## Step 5: Configure your library

Run the setup script. It generates all your secrets automatically and asks
for your library name, domain, and contact email:

```
./setup.sh
```

You can also pass values directly:

```
./setup.sh --domain yourlibrary.org --email admin@yourlibrary.org --name "Your Library Name"
```

Setup creates `.env` and `branding.json`. Keep `.env` private and back it up
securely. **Use a monitored public inbox for `--email`.** Setup uses it for
outgoing mail and public contacts, including privacy and security reports.
Set separate departmental addresses in `branding.json` if needed. Enter the public
phone and address in the browser wizard. Fresh installations leave them blank
until you supply them.

The backend reads `branding.json` at startup. This file contains public
information only. Environment settings take precedence over file defaults,
and saved dashboard values override those defaults. After editing the file,
recreate the backend with
`docker compose -f docker-compose.dist.yml up -d --force-recreate l30-backend`.
When upgrading an older install, check the file first. If missing, copy
`branding.json.example` to `branding.json` and fill in your details. Make
the public file readable by the container with `chmod 644 branding.json`.

For a name or address change, update `LIBRARY_NAME` and `FRONTEND_URL` in
`.env` and keep the dashboard, domain and CORS settings consistent. Rebuild
the frontend with `docker compose -f docker-compose.dist.yml up -d --build frontend`
to refresh search previews, the app manifest and sitemaps.

The manual GitHub production workflow is separate from this installation.
It targets `docker-compose.prod.yml` and stays disabled until a maintainer
sets the repository variable `L30_ENABLE_DEPLOY=true`. It also requires
`L30_DEPLOY_URL` (HTTPS origin without a trailing slash), `L30_DEPLOY_PATH`
(absolute server directory) and the deployment SSH secrets. Review that
server configuration before enabling it.

## Step 6: Start the system

```
docker compose -f docker-compose.dist.yml up -d --build
```

The first run builds everything from source and takes 10-15 minutes.
Later restarts take seconds.

Check that all containers are running:

```
docker compose -f docker-compose.dist.yml ps
```

You should see 5 services: database, redis, l30-backend, frontend, nginx.
Wait until all show "healthy" (this can take 2-3 minutes after the build
finishes), then confirm the system answers:

```
curl http://127.0.0.1:8081/api/v1/health
```

### First boot on a private connection

Keep the site private while you create the first administrator. On your
own computer, open a second terminal and replace the SSH destination
below with the one you used in Step 1.

```bash
ssh -N -L 8081:127.0.0.1:8081 root@yourlibrary.org
```

Leave that terminal open. Visit http://localhost:8081 in your browser.
For a real installation, choose **Set Up My Library**. Use the demo
option only on an isolated test system with fictional data.

**Explore Demo** loads a complete fictional library (Little Schitt Creek:
about 2,000 catalog items, patrons, staff, events, active checkouts) and
unlocks the site immediately, so you can try everything before
configuring anything. See "Demo logins" below for the accounts to use.
To switch from demo to a real install afterwards, wipe the stack and
start over: `docker compose -f docker-compose.dist.yml down -v` destroys
all demo data, and the next `up -d` boots fresh.

**Set Up My Library** brings in the library name and public email you
entered during installation. Check the short name, add your public phone
and address, and create a private administrator login. Pick a feature
preset, colors and welcome text. Choose **Save and open staff dashboard**.

If saving stops after account creation, retry in the same tab. If you
closed the tab, open `/setup` and sign in with the administrator account
you created. Review the settings again before saving.

### Check out your first book

Keep the site private for this check. Use fictional records on a test
installation. A checkout creates a real loan in that installation.

1. On the staff dashboard (`/staff/admin`), review loan periods and renewals.
2. In **Cataloging**, choose **Add Item**. Save the title and author.
   Find the title in the results and note its **Catalog item ID**.
3. In **Inventory**, add a physical copy using that ID. Scan or type
   the barcode on the book.
4. In **Patrons**, register the borrower.
5. Choose **Record your first checkout** on the dashboard. Scan the
   library card and book barcode. Check the due date on the screen.

Return to the dashboard to see your progress. You can invite other staff
later. If you refresh the browser and get a sign-in prompt, use your
administrator account.

### Demo logins

Demo accounts use per-role passwords in the form `demo-2026-<role>`. The
seeded staff roster is fixed, so these work on any fresh demo:

| Try out | Log in as | Password |
|---------|-----------|----------|
| A patron | `marcus.fitzgerald1@example.org` | `demo-2026-patron` |
| Front-desk staff | `priya.nakamura@littleschittcreek.example.org` | `demo-2026-staff` |
| A library admin | `helena.vogt@littleschittcreek.example.org` | `demo-2026-admin` |
| The director | `derek.whitfield@littleschittcreek.example.org` | `demo-2026-director` |

The other seeded patrons (about 60) use the same `demo-2026-patron`
password (`demo-2026-kid` for under-13 accounts); browse the patrons list
from any staff account to see them.

Two optional env vars adjust this. Both live in `.env` and are read when
the backend starts, so set them before `up -d` (or recreate the backend
after changing them):

- `DEMO_LOGIN_PASSWORD` replaces the `demo-2026` base with your own
  value. **Do this on any internet-facing demo** -- the passwords above
  are public knowledge, straight from this file.
- `DEMO_SUPERADMIN_PASSWORD` opts in to a full-access super-admin demo
  account (`avery.sinclair@littleschittcreek.example.org`). Without it,
  no super-admin demo login exists at all -- secure by default.

## Feature presets

Partway through the setup wizard you'll be asked to pick a feature preset.
This turns whole feature areas on or off at once so you aren't starting from
a blank, everything-disabled system (or an overwhelming one with every
module lit up). You can change individual features later from the admin
dashboard — the preset is just a starting point.

| Preset | What it turns on | Best for |
|--------|-------------------|----------|
| `barebones` | The minimum to run circulation: front desk, print hold slips, hold trap cards, email notifications. Everything else (events, community features, gamification, processing queue, etc.) stays off. | Testing a fork, or a very small operation that only needs check-in/checkout. |
| `small_library` | Front desk, collection management, community features, events, email + in-app notifications, processing queue, print hold slips, hold trap cards. | Most single-branch public libraries — circulation plus the day-to-day extras, without the full admin surface area. |
| `full` | Every feature flag in the system. | Libraries that want everything available immediately and will disable what they don't use. |

The exact field-by-field definitions live in
`backend/app/api/v1/organization_features.py` (`PRESETS`).

Close the tunnel with Ctrl+C when setup is complete. Keep demo installations
private. Before importing real records, follow the [backup and restore
guide](SELF_HOSTING.md#backups).

## Step 7: Set up SSL (HTTPS)

Get a free certificate first, while port 80 is still free:

```
apt install -y certbot
certbot certonly --standalone -d yourlibrary.org
```

Follow the prompts. It will ask for your email (for renewal notices).

Then set up a host nginx to terminate SSL and proxy to L30:

```
apt install -y nginx
```

Create the site config:

```
nano /etc/nginx/sites-available/l30
```

Paste this (replace yourlibrary.org with your domain):

```
server {
    listen 80;
    server_name yourlibrary.org;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name yourlibrary.org;

    ssl_certificate /etc/letsencrypt/live/yourlibrary.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/yourlibrary.org/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8081;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
```

Enable the site and restart nginx:

```
ln -s /etc/nginx/sites-available/l30 /etc/nginx/sites-enabled/
rm /etc/nginx/sites-enabled/default
nginx -t
systemctl restart nginx
```

## Step 8: Verify the public site

Open https://yourlibrary.org in a private browser window. Confirm the public
catalog loads, the setup wizard is closed, and you can sign in as administrator.

## Step 9: Set up automatic SSL renewal

Certbot's standalone renewal needs port 80, which the host nginx now owns,
so the renewal briefly stops nginx (a few seconds at 3 AM):

```
crontab -e
```

Add this line at the bottom:

```
0 3 * * * certbot renew --quiet --pre-hook "systemctl stop nginx" --post-hook "systemctl start nginx"
```

Save and exit.

## You are done

Your library system is live at https://yourlibrary.org.

### What to do next

- Explore the admin dashboard
- Add your catalog items (or import from another system)
- Set up your library hours and branch information
- Invite staff members
- Tell your patrons about the new system

### If something goes wrong

Check the logs:

```
# Backend logs
docker compose -f docker-compose.dist.yml logs l30-backend --tail 50

# All logs
docker compose -f docker-compose.dist.yml logs --tail 50
```

Restart everything:

```
docker compose -f docker-compose.dist.yml restart
```

### Getting help

- Technical docs: see SELF_HOSTING.md in this directory
- Working on the code itself: see DEVELOPER_SETUP.md
- API documentation: visit https://yourlibrary.org/docs (disabled by
  default in production -- set API_DOCS_ENABLED=true in `.env`)

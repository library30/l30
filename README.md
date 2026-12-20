# L30 Library System

L30 is an open-source Integrated Library System (ILS) for small and medium
libraries. Patron accounts, circulation, catalog, events, reading programs,
and more -- packaged as Docker containers that any library can run.

Licensed under AGPL-3.0.

[Try the public catalog](https://demo.l30.org/catalog) · [Fork L30](https://github.com/library30/l30/fork) · [Developer setup](DEVELOPER_SETUP.md)

To explore the demo without an account, search for `mystery` and open a title
to see its availability. To test staff workflows with sample records, run the
[install smoke test](DEVELOPER_SETUP.md#run-the-install-smoke-test) on an isolated Docker host.

This repository is a source release for evaluation and contribution. It is
not a claim that every feature or deployment configuration has passed a
production-readiness audit. Review [KNOWN_ISSUES.md](KNOWN_ISSUES.md) before
using real patron data.

## What is in this repository

- **Backend API** (`backend/`): FastAPI + SQLAlchemy + PostgreSQL + Redis.
- **Frontend app** (`frontend/`): React + Vite + Tailwind.
- **Ops config** (`docker-compose.yml`, `nginx/`): containerized production-style runtime.

## Documentation

Start with the [documentation guide](docs/README.md) to find material for
developers, library staff, administrators, and operators.

## Try a first checkout

Use a separate computer with Git, Docker Compose v2, Python 3, OpenSSL,
curl and port 8081 available. The first build needs internet access.

```bash
git clone https://github.com/library30/l30.git
cd l30
./install.py --trial
```

Once the installer finishes, open [the welcome page](http://localhost:8081/welcome)
on that computer. Choose **Set Up My Library**, then follow the
[first checkout guide](INSTALL.md#check-out-your-first-book).
A trial skips backups. Keep it private and use fictional records.

For a library with real records, start a fresh [guided installation](INSTALL.md#guided-installation)
and [rehearse a restore](SELF_HOSTING.md#rehearse-a-daily-restore) before importing data.

## Run a source installation

Clone the complete repository. The Docker build needs the backend, frontend,
nginx configuration, and initialization scripts; downloading only the
Compose and environment files is not sufficient.

For a guided install, run `./install.py` in the checkout. On a fresh Ubuntu
server, use `./install.py --install-deps` as root in a trusted, root-owned
checkout. For a private evaluation with fictional records and Docker already
running, use `./install.py --trial`. See [guided installation](INSTALL.md#guided-installation)
for backup keys, prerequisites and the private browser connection.

### Manual setup

Use an isolated Docker host with Git, OpenSSL, Docker Compose v2 and port 8081 free.
The distribution uses fixed container names. For a public server, also
arrange a domain and HTTPS reverse proxy as described in [INSTALL.md](INSTALL.md).

```bash
git clone https://github.com/library30/l30.git
cd l30
./setup.sh --domain yourlibrary.example --email admin@yourlibrary.example --name "Your Library"
docker compose -f docker-compose.dist.yml up -d --build
```

Setup generates `.env` and `branding.json`. Keep `.env` private.
The first start builds the images from source and initializes a new database.
Do not use an existing library's database or volumes for an evaluation.

```bash
docker compose -f docker-compose.dist.yml ps
curl -f http://127.0.0.1:8081/api/v1/health
```

Open `http://localhost:8081` for the setup wizard and create your first
administrator. The backend is accessed through this reverse proxy; the
distribution stack does not publish a separate API port.

See [INSTALL.md](INSTALL.md) for the full server setup,
[SELF_HOSTING.md](SELF_HOSTING.md) for operator configuration, and
[DEVELOPER_SETUP.md](DEVELOPER_SETUP.md) for contributor setup and tests.

## Run the API and frontend from source

These commands assume a configured backend environment with PostgreSQL and Redis.
For a first installation, use the Docker steps above.

### Backend

```bash
cd backend
pip install -e .
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Frontend

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

Open the loopback URL Vite prints, usually `http://127.0.0.1:5173`.

## Status

- Version: `0.1.0`
- License: AGPL-3.0
- Source release: October 24, 2026

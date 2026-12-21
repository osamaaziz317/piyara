# FM Solutions developer portal

The FastAPI portal manages one installation per client license. The dashboard shows the client label, username, last seen, presence, and whether the requested access change has reached the desktop.

## Set up the portal

Run these commands from `developer_portal/` with Python 3.12 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m portal keygen
```

Create a PostgreSQL database and role for the portal. Set these environment variables in the host or its secret manager.

| Variable | Value |
| --- | --- |
| `PORTAL_DATABASE_URL` | PostgreSQL connection string for the portal database |
| `PORTAL_PUBLIC_ORIGIN` | Public HTTPS origin such as `https://licenses.example.com` |
| `PORTAL_SIGNING_KEY` | Private key printed by `keygen` |

Save the private key in the portal's secret manager. Retain the matching verification key for desktop builds.

```powershell
.\.venv\Scripts\python.exe -m portal migrate
.\.venv\Scripts\python.exe -m portal admin developer
.\.venv\Scripts\python.exe -m uvicorn portal.app:create_app --factory --host 127.0.0.1 --port 8000
```

Use `http://127.0.0.1:8000` as the public origin for a local test. For cloud use, terminate HTTPS at the hosting platform and preserve the public Host header. The included Dockerfile uses this directory as its build context and serves on port 8000. Run the migration and developer account commands with the same environment before starting the web service. Keep the database and signing key backed up together.

## Pair a desktop

1. Sign in and create a client license. Give the client the one-time activation code, which expires after seven days.
2. Put the deployed portal origin and matching verification key in the installer configuration. The [Windows build instructions](../installer/README.md) show the file format.
3. Install the resulting FM Solutions EXE and enter the activation code on first launch.
4. Set the desired access in the portal. An open, connected desktop checks every 30 seconds. The dashboard shows the change as pending until the desktop confirms it.

Each verified enabled response grants 24 hours of access from the portal's issue time. An offline desktop locks at that deadline or when it receives a newer disabled response. A confirmed suspension persists through restarts and outages. An enabled response after a lock returns the desktop to sign-in.

**Replace device** invalidates the existing credential and issues a new activation code. The old desktop loses access on its next check or when its offline allowance expires.

To remove a license, select **Delete license** below the client name and then **Confirm delete**. This removes the row, invalidates the activation code and revokes any linked device. A connected desktop locks on its next check and needs a new activation code. A disconnected desktop keeps access until its existing offline allowance expires or it reconnects.

## Desktop API

- `POST /api/v1/activate` binds a one-time code and device credential to an installation.
- `POST /api/v1/heartbeat` updates last seen and returns the signed access decision.

Shop records, passwords and application sessions stay in the desktop's local database. The portal stores the client label, installation binding, username when available, presence, last seen and access history.

## Run the portal integration test

Install `requirements-test.txt`, set `PORTAL_TEST_DATABASE_URL` to a disposable PostgreSQL database, and run `python -m unittest discover -s tests -v` from this directory. The test creates and removes its own schema.

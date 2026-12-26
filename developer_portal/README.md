# FM Solutions developer portal

The Vercel entry point shares licenses, sessions, device bindings, presence and access history through PostgreSQL. The local single-process preview uses in-memory storage. Developer credentials and signing keys come from `portal/config.py`.

## Run locally

From the repository root, using the existing Python 3.12 virtual environment:

```bash
cd developer_portal
../.venv/bin/python -B -m portal
```

Open http://127.0.0.1:8000 and sign in using the configured developer credentials. The password is stored as a hash in `config.py`.

For a fresh environment, install `requirements.txt` first. The `-B` option disables Python bytecode file creation.

## Configuration

Edit `portal/config.py` directly.

- `PUBLIC_ORIGIN` is the browser-facing origin.
- `HOST` and `PORT` control the address used by `python -m portal`.
- `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH` configure developer login.
- `SIGNING_KEY` is the private signing key.
- `VERIFICATION_KEY` is its matching public key for desktop builds.

To choose a new developer password:

```bash
python -B -m portal admin developer
```

Paste the printed Python assignments into `portal/config.py`. The command only prints values and does not write files or change the running server.

To generate replacement signing keys:

```bash
python -B -m portal keygen
```

Paste both printed assignments into `config.py` and update desktop verification keys as well.

## Cloud deployment

Deploy this directory and install `requirements.txt`. Set `PUBLIC_ORIGIN` to the deployed HTTPS origin, `HOST` to `0.0.0.0`, and `PORT` to the port required by your host. Start with:

```bash
python -B -m portal
```

The Dockerfile serves port 8000 on all interfaces. It uses the same hardcoded credentials and public origin from `config.py`.

The configuration contains the private signing key. Share the public verification key with desktop builds and keep access to the configuration restricted.

The local preview and Docker command start a single process. Their runtime data lasts until the process stops.

## Vercel deployment

In the Vercel project settings, set **Root Directory** to `developer_portal` and use the **FastAPI** framework preset. Keep the default install and build settings. Vercel loads `asgi.py` and installs the dependencies in `requirements.txt`.

Connect a dedicated PostgreSQL database to the project before deploying. Set the production environment variable `PORTAL_DATABASE_URL` to its connection string, or use the integration's `POSTGRES_URL` or `DATABASE_URL`. Use a separate test database for previews. The portal requires permission to create its tables and initializes them on startup. Keep the existing signing key so installed desktops can verify access decisions.

The Git build skips deployments when all three database variables are empty. After connecting the database, trigger a new deployment. For preview sign-in, open the unique deployment URL shown in the GitHub check. The portal uses Vercel's `VERCEL_URL` for the preview form origin.

Open `https://piyara-t9to.vercel.app/login` after deployment and sign in with the credentials from `portal/config.py`. If the deployment domain changes, update the HTTPS origin in `asgi.py`.

When upgrading from the in-memory deployment, record existing client labels before switching. Those workers hold the only copies of the old license records. Recreate missing licenses and activate affected desktops after switching to PostgreSQL.

## Pair a desktop

Create a client license in the dashboard and give the client its activation code, valid for seven days. Configure the desktop with the portal origin and matching verification key as described in [the build instructions](../installer/README.md).

Copy the code when it appears. For an unactivated license with a lost code, select **Replace activation code** and then **Generate replacement code**. This invalidates the previous code.

Connected desktops check every 30 seconds. Each successful enabled check grants seven days of offline access. During an outage the desktop locks at the last signed expiry. A verified suspension locks it immediately.

Access changes appear as pending until acknowledged. Replacing a device invalidates its credential. Deleting a license revokes its code and device on subsequent requests. Shop books stay in the desktop database.

## Tests

Set `PORTAL_TEST_DATABASE_URL` to a disposable PostgreSQL database to include the shared-worker tests. Each test uses a temporary schema.

```bash
python -m pip install -r requirements-test.txt
python -B -m unittest discover -s tests -v
```

# FM Solutions developer portal

The portal stores licenses, sessions, installation bindings, presence and access history in Python variables in `portal/store.py`. Local defaults are in `portal/config.py`.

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

Run one process and one instance. Each process has independent variables. All runtime licenses, activation bindings, sessions and history disappear after a restart, crash, terminated sleep or redeployment. The hardcoded developer account is loaded again. Previously activated clients need new licenses and activation codes.

## Vercel deployment

In the Vercel project settings, set **Root Directory** to `developer_portal` and use the **FastAPI** framework preset. Keep the default install and build settings. Vercel loads `asgi.py` and installs the dependencies in `requirements.txt`.

Set these environment variables for the deployment:

- `PORTAL_PUBLIC_ORIGIN` is the exact HTTPS origin you open in the browser, such as `https://portal.example.com`.
- `PORTAL_ADMIN_PASSWORD_HASH` comes from `python -m portal admin developer`. Copy the value without the surrounding Python quotes. If you choose a different username, also set `PORTAL_ADMIN_USERNAME`.
- `PORTAL_SIGNING_KEY` comes from `python -m portal keygen`. Copy the new private key into Vercel, and give desktop builds the matching public verification key. The checked-in credentials are local defaults and should be replaced for the deployment.

Run the commands from `developer_portal/` and redeploy after saving the settings. Visit `/login` on the configured origin.

Use this deployment for testing. Vercel can route requests to different instances or recycle an instance. Sessions, licenses and activation bindings require a shared persistent store for reliable production use.

## Pair a desktop

Create a client license in the dashboard and give the client its activation code, valid for seven days. Configure the desktop with the portal origin and matching verification key as described in [the build instructions](../installer/README.md).

Connected desktops check every 30 seconds. Each successful enabled check grants seven days of offline access. During an outage the desktop locks at the last signed expiry. A verified suspension locks it immediately.

Access changes appear as pending until acknowledged. Replacing a device invalidates its credential. Deleting a license revokes its code and device on subsequent requests. Shop books stay in the desktop database.

## Tests

```bash
python -m pip install -r requirements-test.txt
python -B -m unittest discover -s tests -v
```

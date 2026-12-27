# FM Solutions developer portal

The portal saves licenses, device bindings, sessions, presence and access history in the `PORTAL_STATE` Python dictionary in `portal_state.py`. The file contains client names and access records. Keep it private and out of Git. Activation codes, device credentials and session tokens are stored as hashes.

## Back up and move clients

1. Sign in and click **Download backup** next to **Client licenses**. Save the dated `FM-clients-…-UTC.json` file somewhere private outside the hosting account. It is readable without a password. Keep it out of Git and avoid sharing it with clients.
2. Before switching hosts, download a fresh copy after the final license changes. Set up another instance of this portal on persistent storage and sign in with its own developer login.
3. Click **Restore**, choose your original JSON file and check the source address, date and license count. Click **Restore clients**. The dashboard reports how many licenses were added or skipped. Refresh and check the list before switching desktops.
4. If the portal URL or verification key changed, use the **fm-license.json** link in the restore message to get the new public desktop settings. Update the desktop configuration or installer, then use **Replace device** for previously activated clients and provide the new codes. Test one desktop before switching the rest. An import does not redirect existing installations.

The backup includes all current licenses, including disabled ones, device associations, activation and device credential hashes, last check-in information and the matching access history. It excludes deleted clients, developer passwords, browser sessions, raw codes, private keys and shop books. Save the underlying volume separately if you need to recover the same signing identity.

Restore adds missing license IDs in one file update. IDs that already exist, including deleted IDs, are skipped. A conflicting device or activation credential stops the entire import. For a complete migration use a fresh destination and the latest backup. Both download and restore have a 5 MiB file limit. The portal checks the signature using the public key inside the file. Only import backups from a trusted source because this check alone cannot establish who supplied a file.

## Railway deployment

Use [the Railway portal](https://fm-portal-production.up.railway.app/login) for client licenses. Pair each desktop with this installation's public configuration and an activation code issued here. Shop books stay on the desktop.

The production service `fm-portal` uses the Dockerfile in this directory and a single replica. Mount the same [persistent volume](https://docs.railway.com/volumes) at `/app/data` across deployments. Set the following service variables.

```text
PORTAL_PUBLIC_ORIGIN=https://fm-portal-production.up.railway.app
PORTAL_STATE_FILE=/app/data/portal_state.py
PORT=8000
RAILWAY_RUN_UID=0
```

The entry point uses root to set ownership of the mounted directory, then switches to the unprivileged `portal` account. It checks the mount path on Railway and creates the installation credentials on the volume at first boot. The image uses `container_config.py` for runtime settings.

1. On a new volume, retrieve `/app/data/private/developer-login.txt` over authenticated Railway SSH. Save it securely before the first sign-in. The first successful login removes the server copy. The password remains valid.
2. Use `/app/data/private/fm-license.json` for the desktop builds. This file contains the public HTTPS origin and public verification key. Keep `private/server.json` on the server. It holds the private signing key and password hash.
3. Keep private volume backups that cover the dictionary and its matching credentials together. Deleting or replacing the volume can lose access to all existing clients. Check [Railway's trial and volume retention limits](https://docs.railway.com/pricing/free-plan) before the trial expires.

This deployment uses the Railway CLI. Pushing to GitHub alone does not update it. From this directory, link the CLI to the correct project and production environment, check `railway status`, then run `railway up . --path-as-root --service fm-portal --environment production`. Keep the upload allowlist in `.railwayignore` current. After deploying, confirm an existing license survives a refresh and a new sign-in.

## Local use

Run these commands from the repository root on Windows with Python 3.12 or later.

```powershell
cd developer_portal
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -m portal
```

For a new local installation, save the login from `developer_portal/data/private/developer-login.txt` before opening [the local sign-in page](http://127.0.0.1:8000/login). The first successful login removes that file and creates `developer_portal/data/portal_state.py`. If records already exist, restore their matching private credentials or set the two environment variables below before starting. Keep all credentials and records outside the public static directory.

The file contains a single assignment. The dictionary has four keys, `format_version`, `sessions`, `licenses` and `access_audit`. Each new license gets its own unique ID. The portal parses the literal on every transaction to see other workers' updates. It never executes the data file or caches an imported module. To read a fresh snapshot from a local script, use the storage helper from the `developer_portal` directory.

```python
from portal.storage import LocalFile, STATE_FILENAME
from pathlib import Path

records = LocalFile(Path("data") / STATE_FILENAME).run(lambda state: state.model_dump(mode="json"))
licenses = records["licenses"]
```

When upgrading, stop older workers before starting the new version. If `portal_state.py` is absent, the first successful transaction copies the validated records from `portal-state.txt` in the same directory. The old file stays unchanged. A custom `.txt` setting similarly migrates to a sibling `.py` file. Once you verify the migration, archive the old file privately outside the live directory. If you remove the new file while the old one remains, the old snapshot will be read again.

All workers on a single host must use the same persistent directory with working filesystem locks. The portal locks a sidecar file, reloads the current dictionary, and writes any changes to a temporary file before replacing the original. Read-only dashboard refreshes do not rewrite the file. Keep private backups. If a save fails or the file is unreadable, the portal returns HTTP 503. Stop the portal and restore a known good copy before restarting.

On a server with a persistent disk, set `PORTAL_STATE_FILE` to the absolute path of `portal_state.py` on that disk and `PORTAL_PUBLIC_ORIGIN` to the browser-facing HTTPS origin. Start `uvicorn asgi:app` from `developer_portal`. For Docker outside Railway, mount a writable persistent volume at `/app/data` for the `portal` user and provide `PORTAL_PUBLIC_ORIGIN`, `PORTAL_ADMIN_PASSWORD_HASH` and `PORTAL_SIGNING_KEY`. The container listens on port 8000 by default. A local portal is a separate installation.

## Developer login and signing keys

Railway keeps its own credentials on the mounted volume. For a separately managed installation, supply both private environment variables together. Never reuse credentials that have been published in a repository.

- `python -B -m portal admin developer` prompts for a password. Set `PORTAL_ADMIN_PASSWORD_HASH` to the resulting hash. Changing it invalidates existing sessions.
- `python -B -m portal keygen` produces a signing and verification key pair. Set `PORTAL_SIGNING_KEY` to the private value. Update the matching public verification key in both desktop builds when rotating keys. Coordinate this with existing customers so their installations can verify access decisions.
- Keep these values out of the source tree and the state file. The commands only print the generated values.

## Pair a desktop

Create a client license and copy its activation code when it appears. It is valid for seven days and is shown once. A manual reload hides the code and retains the license. If you lose an unused code, select **Replace activation code** and then **Generate replacement code**. This invalidates the previous code.

Connected desktops check every 30 seconds. Each successful enabled check grants seven days of offline access. During an outage the desktop locks at the last signed expiry. A verified suspension locks it immediately.

Demo 1.0.3 accepts an editable HTTPS portal URL or a link ending in `/login`. Before sending an activation code, it asks `/api/v1/identity` to prove that the configured origin and a fresh challenge match the desktop's trusted public key. A new address works with the same signing identity. For a new signing key, the provider must update the desktop’s trusted public configuration. Changing the address alone cannot change that trust.

The dashboard separates activation, software status and the access switch. **Running** means the demo recently reported that it was open. **Closed** means it reported a normal exit. A crash, sleep or network failure can prevent this last message. After 90 seconds without a fresh check-in, the last open state becomes **No signal**. **Connected** means an older client or service sent a check-in without reporting window status. Last user and last contact are historical. The dashboard refreshes every 15 seconds while visible.

Access changes appear as pending until acknowledged. Replacing a device invalidates its credential. Deleting a license revokes its code and device on subsequent requests. Shop books stay on the desktop.

## Tests

Run from `developer_portal` in the Python environment. Tests use temporary files and synthetic credentials.

```bash
python -m pip install -r requirements-test.txt
python -B -m unittest discover -s tests -v
```

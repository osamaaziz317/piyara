# FM Solutions developer portal

The portal saves licenses, device bindings, sessions, presence and access history in the `PORTAL_STATE` Python dictionary in `portal_state.py`. No database service is required. The file contains client names and access records. Keep it private and out of Git. Activation codes, device credentials and session tokens are stored as hashes.

## Railway deployment

Use [the Railway portal](https://fm-portal-production.up.railway.app/login) for new licenses. This installation has a new developer password, its own signing key and a separate license list. Existing Vercel activations require a desktop configured for Railway and a new activation code. Changing the portal does not transfer shop books.

The production service `fm-portal` uses the Dockerfile in this directory and a single replica. Mount the same [persistent volume](https://docs.railway.com/volumes) at `/app/data` across deployments. Set the following service variables.

```text
PORTAL_PUBLIC_ORIGIN=https://fm-portal-production.up.railway.app
PORTAL_STATE_FILE=/app/data/portal_state.py
PORT=8000
RAILWAY_RUN_UID=0
```

The entry point uses root to set ownership of the mounted directory, then switches to the unprivileged `portal` account. It checks the mount path on Railway and creates the installation credentials on the volume at first boot. The image excludes the legacy `portal/config.py`.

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

Open [the local sign-in page](http://127.0.0.1:8000/login). The first successful login creates `developer_portal/data/portal_state.py` if it does not exist. Set `PORTAL_STATE_FILE` to change the path. Use a private directory outside application code and the public static directory.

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

The default settings in `portal/config.py` are for compatibility. Credentials previously committed to a public repository should be treated as compromised. Configure fresh values through private environment settings before using this for clients.

- `python -B -m portal admin developer` prompts for a password. Set `PORTAL_ADMIN_PASSWORD_HASH` to the resulting hash. Changing it invalidates existing sessions.
- `python -B -m portal keygen` produces a signing and verification key pair. Set `PORTAL_SIGNING_KEY` to the private value. Update the matching public verification key in both desktop builds when rotating keys. Coordinate this with existing customers so their installations can verify access decisions.
- Keep these values out of the source tree and the state file. The commands only print the generated values.

## Legacy Vercel deployment

1. Use `developer_portal` as the project root and the FastAPI preset. The hosted entry point is `asgi.py`.
2. Connect a dedicated **private** [Vercel Blob store](https://vercel.com/docs/vercel-blob/private-storage) to the project. Enable it for Production. Use a separate store for Preview. The portal uses `BLOB_STORE_ID` with Vercel OIDC, or the integration's `BLOB_READ_WRITE_TOKEN`. A public store is unsuitable for client records.
3. Redeploy after connecting storage. The Git build skips deployments with no Blob configuration. The hosted entry point always uses private storage. Vercel's temporary disk cannot share state between instances.
4. Sign in at [the legacy Vercel portal](https://piyara-t9to.vercel.app/login) or use the deployment URL in the preview check. Test with a new trial client. Copy its code, reload the dashboard, sign in again and confirm the same license remains.

The production object is `portal_state.py`. Previews use `preview/portal_state.py`. The same migration rules apply to the old `portal-state.txt` object in each location. Vercel retrieves the latest file without CDN caching and writes with an ETag condition. Conflicting edits are retried using the newer file. A timed-out write may already have succeeded. Refresh the dashboard before repeating a change. This design suits a small client list. Each heartbeat reads and updates the file, which can increase Blob usage as the client count grows.

The old in-memory portal, a local file, and the hosted file have independent data. Before switching, record any client labels still visible on the old portal. Missing records cannot be recovered from a worker that has stopped. Recreate those licenses and activate the affected desktops again.

## Pair a desktop

Create a client license and copy its activation code when it appears. It is valid for seven days and is shown once. A manual reload hides the code and retains the license. If you lose an unused code, select **Replace activation code** and then **Generate replacement code**. This invalidates the previous code.

Connected desktops check every 30 seconds. Each successful enabled check grants seven days of offline access. During an outage the desktop locks at the last signed expiry. A verified suspension locks it immediately.

Access changes appear as pending until acknowledged. Replacing a device invalidates its credential. Deleting a license revokes its code and device on subsequent requests. Shop books stay on the desktop.

## Tests

Run from `developer_portal` in the Python environment. Tests use temporary files, synthetic credentials and an offline HTTP simulation of Blob storage.

```bash
python -m pip install -r requirements-test.txt
python -B -m unittest discover -s tests -v
```

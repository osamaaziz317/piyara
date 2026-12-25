# FM Solutions developer portal

The developer portal will run as an independent FastAPI project with its own PostgreSQL database. FM Solutions 1.0.4 needs a desktop update to participate.

## Desktop API

The desktop uses exactly two HTTPS endpoints. FastAPI serves the developer dashboard as HTML, with authenticated form submissions for sign-in and access changes.

| Method and path | When the desktop calls it | What the portal returns |
| --- | --- | --- |
| `POST /api/v1/activate` | First online activation with a one-use code and installation ID | Device credential and initial signed access decision |
| `POST /api/v1/heartbeat` | On startup, every 30 seconds while open, and to acknowledge a change | Latest signed access decision for that installation |

## What the developer sees

One row represents one client license. The proposed first version supports one active installation per license. A single toggle controls access for every local account on that installation. Individual staff restrictions remain a separate choice.

| Username | Status | Last seen | Access |
| --- | --- | --- | --- |
| shop_owner | Online · Signed in | 12 seconds ago | On |
| cashier_02 | Offline · Lock pending | 2 hours ago | Off |
| ali | Online · Locked | 8 seconds ago | Off |

Show the current or last signed-in username. When no one has signed in yet, display a placeholder. Include a client label alongside repeated usernames so the developer can tell shops apart. Target changes by license ID. The username is for display.

Last seen records the time the portal last received an authenticated heartbeat. Online means a recent connection from the desktop. Show “Signed in”, “At login” or “Locked” alongside it. If actual activity matters, add a “Recently active” flag derived from recent local interactions, excluding automatic polling. Keep the interaction details on the PC.

## How the toggle reaches the desktop

1. On activation, the portal binds a one-use client code to a specific installation and issues a device credential. On later launches the desktop checks access immediately. It sends an outbound HTTPS heartbeat every 30 seconds while open, including on the login and lock screens.
2. The portal records server time, the latest reported app state, the username when available, and the last access version the desktop applied. After 90 seconds without a heartbeat, display Offline and retain the previous last-seen time.
3. An authenticated developer sets the desired access to `enabled` or `disabled`. Save the new value and increment its version on change. Repeating a request for the same value has no further effect.
4. Each decision includes the installation ID, access state, version and UTC issue time. An enabled decision also carries an expiry. A verified disabled response applies immediately. Reject older versions and ignore out-of-order responses within a version. The portal sends no inbound connections to the PC.
5. The desktop acknowledges the applied version and state in an immediate follow-up heartbeat. The portal shows “Lock pending” or “Unlock pending” until the acknowledgement matches the requested version. A closed desktop checks again when it opens.
6. On reactivation the desktop returns to sign-in. The shop’s database, owner password and saved transactions remain available.

## Seven days of offline access

First activation requires internet access. For every verified enabled activation or heartbeat, the portal sets `expires_at` to its UTC issue time plus seven days. The desktop saves that signed decision locally. A successful enabled heartbeat renews the allowance even when the access version stays the same.

- **During an outage**, allow work until the saved deadline, show the time remaining and keep retrying. A failed check, restart or reinstall cannot extend the deadline.
- **At expiry**, lock the desktop and block business requests even if the app stayed open. Resume at sign-in after a fresh verified enabled decision.
- **If the developer disables an offline client**, show “Lock pending”. The desktop locks on the first verified disabled response or when the saved allowance expires, whichever comes first.
- **After a confirmed suspension**, keep access locked across outages and restarts. Only a newer verified enabled version can unlock it.

For example, an enabled check at 10 am on Monday permits offline work until 10 am the following Monday. If the developer disables access at noon on Monday and the PC reconnects at 2 pm, the next successful check applies the lock then.

## Implementation order

1. **Create the separate portal.** Use `developer_portal/` under the repository root with its own `.venv`, dependencies, settings, migrations and tests. Use FastAPI with Jinja2 templates for the dashboard and developer sign-in. Deploy this directory independently on an HTTPS domain. Only the portal holds developer credentials and signing keys.
2. **Register the installation.** Add a one-time activation flow for new and upgraded installations. Reuse the UUID created by `shop/windows_setup.py` through a narrow interface. The launcher can read the current installation identifier from its existing database connection. Keep the installer’s privileged configuration private. All workspaces use `FM-001` and shops can share usernames. Bind each credential to its license and installation, store it with Windows protection, and provide a controlled replacement process for a new PC. Reinstalling must recover the same license or require activation.
3. **Implement two desktop endpoints.** Use `POST /api/v1/activate` once and `POST /api/v1/heartbeat` for checks and acknowledgements. Verify each device and sign the decision with its installation ID, version and expiry. Store only the license and device details, current or last username, presence, timestamps and access state needed by the portal. Explain these fields during activation. Keep shop records, passwords and local session cookies on the PC.
4. **Build the developer page.** Require developer sign-in, protect access changes against cross-site requests and record who changed each license and when. Use a private form action for setting the desired state. Refresh the list automatically. Keep the toggle independent of the reported online state so an offline license can be suspended in advance.
5. **Enforce access in the desktop backend.** Start one background worker in `app.py` and cache verified decisions locally. Keep cloud timeouts outside the business transaction path. In `shop/api.py`, check access centrally before returning business data, authorizing sign-in or accepting changes. On suspension, finish or roll back work already in a database transaction, invalidate local sessions and deny subsequent business requests. Permit only the minimal activation and status flow while locked. Leave PostgreSQL running.
6. **Display and recover from a lock.** Handle the access state before the session and revision shortcut in `web/js/demo.js`. Extend the local five-second refresh in `web/js/app.js` to cover login and locked screens. Clear cached business views, hide open forms and show a clear contact message. Preserve unsaved drafts where supported and require fresh sign-in before restoring them. A locked desktop must still be able to receive an unlock.
7. **Deploy and package.** Deploy the portal first. Configure the desktop with its public HTTPS address and verification key, then build a new Setup EXE. Test upgrading 1.0.4 with existing books as well as a fresh installation. Require a successful pilot with the deployed portal before distributing the new installer.

## Release checks

- Activate two installations with the same username. Disable one and verify that the other can still sign in and save work.
- Disable during a session. Verify the portal shows pending until acknowledgement, the lock screen appears, and direct local API requests cannot read or modify shop data.
- Re-enable while the lock screen is open and verify that a fresh sign-in works. Repeat with the desktop closed and reopened.
- With a controlled clock, verify access just before the seven-day deadline and a lock exactly at expiry. Restart halfway through and verify only 84 hours remain. Verify that a fresh enabled heartbeat renews access for seven days.
- Test a portal outage, an offline toggle, reconnection before expiry, a restart while disabled, and rapid off/on changes with delayed responses.
- Verify that failed credentials, a mismatched installation, expired or invalid responses and an old enabled response cannot clear a confirmed lock.
- Confirm that a heartbeat cannot extend a staff session’s idle timeout. Verify that upgrade, reinstall and uninstall preserve the shop’s records and do not grant a fresh license automatically.

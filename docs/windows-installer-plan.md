# FM Solutions Windows installer implementation plan

Ship one `FM Solutions Setup.exe` for Windows 11 x64. A Standalone Computer or Main Server holds the shop database. Client Computers pair to the Main Server and share its books. Setup includes the required binaries. A new business needs internet access for activation.

## 1. Freeze the starting books

- Run `installer.clean_seed` in a disposable database. Use the required accounts and one unclaimed owner. Check zero voucher counters, empty history and a blank business logo. Exclude all customer data, passwords, sessions and license credentials.
- Record the checksum and balances in the seed manifest. Use `validate_seed` and `validate_new_client` after restoring the packaged starter database.

## 2. Package the application on Windows

- Build `FM Solutions.exe` with a PyInstaller one-folder spec on a Windows runner. Include `web/`, `shop/migrations/`, Psycopg and its native libraries, `simplejson` and the time zone data for `Asia/Karachi`. Exercise the bundled executable from a normal Windows account. [PyInstaller manual](https://pyinstaller.org/en/stable/index.html)
- Create an Inno Setup installer containing the app folder, pinned PostgreSQL 18 x64 binaries, `pg_trgm`, required Windows runtime dependencies and the verified snapshot. Keep the existing Edge/Chrome launch path and package a tested Chromium fallback for offline PCs missing both. Present startup errors in a window with a retry action. [Inno Setup](https://jrsoftware.org/inno-setup) · [PostgreSQL Windows distribution](https://www.postgresql.org/download/windows/)

## 3. Provision one writable local database

- Put executable files in `%ProgramFiles%\FM Solutions` and durable database files in `%ProgramData%\FM Solutions\PostgreSQL`. Register an FM Solutions PostgreSQL service under a restricted service account. Bind it to loopback, choose an available port and save it for future launches. Configure automatic service startup and wait for readiness. [PostgreSQL Windows service support](https://www.postgresql.org/docs/18/app-pg-ctl.html)
- Generate a per-installation credential for `fm_solutions_shop`. Give that role ownership of the dedicated `fm_solutions` database and the permissions needed to post entries and apply the app’s migrations. Store the connection settings in a Windows access-controlled machine configuration readable by the intended shop account. Extend `shop/db.py` to resolve that configuration for the installed app. Identify the shop account before elevation so a separate Windows administrator can approve Setup. Keep credentials out of installer logs.
- On a fresh installation, create the empty UTF-8 database, verify the snapshot checksum and restore with `pg_restore --single-transaction --no-owner --no-acl` as the target database owner. Check schema, the `FM-001` workspace and the manifest totals, then record installation completion. Launch the app under the shop user’s Windows account. [PostgreSQL restore options](https://www.postgresql.org/docs/18/app-pgrestore.html)

## 4. Handle repair, upgrade and recovery

| Condition | Installer action |
| --- | --- |
| First local install | Restore the pinned snapshot once, activate and set the owner password. |
| Client Computer | Skip PostgreSQL setup, pair with the Main Server and sign in. |
| Fresh start | Archive the previous business and create new local books with a new installation identity. |
| Interrupted first install | Resume the installer-owned setup. If the restore already committed, validate it and finish. If it rolled back, retry in the empty target. |
| Existing FM Solutions installation | Verify the service, data directory and database identity. Repair application files or back up the existing books and apply pending migrations during an upgrade. Keep the current owner login. |
| Database unreachable or identity unclear | Show a recovery message and diagnostic log. Resume after locating the existing books. A failed connection alone must never trigger a fresh restore. |
| Ordinary uninstall followed by reinstall | Retain the data directory and protected connection settings. Reattach the compatible service to those books on reinstall. |

Serialize setup runs, close the active app before upgrading, and pair the pre-upgrade backup with the previous app version for recovery if migration fails. A future PostgreSQL major-version change needs its own tested database upgrade path.

## 5. Verify the release on clean Windows machines

1. Install on a clean Windows 11 x64 VM as a standard shop user, approving elevation with a different admin account. Verify online activation, first-owner setup, staff password assignment and startup from the desktop shortcut.
2. Reconcile the installed snapshot against its manifest. Verify the blank shop and then add temporary items, parties and stock.
3. Create a Counter Sale, add an item to the saved sale, save again and print. Verify the invoice number, cash received, stock and ledger effects. Reboot and reopen the edited sale.
4. Repair, upgrade and reinstall after that sale. Verify the edited sale, owner login and next invoice number each time. Install the same EXE on a second clean VM and verify it starts from the release snapshot.
5. Exercise an occupied database port, an interrupted restore and recovery from a pre-upgrade backup. Test the normal browser path and offline fallback. Publish the tested installer, checksum and test results together in private release storage.
6. Convert the shop to Main Server with Keep. Pair two Client Computers with separate codes on private Wi-Fi. Check permissions, posting at the same time, shared totals, close backups and server reboot. Disconnect the server and verify that only the main laptop can post until the clients reconnect. Confirm a fresh business requires new pairing.
7. On three Windows laptops, upgrade a paired 1.1.0 shop using Keep. Restart the router, confirm the main IP changes, and check that both clients reconnect to the same business without a code. Repeat after sleep and wake, with only mDNS available, then with only UDP broadcast available. Check for duplicate entries after an interrupted save.
8. Block both discovery methods while allowing the HTTPS connection. Verify **Enter new IP** rejects a different server and reconnects to the paired server without losing the current draft or session. Confirm that no method connects through client isolation. Restore the test network settings after verification.

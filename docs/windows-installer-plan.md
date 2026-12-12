# FM Solutions Windows installer implementation plan

Ship one private offline `FM Solutions Setup.exe` for Windows 11 x64. The shop user opens Setup, approves the Windows administrator prompt, opens FM Solutions and chooses an owner password. Each PC starts with the same release snapshot and saves subsequent sales, purchases and edits to its own writable PostgreSQL database.

## 1. Freeze the starting books

- Take one consistent `pg_dump` of `fm_solutions` and restore it into a temporary build database. The planning check found 53 transactions (52 posted, one cancelled), 45 master records (including eight items and ten parties) and four staff accounts. Record the counts from the frozen copy as the release baseline. [PostgreSQL dump formats](https://www.postgresql.org/docs/18/app-pgdump.html)
- Keep invoice numbers, next-number counters, identities, staff roles, settings, documents, posting history, balances and stock. In the build copy, clear staff password hashes, sessions, their saved request results and the remembered login. The existing owner setup in `app.py` and `shop/importer.py` then handles the first password.
- Export this copy as `shop-starting-data.dump`. Record its SHA-256, schema version, row counts, stock quantities and trial balance in a private release manifest. Pin this artifact for repeat builds of the release. Keep the dump and installer in private artifact storage since they contain the shop’s actual books.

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
| First install | Restore the pinned snapshot once and show the owner password screen. |
| Interrupted first install | Resume the installer-owned setup. If the restore already committed, validate it and finish. If it rolled back, retry in the empty target. |
| Existing FM Solutions installation | Verify the service, data directory and database identity. Repair application files or back up the existing books and apply pending migrations during an upgrade. Keep the current owner login. |
| Database unreachable or identity unclear | Show a recovery message and diagnostic log. Resume after locating the existing books. A failed connection alone must never trigger a fresh restore. |
| Ordinary uninstall followed by reinstall | Retain the data directory and protected connection settings. Reattach the compatible service to those books on reinstall. |

Serialize setup runs, close the active app before upgrading, and pair the pre-upgrade backup with the previous app version for recovery if migration fails. A future PostgreSQL major-version change needs its own tested database upgrade path.

## 5. Verify the release on clean Windows machines

1. Install offline on a clean Windows 11 x64 VM as a standard shop user, approving elevation with a different admin account. Verify first-owner setup, staff password assignment and startup from the desktop shortcut.
2. Reconcile the installed snapshot against its manifest. Compare invoice numbers, party balances, trial balance, stock and Urdu search results.
3. Create a Counter Sale, add an item to the saved sale, save again and print. Verify the invoice number, cash received, stock and ledger effects. Reboot and reopen the edited sale.
4. Repair, upgrade and reinstall after that sale. Verify the edited sale, owner login and next invoice number each time. Install the same EXE on a second clean VM and verify it starts from the release snapshot.
5. Exercise an occupied database port, an interrupted restore and recovery from a pre-upgrade backup. Test the normal browser path and offline fallback. Publish the tested installer, checksum and test results together in private release storage.

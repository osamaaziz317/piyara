# FM Solutions

Desktop application for wholesale management and accounting, developed for FM Solutions by Fahad Masood. Contact 0326 3833835.

## Install and run

For the private offline Windows installer, see the [release build and recovery instructions](installer/README.md).

The Windows installer offers **Standalone Computer**, **Main Server** and **Client Computer**. Read the [shop Wi-Fi instructions](installer/Shop-WiFi.md) to share one business across several computers. The development commands below open local books.

FM Solutions stores its books, users, sessions and preferences in a dedicated PostgreSQL database. The Python launcher serves the interface on loopback and opens Edge or Chrome. Install Python 3.12, PostgreSQL 18 (including the supplied `pg_trgm` extension), and Edge or Chrome on the workstation.

**Linux**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On the first desktop launch after import, choose and confirm the shop owner's password. The app opens the workspace and displays the owner's username. In **Setup → Users & permissions**, assign new passwords to imported staff. The old backup contains staff identities and permissions but omits their passwords. To reset the owner from the workstation, run `python app.py set-owner-password` using the project environment.

### Configure a new workstation

1. Install and start a local PostgreSQL service. As its administrator, run `createuser --pwprompt fm_solutions_shop` and `createdb --owner=fm_solutions_shop fm_solutions`. Use this dedicated database for FM Solutions.
2. Set `FM_SOLUTIONS_DATABASE_URL` to the connection string, for example `host=127.0.0.1 port=5432 dbname=fm_solutions user=fm_solutions_shop`. PostgreSQL can read the password from the OS user's libpq password file. Alternatively, put the connection string in `%LOCALAPPDATA%/FM Solutions/database.dsn` on Windows or `~/.local/share/fm-solutions/database.dsn` on Linux (under `XDG_DATA_HOME` when set). Restrict credentials and backups to the workstation owner.
3. Run the import below using the project environment. For browser preview use `python app.py --no-launch` and open the printed address. First configure the owner with the desktop launcher or the terminal command above.

On the configured Linux shop computer, PostgreSQL runs as the user service `fm-solutions-postgresql.service`. Check it with `systemctl --user status fm-solutions-postgresql` or start it with `systemctl --user start fm-solutions-postgresql`. Its data directory and private Unix socket are under `~/.local/share/fm-solutions/`. The launcher reads `database.dsn` there automatically. For the backup commands below, pass the connection string from that file to `--dbname` and use the same socket and port for recovery.

### Import existing books

In the old app, sign in to the **FM-001** workspace in the profile holding the shop records. Finish any pending entries and download the JSON file from **Setup → Backup and restore**. Close the old app before cutover. Keep a copy of this export.

```sh
python app.py init-db
python app.py import-fm-solutions "/path/to/FM-Backup-FM-001.json" --check
python app.py import-fm-solutions "/path/to/FM-Backup-FM-001.json"
```

The preview exercises the import in a transaction and rolls it back. Import accepts business FM-001 into empty books, keeps original record IDs and numbers, and rebuilds journals, inventory valuations and allocations. An existing business prevents a second import. To compare migrated invoices, balances, open invoices and warehouse valuations against the legacy rules, run `python tests/reconcile.py "/path/to/FM-Backup-FM-001.json"` with Node.js 22 available. Node is used only for the comparison.

### Back up and recover

Closing the desktop app after opening a workspace saves a JSON backup. Standalone computers use **Documents → FM Solutions Backups**. Connected desktops save their copies on the Main Server in `%ProgramData%\FM Solutions\lan\backups`. Each business keeps its latest 30 automatic copies. **Setup → Backup & restore** shows the location on the computer holding the books. Use that computer to restore a file. Restoring replaces the business books in a single transaction and preserves current user credentials. The daily and weekly schedule fields store preferences.

For a complete database backup including staff access, use the PostgreSQL tools with your configured connection details.

```sh
pg_dump --format=custom --file=fm-solutions.dump --dbname=fm_solutions
createdb --owner=fm_solutions_shop fm_solutions_recovery
pg_restore --exit-on-error --no-owner --dbname=fm_solutions_recovery fm-solutions.dump
```

Supply the source connection's host, port and role for these commands. Restore as the database owner into the empty recovery database. Point a separate app instance at that database, compare its balances and invoices, and then select it for recovery. Keep backup copies outside the source repository.

## Try a workflow

1. In **Coding → Party accounts**, search for `احمد` or `Ahmad` to see the bilingual account. Open **Items** to check stock balances.
2. In **Inventory → Sale credit**, press Enter on **Start invoice**, then Enter to open the party picker. Search, choose a party with Enter, then Enter on the item selector. Enter quantity and rate and use F6 to save. Open **Saved records** to browse invoices and use F7 to print the selected document.
3. Create a **Cash Receipt Voucher** for a portion of the invoice. Enter its invoice number in the line’s **Reference number** to allocate the receipt to it. Add more receipts with **Add line**, review the voucher total, and use F6 to save. Check the remaining balance in **Late Payments**.
4. Open **Reports → Cash statement**, choose a cash or bank account if needed, and enter both dates. The cash book opens with receipts, payments and the balances carried forward by date. Open **Accounting → Trial balance** to compare debit and credit totals and **Setup → Security & activity** to review the changes.
5. In **Cash payment voucher**, choose a salesman from **Paid to** by name or SM code. Open **Coding → Salesmen** and view the salesman to see the total paid, payment dates and linked vouchers. **Record payment** opens a voucher with that salesman already selected.

## Print reports

Open **Reports → Financial reports** or **Inventory reports** and select a report. Apply its filters, check the bilingual preview, then choose **Print / PDF** or press F7. Select a printer or **Save as PDF** in the print dialog. In **Voucher printing**, use the **Voucher** filter to print a single voucher. Set staff print access in **Setup → Users & permissions → Reports**.

Use Tab and Shift+Tab to move between controls. Use Enter to advance or choose, Esc to close a dialog or working section, F2 or Ctrl+F to search, F3 to add, F4 to edit, F5 to refresh, F6 or Ctrl+S to save, F7 to print, and F8 to delete or cancel where your role permits. Ctrl+K opens workspace search. The workspace shows one section at a time. Save changes before switching sections or closing the current section from the **Window** menu.

## Application architecture

- The desktop launcher opens a same-origin local API. Business reads and writes go through Python and Psycopg. Sessions live in PostgreSQL and the browser receives an opaque session cookie.
- SQL migrations under `shop/migrations` define the source documents, ordered lines, stock movements, ledger, settlement allocations, audit records and staff accounts. Apply migrations with `python app.py init-db`.
- Each posting locks the business row, assigns the next number, validates and writes the document, and commits its accounting and audit effects together. Earlier edits replay later documents in date and posting order. Request keys protect retries and record revisions detect stale saves.
- The July–June fiscal year, invoice-specific receipt allocation, FIFO and weighted-average valuations, and English/Urdu views follow the existing workflows. The local browser profile controls presentation. Opening another profile or changing the preview port accesses the same configured database after sign-in.

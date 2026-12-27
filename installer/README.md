# Build the private Windows installer

Use the setup package on Windows 11 x64. Choose **Standalone Computer** for one PC or **Main Server** for the computer holding shared books. Setup provisions the PostgreSQL service and database on that PC. For fresh books, enter the portal URL and activation code, choose an owner password and set the client name in Business Profile.

Run the same EXE on each additional laptop and choose **Client Computer**. This mode skips database setup and opens a pairing dialog. See the [shop Wi-Fi instructions](Shop-WiFi.md) for pairing, reconnect and update steps.

The Main Server runs the FMSolutionsLAN service under LocalService, with PostgreSQL bound to loopback. Setup adds inbound TCP and UDP rules on port 18765 for the worker and a UDP 5353 rule for mDNS on the worker or client executable, limited to the private profile and local subnet. Changing roles and uninstalling remove obsolete rules.

Clients try the saved IPv4 address first. They discover candidates via mDNS (`_fmsolutions._tcp.local.`) and the V1.1 UDP broadcast protocol. Pairing pins the server certificate and stores a Windows-protected credential per client. Both automatic discovery and **Enter new IP** verify the original certificate and credential before saving a replacement address. The service checks the license, user session and permissions for business operations. Activation, initial owner setup, code generation and restore are local operations on the Main Server.

The desktop needs an internet connection for its first license activation. The developer portal provides an activation code for each client and grants up to seven days of offline access after each successful enabled check.

When Setup finds existing local books, choose **Start fresh for a new client** for a separate database, activation and owner password. Setup saves the previous books in `%ProgramData%\FM Solutions\recovery\client-...\previous-business.dump` and retains the previous database. Choose **Keep the current business and update FM Solutions** for an ordinary upgrade or to convert that shop PC into the Main Server. Silent updates and Database Repair preserve the active books. Switching to Client Computer stops local services and leaves any previous local books on disk. There is no merge between separate shops.

## Build Setup.exe

Install 64-bit Python 3.12 and Inno Setup 6.7.4 or later on the build machine. The build uses the Windows .NET Framework compiler for the bundled PostgreSQL service launcher. Obtain the PostgreSQL 18 x64 binary zip, a pinned Chromium x64 distribution with its notices, and the Microsoft Visual C++ x64 redistributable. Use the unpacked PostgreSQL directory that contains `bin`, `lib` and `share` and the Chromium directory that contains `chrome.exe`. Retain the exact vendor inputs or their hashes for repeat builds. [PostgreSQL downloads](https://www.postgresql.org/download/windows/) · [Chromium distribution](https://www.chromium.org/getting-involved/download-chromium/) · [Inno Setup](https://jrsoftware.org/inno-setup/downloads) · [Microsoft VC++ redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)

Save the portal's HTTPS URL and public verification key to a build configuration file. The activation form prefills the URL and accepts an edited address or a link ending in `/login`. Before sending the code, the desktop verifies that the portal can sign a challenge for that address with the matching key. A different signing key requires an updated build. An expired offline grant allows activation at a new address with a fresh code.

The portal reports one software status per installation. On a Main Server, any open desktop on the shared books counts as running. The last desktop to exit normally reports closure. An idle service or missing window reports give no confirmation that the software is open. Update all paired desktops for accurate status.

```json
{"portal_url":"https://licenses.example.com","public_key":"REPLACE_WITH_PORTAL_VERIFICATION_KEY"}
```

Generate the starting books in a new output directory. The generator starts a disposable PostgreSQL cluster and prepares the required accounts, one owner login awaiting a password, and zero voucher counters. Keep the dump and manifest together.

```powershell
py -3.12 -m venv .venv-release
.\.venv-release\Scripts\python -m pip install -r installer\requirements-windows.txt
.\.venv-release\Scripts\python -m installer.clean_seed --pg-bin C:\release-inputs\pgsql\bin build\client-seed
.\.venv-release\Scripts\python installer\build_setup.py --version 1.2.1 `
  --license-config C:\release-inputs\fm-license.json `
  --postgres C:\release-inputs\pgsql `
  --chromium C:\release-inputs\chrome-win `
  --vc-redist C:\release-inputs\vc_redist.x64.exe `
  --seed build\client-seed `
  --iscc 'C:\Program Files\Inno Setup 7\ISCC.exe'
```

The build writes `dist\windows\FM Solutions Setup.exe` and its SHA-256 file. Run the [Windows release checks](../docs/windows-installer-plan.md#5-verify-the-release-on-clean-windows-machines), including the offline browser fallback, before distributing the installer.

## Repair and recovery

- If Setup reports corrupted files, compare the copy on the Windows PC with the release checksum. Run `Get-FileHash -Algorithm SHA256 -LiteralPath '.\FM Solutions Setup.exe'` in PowerShell from the folder containing Setup. For a mismatched hash, transfer the release again. If the release is provided as a ZIP, extract all its files to a local folder before running Setup.
- If FM Solutions opens with an incomplete database setup message, close the app and run `FM Solutions Database Repair.exe` from the shop user's desktop. It uses the installed app and PostgreSQL files and resumes database setup. To compile the repair package from a staged release payload, pass `/DDatabaseRepair=1` to ISCC when compiling `installer\fm-solutions.iss`.
- Setup and uninstall ask FM Solutions to close before stopping its database service. If the app asks about unsaved work, finish that work before retrying. Start Setup from the shop user's desktop so Windows can identify that account even if someone else supplies the UAC credentials.
- Run the same release to retry an interrupted first install. The setup log contains the first failure. Service and data ownership checks run before any recovery actions. The automatic retry recognizes the committed seed by its manifest.
- Ordinary uninstall removes the service and executables. The database and connection settings remain in `%ProgramData%\FM Solutions`. On reinstall, choose the current business to resume with the existing owner login.
- Before a schema upgrade, Setup places the previous application and an archive of the current database under `%ProgramData%\FM Solutions\recovery`. For recovery, restore that archive to a separate empty PostgreSQL database, validate the totals, then switch back to the paired application with the recovered books. Keep a copy of the whole recovery directory while resolving the incident.

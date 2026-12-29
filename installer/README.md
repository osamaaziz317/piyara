# Build the private Windows installer

Use the setup package on Windows 11 x64. The operator approves the Windows admin prompt and opens the desktop shortcut as the shop's Windows user. FM Solutions asks for a new application owner password the first time. Staff accounts keep their roles and can receive new passwords in Users & permissions.

The desktop needs an internet connection for first activation. Confirm or edit the suggested HTTPS portal URL and enter the client’s activation code. A sign-in link ending in `/login` also works. The desktop verifies the configured public key before sending a code to the portal. Use a compatible portal that supports `/api/v1/identity`. A different signing key requires the provider to update the desktop's trusted `fm-license.json`.

The selected address is saved with the signed grant. If the portal moves while the old one is offline, the verification screen allows a new address and activation code after the previous grant expires. An enabled check grants up to seven days of offline access. Existing 24-hour decisions retain their signed expiry. While running, the desktop reports its status every 30 seconds and sends a final close notification on normal exit.

## Update an existing Demo

Use FM Solutions Demo Setup and click Update. Keep the previous installation in place. Setup uses the Demo AppId, the FMSolutionsDemoPostgreSQL18 service and the FM Solutions Demo data directory from version 1.0.4. It backs up existing books before upgrading and uses the packaged snapshot only for a new installation. Keep using the same private 1.0.4 archive and manifest when building this update.

## Freeze the release snapshot

On the Linux shop workstation, use the configured PostgreSQL 18 connection and an unused private output directory from the repository root.

```sh
.venv/bin/python -m installer.freeze_seed build/private/release-1
```

Keep `shop-starting-data.dump` and `seed-manifest.json` together. The build reads one consistent snapshot and sanitizes logins in a temporary database. Copy both files and this source tree to the private Windows build environment. Keep the dump, checksums and produced Setup executables in private storage because the package contains the shop's records.

## Build Setup.exe

Install 64-bit Python 3.12 and Inno Setup 6.7.4 or later on the build machine. The build uses the Windows .NET Framework compiler for the bundled PostgreSQL service launcher. Obtain the PostgreSQL 18 x64 binary zip, a pinned Chromium x64 distribution with its notices, and the Microsoft Visual C++ x64 redistributable. Use the unpacked PostgreSQL directory that contains `bin`, `lib` and `share` and the Chromium directory that contains `chrome.exe`. Retain the exact vendor inputs or their hashes for repeat builds. [PostgreSQL downloads](https://www.postgresql.org/download/windows/) · [Chromium distribution](https://www.chromium.org/getting-involved/download-chromium/) · [Inno Setup](https://jrsoftware.org/inno-setup/downloads) · [Microsoft VC++ redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)

Save the deployed portal origin and its public verification key to a build configuration file.

```json
{"portal_url":"https://licenses.example.com","public_key":"REPLACE_WITH_PORTAL_VERIFICATION_KEY"}
```

```powershell
py -3.12 -m venv .venv-release
.\.venv-release\Scripts\python -m pip install -r installer\requirements-windows.txt
.\.venv-release\Scripts\python installer\build_setup.py --version 1.1.0 `
  --license-config C:\release-inputs\fm-license.json `
  --postgres C:\release-inputs\pgsql `
  --chromium C:\release-inputs\chrome-win `
  --vc-redist C:\release-inputs\vc_redist.x64.exe `
  --seed C:\release-inputs\release-1 `
  --iscc 'C:\Program Files\Inno Setup 7\ISCC.exe'
```

The build writes `dist\windows\FM Solutions Demo Setup.exe` and its SHA-256 file. Run the [Windows release checks](../docs/windows-installer-plan.md#5-verify-the-release-on-clean-windows-machines), including the offline browser fallback, before distributing the installer.

## Repair and recovery

- If Setup reports corrupted files, compare the copy on the Windows PC with the release checksum. Run `Get-FileHash -Algorithm SHA256 -LiteralPath '.\FM Solutions Demo Setup.exe'` in PowerShell from the folder containing Setup. For a mismatched hash, transfer the release again. If the release is provided as a ZIP, extract all its files to a local folder before running Setup.
- If FM Solutions opens with an incomplete database setup message, close the app and run `FM Solutions Database Repair.exe` from the shop user's desktop. It uses the installed app and PostgreSQL files and resumes database setup. To compile the repair package from a staged release payload, pass `/DDatabaseRepair=1` to ISCC when compiling `installer\fm-solutions.iss`.
- Setup and uninstall ask FM Solutions to close before stopping its database service. If the app asks about unsaved work, finish that work before retrying. Start Setup from the shop user's desktop so Windows can identify that account even if someone else supplies the UAC credentials.
- Run the same release to retry an interrupted first install. The setup log contains the first failure. Service and data ownership checks run before any recovery actions. The automatic retry recognizes the committed seed by its manifest.
- Ordinary uninstall removes the service and executables. The database and connection settings remain in `%ProgramData%\FM Solutions Demo`. Reinstall on the same PC uses those books and the existing owner login.
- Before a schema upgrade, Setup places the previous application and an archive of the current database under `%ProgramData%\FM Solutions Demo\recovery`. For recovery, restore that archive to a separate empty PostgreSQL database, validate the totals, then switch back to the paired application with the recovered books. Keep a copy of the whole recovery directory while resolving the incident.

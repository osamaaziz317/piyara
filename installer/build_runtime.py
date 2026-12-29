"""Freeze the desktop app and maintenance tool with Windows Python."""

import argparse
import json
import os
import sys
from pathlib import Path

import PyInstaller.__main__


def build(license_config):
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("Use 64-bit Windows Python to build the Windows package.")
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from shop.licensing import read_license_config

    config = read_license_config(license_config)
    os.chdir(root)
    bundled_config = root / "build/windows/license/fm-license.json"
    bundled_config.parent.mkdir(parents=True, exist_ok=True)
    bundled_config.write_text(json.dumps(config) + "\n", encoding="utf-8")
    # UTF-8 is also used by the bundled migration and user interface files.
    common = [
        "--noconfirm", "--clean", "--onedir", "--paths", str(root),
        "--distpath", "build/windows/runtime", "--workpath", "build/windows/pyinstaller",
        "--specpath", "build/windows/pyinstaller",
        "--collect-all", "psycopg_binary", "--collect-data", "tzdata",
        "--add-data", f"{root / 'shop/migrations'}:shop/migrations",
    ]
    PyInstaller.__main__.run([
        *common, "--name", "FM Solutions Demo", "--windowed",
        "--add-data", f"{root / 'web'}:web", "--add-data", f"{bundled_config}:.",
        str(root / "installer/desktop.py"),
    ])
    PyInstaller.__main__.run([
        *common, "--name", "FM Solutions Demo Maintenance", "--console", str(root / "installer/maintenance.py"),
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--license-config", type=Path, required=True)
    build(parser.parse_args().license_config.resolve())

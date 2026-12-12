"""Freeze the desktop app and maintenance tool with Windows Python."""

import os
import sys
from pathlib import Path

import PyInstaller.__main__


def build():
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("Use 64-bit Windows Python to build the Windows package.")
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    # UTF-8 is also used by the bundled migration and user interface files.
    common = [
        "--noconfirm", "--clean", "--onedir", "--paths", str(root),
        "--distpath", "build/windows/runtime", "--workpath", "build/windows/pyinstaller",
        "--specpath", "build/windows/pyinstaller",
        "--collect-all", "psycopg_binary", "--collect-data", "tzdata",
        "--add-data", f"{root / 'shop/migrations'}:shop/migrations",
    ]
    PyInstaller.__main__.run([
        *common, "--name", "FM Solutions", "--windowed",
        "--add-data", f"{root / 'web'}:web", str(root / "installer/desktop.py"),
    ])
    PyInstaller.__main__.run([
        *common, "--name", "FM Solutions Maintenance", "--console", str(root / "installer/maintenance.py"),
    ])


if __name__ == "__main__":
    build()

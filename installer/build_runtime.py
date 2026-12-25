"""Freeze the desktop app and maintenance tool with Windows Python."""

import argparse
import json
import os
import struct
import sys
from pathlib import Path

import PyInstaller.__main__


def write_application_icon(favicon, destination):
    png = favicon.read_bytes()
    width, height = struct.unpack_from(">II", png, 16)
    if not (0 < width <= 256 and 0 < height <= 256):
        raise ValueError("The FM Solutions favicon must fit within a 256 by 256 icon.")
    # Windows icons can contain a PNG directly. A zero dimension represents 256 pixels.
    header = struct.pack("<HHH", 0, 1, 1)
    image = struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(png), 22)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(header + image + png)


def build(license_config):
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("Use 64-bit Windows Python to build the Windows package.")
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from shop.licensing import read_license_config
    from importlib.metadata import version

    # Discovery can degrade gracefully at runtime, but it must ship in both
    # executables. Collect the extension modules and package notices too.
    for package, expected in (("zeroconf", "0.154.1"), ("ifaddr", "0.2.0")):
        if version(package) != expected:
            raise SystemExit(f"Install {package} {expected} from installer/requirements-windows.txt.")
    discovery = ["--collect-all", "zeroconf", "--collect-all", "ifaddr"]

    config = read_license_config(license_config)
    os.chdir(root)
    bundled_config = root / "build/windows/license/fm-license.json"
    bundled_config.parent.mkdir(parents=True, exist_ok=True)
    bundled_config.write_text(json.dumps(config) + "\n", encoding="utf-8")
    icon = root / "build/windows/branding/fm.ico"
    write_application_icon(root / "web/assets/fm.png", icon)
    # UTF-8 is also used by the bundled migration and user interface files.
    common = [
        "--noconfirm", "--clean", "--onedir", "--paths", str(root),
        "--distpath", "build/windows/runtime", "--workpath", "build/windows/pyinstaller",
        "--specpath", "build/windows/pyinstaller",
        "--collect-all", "psycopg_binary", "--collect-data", "tzdata",
        "--add-data", f"{root / 'shop/migrations'}:shop/migrations",
    ]
    PyInstaller.__main__.run([
        *common, *discovery, "--name", "FM Solutions", "--windowed", "--icon", str(icon),
        "--add-data", f"{root / 'web'}:web", "--add-data", f"{bundled_config}:.",
        "--add-data", f"{icon}:web/assets",
        str(root / "installer/desktop.py"),
    ])
    PyInstaller.__main__.run([
        *common, "--name", "FM Solutions Maintenance", "--console", str(root / "installer/maintenance.py"),
    ])
    PyInstaller.__main__.run([
        *common, *discovery, "--name", "FM Solutions LAN", "--console", "--icon", str(icon),
        "--add-data", f"{bundled_config}:.", str(root / "installer/lan_server.py"),
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--license-config", type=Path, required=True)
    build(parser.parse_args().license_config.resolve())

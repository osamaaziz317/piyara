"""Compile the private Windows installer from pinned release inputs."""

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from build_runtime import build

ROOT = Path(__file__).resolve().parents[1]


def require_win64(executable):
    with executable.open("rb") as program:
        if program.read(2) != b"MZ":
            raise ValueError(f"{executable.name} is not a Windows executable.")
        program.seek(0x3C)
        header = struct.unpack("<I", program.read(4))[0]
        program.seek(header)
        if program.read(6) != b"PE\0\0\x64\x86":
            raise ValueError(f"{executable.name} must be a Windows x64 executable.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("postgres", "chromium", "vc-redist", "seed", "iscc", "license-config"):
        parser.add_argument(f"--{name}", type=lambda value: Path(value).resolve(), required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        parser.error("Use a release version such as 1.0.0.")
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        parser.error("Run this build with 64-bit Windows Python.")

    for exe in ("postgres", "initdb", "pg_ctl", "pg_restore", "pg_dump"):
        require_win64(args.postgres / "bin" / f"{exe}.exe")
    version = subprocess.check_output([str(args.postgres / "bin" / "postgres.exe"), "--version"], text=True)
    if not re.search(r"PostgreSQL\) 18\.", version):
        parser.error("The bundled server must be PostgreSQL 18.")
    for required in ("lib/pg_trgm.dll", "share/extension/pg_trgm.control"):
        if not (args.postgres / required).is_file():
            parser.error(f"The PostgreSQL distribution is missing {required}.")
    require_win64(args.chromium / "chrome.exe")
    seed = args.seed / "shop-starting-data.dump"
    with seed.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = args.seed / "seed-manifest.json"
    if digest != json.loads(manifest.read_text(encoding="utf-8"))["sha256"]:
        parser.error("The release snapshot does not match its manifest.")

    build(args.license_config)
    windows = ROOT / "build" / "windows"
    payload = windows / "payload"
    if payload.exists():
        shutil.rmtree(payload)
    payload.mkdir()
    shutil.copytree(windows / "runtime" / "FM Solutions", payload / "app")
    shutil.copytree(windows / "runtime" / "FM Solutions Maintenance", payload / "maintenance")
    shutil.copytree(windows / "runtime" / "FM Solutions LAN", payload / "lan")
    require_win64(payload / "lan" / "FM Solutions LAN.exe")
    postgres = payload / "postgres"
    postgres.mkdir()
    for directory in ("bin", "lib", "share"):
        shutil.copytree(args.postgres / directory, postgres / directory)
    for license_file in args.postgres.glob("*license*.txt"):
        shutil.copy2(license_file, postgres)
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    for source, service_host in (
        ("PostgreSqlService.cs", postgres / "bin" / "FM Solutions PostgreSQL Service.exe"),
        ("LanService.cs", payload / "lan" / "FM Solutions LAN Service.exe"),
    ):
        subprocess.run([str(compiler), "/nologo", "/target:winexe", "/platform:x64",
                        "/reference:System.ServiceProcess.dll", f"/out:{service_host}",
                        str(ROOT / "installer" / source)], check=True)
        require_win64(service_host)
    shutil.copytree(args.chromium, payload / "browser",
                    ignore=shutil.ignore_patterns("interactive_ui_tests.exe", "setup.exe"))
    (payload / "seed").mkdir()
    shutil.copy2(seed, payload / "seed")
    shutil.copy2(manifest, payload / "seed")
    shutil.copy2(args.vc_redist, payload / "vc_redist.x64.exe")
    subprocess.run([str(args.iscc), f"/DPayload={payload}", f"/DBuildVersion={args.version}",
                    str(ROOT / "installer" / "fm-solutions.iss")], check=True)
    setup = ROOT / "dist" / "windows" / "FM Solutions Setup.exe"
    with setup.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    setup.with_suffix(".sha256").write_text(f"{checksum}  {setup.name}\n", encoding="ascii")
    print(f"Private release built at {setup}.")


if __name__ == "__main__":
    main()

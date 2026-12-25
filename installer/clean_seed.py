"""Build a fresh FM Solutions installer snapshot in a disposable PostgreSQL cluster."""

import argparse
import json
import os
import secrets
import socket
import subprocess
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from psycopg import sql
from psycopg.conninfo import make_conninfo

from shop.db import MASTERS, WORKSPACE_ID, business, initialize, open_database
from shop.importer import load_workspace, snapshot
from shop.installer_data import dump, file_digest, postgres_console, release_baseline, restore, validate_new_client, validate_seed


NUMBERING = {
    "receipt": "CRV",
    "payment": "CPV",
    "opening": "OB",
    "journal": "JV",
    "transfer": "TRF",
    "purchase": "PUR",
    "counter": "CS",
    "sale": "SC",
    "purchase-return": "PR",
    "sale-return": "SR",
    "breakage-receive": "BR",
    "breakage-dispatch": "BD",
}


def clean_workspace():
    today = datetime.now(ZoneInfo("Asia/Karachi")).date()
    year = today.year if today.month >= 7 else today.year - 1
    masters = {kind: [] for kind in MASTERS}
    defaults = (
        ("groups", "GR-1", "Trade Receivables", "تجارتی وصولیاں", {}),
        ("groups", "GR-2", "Trade Payables", "تجارتی ادائیگیاں", {}),
        ("groups", "GR-3", "Operating Expenses", "کاروباری اخراجات", {}),
        ("groups", "GR-4", "Other Income", "دیگر آمدنی", {}),
        ("parties", "S-1", "Purchase A/C", "خریداری اکاؤنٹ", {
            "accountType": "Supplier", "groupId": "gr-2", "openingBalance": 0, "openingType": "Credit",
        }),
        ("cash", "CA-1", "Main Cash Counter", "مرکزی نقد کاؤنٹر", {
            "openingBalance": 0, "openingType": "Debit",
        }),
        ("warehouses", "WH-1", "Main Warehouse", "مرکزی گودام", {}),
        ("methods", "PM-1", "Cash", "نقد", {}),
        ("units", "UN-1", "Pieces", "عدد", {}),
        ("categories", "CAT-1", "General", "عام", {}),
    )
    for kind, code, name, urdu, details in defaults:
        masters[kind].append({"id": code.lower(), "code": code, "name": name, "urdu": urdu, "active": True, **details})

    return {
        "version": 1,
        "clientId": WORKSPACE_ID,
        "data": {
            "profile": {
                "id": WORKSPACE_ID,
                "name": "FM Solutions",
                "urdu": "ایف ایم سولوشنز",
                "owner": "Shop owner",
                "country": "Pakistan",
                "city": "",
                "phone": "",
                "address": "",
                "logo": "",
                "financialYear": f"{year}–{year + 1}",
            },
            "settings": {
                "currency": "PKR",
                "decimalPrecision": 2,
                "paymentTerms": 30,
                "creditLimit": 0,
                "stockValuation": "weightedAverage",
                "breakageTreatment": "separate",
                "negativeStock": False,
                "invoiceFormat": "standard",
                "purchasePriceDefault": "item",
                "salePriceDefault": "item",
                "numbering": NUMBERING,
                "sessionTimeout": 30,
                "hideSetup": False,
                "protectSetup": False,
                "backupSchedule": "off",
                "backupTime": "18:00",
            },
            "masters": masters,
            "sequences": dict.fromkeys(NUMBERING, 0),
            "nextId": 1,
            "documents": [],
            "audit": [],
            "login": [],
            "superAdminId": "owner",
            "users": [{
                "id": "owner",
                "username": "superadmin",
                "name": "Shop owner",
                "active": True,
                "role": "Super Admin",
                "permissions": {},
            }],
        },
    }


def build_seed(bin_dir, output):
    output = output.resolve()
    if output.exists():
        raise ValueError("Choose a new release snapshot directory.")
    output.parent.mkdir(parents=True, exist_ok=True)
    suffix = ".exe" if os.name == "nt" else ""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PG")}
    if os.name == "nt":
        env["COMSPEC"] = str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe")

    with TemporaryDirectory(prefix=".fm-clean-", dir=output.parent) as temporary:
        staging = Path(temporary)
        tool_log = staging / "postgres-tool.log"

        def postgres_tool(name, *args):
            with tool_log.open("wb") as log:
                console = {**postgres_console(), "stdout": log, "stderr": subprocess.STDOUT}
                result = subprocess.run([bin_dir / (name + suffix), *args], cwd=bin_dir, env=env,
                                        timeout=90, **console)
            if result.returncode:
                print(tool_log.read_bytes().decode(errors="replace"), end="", flush=True)
                result.check_returncode()

        cluster = staging / "pg"
        password_file = staging / "postgres-password"
        password = secrets.token_urlsafe(32)
        password_file.write_text(password + "\n", encoding="ascii")
        try:
            postgres_tool("initdb", "-D", cluster, "--encoding=UTF8", "--locale=C", "--locale-provider=builtin",
                          "--builtin-locale=C.UTF-8", "--auth=scram-sha-256", "-U", "fm_seed", "--pwfile", password_file)
        finally:
            password_file.unlink(missing_ok=True)

        with socket.socket() as socket_handle:
            socket_handle.bind(("127.0.0.1", 0))
            port = socket_handle.getsockname()[1]
        with (cluster / "postgresql.conf").open("a", encoding="ascii") as config:
            config.write(f"\nlisten_addresses = '127.0.0.1'\nport = {port}\nunix_socket_directories = ''\n")

        server_log = staging / "postgres.log"
        try:
            postgres_tool("pg_ctl", "-D", cluster, "-w", "-l", server_log, "start")
            staging_dsn = make_conninfo(host="127.0.0.1", port=port, dbname="postgres", user="fm_seed",
                                        password=password, sslmode="disable")
            clean = clean_workspace()
            with open_database(staging_dsn) as conn:
                location = conn.execute("SHOW data_directory").fetchone()["data_directory"]
                if Path(location).resolve() != cluster.resolve():
                    raise ValueError("The database does not match the disposable cluster.")
                initialize(conn)
                load_workspace(conn, clean)
                baseline = release_baseline(conn)
                validate_seed(conn, baseline)

            package = staging / "package"
            package.mkdir()
            seed = package / "shop-starting-data.dump"
            dump(bin_dir, staging_dsn, seed)
            with open_database(staging_dsn) as conn:
                conn.autocommit = True
                verifier = conn.pgconn.encrypt_password(password.encode(), b"fm_seed_owner", b"scram-sha-256")
                conn.execute(sql.SQL("CREATE ROLE fm_seed_owner LOGIN PASSWORD {}").format(sql.Literal(verifier.decode())))
                conn.execute("CREATE DATABASE seed_check OWNER fm_seed_owner TEMPLATE template0")
            check_dsn = make_conninfo(staging_dsn, dbname="seed_check", user="fm_seed_owner")
            restore(bin_dir, check_dsn, seed)
            with open_database(check_dsn) as conn:
                validate_seed(conn, baseline)
                validate_new_client(conn)
                if snapshot(conn, business(conn)) != clean:
                    raise ValueError("The restored seed does not match the clean workspace.")
            manifest = {"sha256": file_digest(seed), "baseline": baseline}
            (package / "seed-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        finally:
            if (cluster / "postmaster.pid").is_file():
                postgres_tool("pg_ctl", "-D", cluster, "-w", "-m", "fast", "stop")
        package.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pg-bin", type=Path, required=True)
    args = parser.parse_args()
    build_seed(args.pg_bin.resolve(), args.output)
    print(f"Clean installer snapshot created at {args.output}.")

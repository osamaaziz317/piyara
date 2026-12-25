"""Local PostgreSQL connection, migrations and JSON representation."""

import hashlib
import json
import os
import sys
from datetime import UTC
from decimal import Decimal
from pathlib import Path

import psycopg
import simplejson
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb, set_json_loads

ROOT = Path(__file__).resolve().parent
WORKSPACE_ID = "FM-001"
MASTERS = (
    "parties",
    "items",
    "cities",
    "categories",
    "units",
    "groups",
    "warehouses",
    "cash",
    "banks",
    "methods",
    "salesmen",
)
TITLES = {
    "receipt": "Cash Receipt Voucher",
    "payment": "Cash Payment Voucher",
    "opening": "Opening Balance",
    "journal": "Journal Voucher",
    "transfer": "Account Transfer",
    "purchase": "Purchase Invoice",
    "counter": "Counter Sale",
    "sale": "Sale Credit",
    "purchase-return": "Purchase Return",
    "sale-return": "Sale Return",
    "breakage-receive": "Breakage Receive",
    "breakage-dispatch": "Breakage Dispatch",
}
FINANCIAL = {"receipt", "payment", "opening", "journal", "transfer"}


def config_dir():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "FM Solutions"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "fm-solutions"


def connection_string():
    if os.name == "nt" and getattr(sys, "frozen", False):
        from .windows_setup import installation_dir

        try:
            return (installation_dir() / "connection" / "database.dsn").read_text(encoding="utf-8").strip()
        except FileNotFoundError as error:
            raise ValueError("FM Solutions database setup is incomplete. Close this window and run FM Solutions Setup again.") from error
    path = config_dir() / "database.dsn"
    return os.environ.get("FM_SOLUTIONS_DATABASE_URL") or (
        path.read_text().strip() if path.exists() else "dbname=fm_solutions"
    )


def connect():
    return open_database(connection_string())


def open_database(dsn):
    conn = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5)
    set_json_loads(lambda raw: json.loads(raw, parse_float=Decimal), context=conn)
    return conn


def dumps(value):
    # The browser accepts JSON numbers. Monetary and stock calculations use Decimal.
    return simplejson.dumps(
        value,
        use_decimal=True,
        allow_nan=False,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def js(value):
    return Jsonb(value, dumps=dumps)


def fingerprint(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()


def migrations():
    return sorted((ROOT / "migrations").glob("*.sql"))


def initialize(conn):
    conn.execute("SELECT pg_advisory_xact_lock(741506438)")
    # A restored early installation can have the same version ledger under its previous name.
    if conn.execute(
        "SELECT to_regclass('business') IS NOT NULL AND to_regclass('fm_solutions_migration') IS NULL AS upgrade"
    ).fetchone()["upgrade"]:
        ledgers = conn.execute("""
            SELECT c.relname
            FROM pg_class c JOIN pg_constraint k ON k.conrelid=c.oid AND k.contype='p'
            JOIN pg_attribute a ON a.attrelid=c.oid AND k.conkey=ARRAY[a.attnum]
            WHERE c.relnamespace=current_schema()::regnamespace AND c.relkind='r'
              AND right(c.relname,10)='_migration' AND c.relnatts=1
              AND a.attname='version' AND a.atttypid='text'::regtype
        """).fetchall()
        if len(ledgers) != 1:
            raise ValueError("Could not identify the installed FM Solutions migration table.")
        ledger = sql.Identifier(ledgers[0]["relname"])
        if not conn.execute(sql.SQL("SELECT 1 FROM {} WHERE version='001_books'").format(ledger)).fetchone():
            raise ValueError("The installed version ledger does not contain the FM Solutions books schema.")
        conn.execute(sql.SQL("ALTER TABLE {} RENAME TO fm_solutions_migration").format(ledger))
        old_prefix = ledgers[0]["relname"] + "_"
        constraints = conn.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid='fm_solutions_migration'::regclass"
        ).fetchall()
        for constraint in constraints:
            name = constraint["conname"]
            if name.startswith(old_prefix):
                new_name = "fm_solutions_migration_" + name.removeprefix(old_prefix)
                conn.execute(
                    sql.SQL("ALTER TABLE fm_solutions_migration RENAME CONSTRAINT {} TO {}").format(
                        sql.Identifier(name), sql.Identifier(new_name)
                    )
                )
    conn.execute("CREATE TABLE IF NOT EXISTS fm_solutions_migration(version text PRIMARY KEY)")
    applied = {r["version"] for r in conn.execute("SELECT version FROM fm_solutions_migration")}
    for path in migrations():
        if path.stem not in applied:
            conn.execute(path.read_text(encoding="utf-8"), prepare=False)
            conn.execute("INSERT INTO fm_solutions_migration VALUES (%s)", (path.stem,))


def check_schema(conn, *, allow_rollback=False):
    if not conn.execute("SELECT to_regclass('fm_solutions_migration') AS name").fetchone()["name"]:
        raise ValueError("Initialize the database with python app.py init-db.")
    versions = [
        r["version"] for r in conn.execute("SELECT version FROM fm_solutions_migration ORDER BY version")
    ]
    expected = [p.stem for p in migrations()]
    if versions == expected:
        return
    # Source runs can use the books at 005 or 006. Never accept gaps or unknown migrations.
    pending = expected[len(versions):]
    if allow_rollback and versions == expected[:len(versions)] and pending in (
        ["006_workspace_name"],
        ["006_workspace_name", "007_installation_license"],
        ["007_installation_license"],
    ):
        return
    raise ValueError("Database schema mismatch. Check the app version and run init-db.")


def business(conn, lock=False):
    row = conn.execute("SELECT * FROM business" + (" FOR UPDATE" if lock else "")).fetchone()
    if not row:
        raise ValueError(
            "Import the FM Solutions backup using python app.py import-fm-solutions before opening the shop."
        )
    return row


def masters(conn):
    result = {kind: [] for kind in MASTERS}
    for r in conn.execute("SELECT kind,details FROM master ORDER BY position"):
        result[r["kind"]].append(r["details"])
    return result


def new_id(conn, prefix):
    row = conn.execute("UPDATE business SET next_id=next_id+1 RETURNING next_id-1 AS n").fetchone()
    return f"{prefix}-{row['n']}"


def add_event(conn, user, action, record, before=None, after=None, kind="audit"):
    from datetime import datetime

    item = {
        "id": new_id(conn, "event"),
        "time": datetime.now(UTC).isoformat(),
        "user": user["username"],
        "userName": user.get("name"),
        "action": action,
        "record": record,
        "before": before,
        "after": after,
        "device": "Desktop",
    }
    if kind == "login":
        item.update(username=user["username"], status=action)
    conn.execute(
        "INSERT INTO event(id,kind,details) VALUES(%s,%s,%s)",
        (item["id"], kind, js(item)),
    )

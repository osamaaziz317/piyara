"""Snapshot verification and PostgreSQL archive commands shared by the build and installer."""

import hashlib
import json
import os
import subprocess

from psycopg.conninfo import conninfo_to_dict, make_conninfo

from .db import WORKSPACE_ID, check_schema


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def postgres_console():
    if os.name != "nt":
        return {}
    startup = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW,
                                     wShowWindow=subprocess.SW_HIDE)
    return {"startupinfo": startup, "creationflags": subprocess.CREATE_NEW_CONSOLE,
            "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}


def archive_command(program, dsn, *args):
    params = conninfo_to_dict(dsn)
    env = os.environ.copy()
    password = params.pop("password", None)
    if password is not None:
        env["PGPASSWORD"] = password
    result = subprocess.run([str(program), "--no-password", "--dbname", make_conninfo(**params), *map(str, args)],
                            env=env, timeout=300, **postgres_console())
    if result.stdout:
        print(result.stdout.decode(errors="replace"), end="", flush=True)
    result.check_returncode()


def dump(bin_dir, dsn, path):
    archive_command(bin_dir / ("pg_dump.exe" if os.name == "nt" else "pg_dump"), dsn,
                    "--format=custom", "--file", path)


def restore(bin_dir, dsn, path):
    archive_command(bin_dir / ("pg_restore.exe" if os.name == "nt" else "pg_restore"), dsn,
                    "--single-transaction", "--no-owner", "--no-acl", path)


def release_baseline(conn):
    check_schema(conn)
    workspace = conn.execute("SELECT id, owner_id, sequences, next_id FROM business").fetchone()
    if not workspace or workspace["id"] != WORKSPACE_ID or not workspace["owner_id"]:
        raise ValueError("Expected the FM Solutions shop and owner in the starting data.")
    queries = {
        "migrations": "SELECT version FROM fm_solutions_migration ORDER BY version",
        "documents": "SELECT kind, status, count(*) AS count FROM document GROUP BY kind, status ORDER BY kind, status",
        "masters": "SELECT kind, count(*) AS count FROM master GROUP BY kind ORDER BY kind",
        "staff": "SELECT count(*) AS count FROM staff",
        "stock": """SELECT item, warehouse, damaged, sum(quantity) AS quantity, sum(value) AS value
                    FROM movement GROUP BY item, warehouse, damaged ORDER BY item, warehouse, damaged""",
        "ledger": """SELECT account, sum(debit) AS debit, sum(credit) AS credit
                     FROM journal GROUP BY account ORDER BY account""",
    }
    baseline = {name: conn.execute(query).fetchall() for name, query in queries.items()}
    baseline["workspace"] = workspace
    return json.loads(json.dumps(baseline, default=str))


def validate_seed(conn, expected):
    if release_baseline(conn) != expected:
        raise ValueError("The restored books differ from the installer snapshot manifest.")
    if conn.execute("""
        SELECT EXISTS (SELECT 1 FROM sessions) OR EXISTS (SELECT 1 FROM saved_request)
            OR EXISTS (SELECT 1 FROM staff WHERE password_hash IS NOT NULL)
            OR EXISTS (SELECT 1 FROM business WHERE remembered <> '') AS login_data
    """).fetchone()["login_data"]:
        raise ValueError("The snapshot unexpectedly contains previous login data.")

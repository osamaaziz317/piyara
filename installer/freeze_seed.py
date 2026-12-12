"""Freeze the configured shop into a private release snapshot using a disposable PostgreSQL 18 cluster."""

import argparse
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from psycopg.conninfo import make_conninfo

from shop.db import connection_string, open_database
from shop.installer_data import archive_command, dump, file_digest, release_baseline, restore, validate_seed


def freeze(bin_dir, output):
    source = connection_string()
    output = output.resolve()
    if output.exists():
        raise ValueError("Choose a new release snapshot directory.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="fm-seed-", dir="/tmp") as temporary:
        temp = Path(temporary)
        cluster = temp / "pg"
        with open_database(source) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            snapshot = conn.execute("SELECT pg_export_snapshot() AS id").fetchone()["id"]
            expected = release_baseline(conn)
            archive_command(bin_dir / "pg_dump", source, "--format=custom", "--snapshot", snapshot,
                            "--file", temp / "source.dump")
        subprocess.run([bin_dir / "initdb", "-D", cluster, "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust"],
                       check=True, stdout=subprocess.DEVNULL)
        ctl = [bin_dir / "pg_ctl", "-D", cluster, "-w"]
        subprocess.run([*ctl, "-l", temp / "postgres.log", "-o", f"-k {temp} -c listen_addresses=''", "start"],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            maintenance = make_conninfo(host=str(temp), port=5432, dbname="postgres")
            with open_database(maintenance) as conn:
                conn.autocommit = True
                conn.execute("CREATE DATABASE seed")
            staging = make_conninfo(maintenance, dbname="seed")
            restore(bin_dir, staging, temp / "source.dump")
            with open_database(staging) as conn:
                conn.execute("DELETE FROM sessions")
                conn.execute("DELETE FROM saved_request")
                conn.execute("UPDATE staff SET password_hash=NULL")
                conn.execute("UPDATE business SET remembered=''")
                validate_seed(conn, expected)
            with TemporaryDirectory(prefix=".fm-release-", dir=output.parent) as package:
                package = Path(package)
                seed = package / "shop-starting-data.dump"
                dump(bin_dir, staging, seed)
                manifest = {"sha256": file_digest(seed), "baseline": expected}
                (package / "seed-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                os.rename(package, output)
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pg-bin", type=Path, default=Path("/usr/lib/postgresql/18/bin"))
    args = parser.parse_args()
    os.umask(0o077)
    freeze(args.pg_bin.resolve(), args.output)
    print("Frozen shop snapshot created.")

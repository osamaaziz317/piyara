"""Windows LAN service worker. The service host owns the control pipes."""

import sys
import time
from pathlib import Path

import psycopg

from shop.db import check_schema, connect
from shop.desktop_api import desktop_license, installation_identity
from shop.network import SharedBooks, installed_role
from shop.windows_setup import installation_dir


def ready_database():
    deadline = time.monotonic() + 25
    while True:
        try:
            with connect() as conn:
                check_schema(conn, allow_rollback=False)
                return installation_identity(conn)
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)


def run():
    root = installation_dir()
    if sys.argv[1:] != ["--lan-server"] or installed_role(root) != "server":
        raise ValueError("Main Server mode is required.")
    directory = root / "lan"
    config = Path(__file__).resolve().with_name("fm-license.json")
    license_client = desktop_license(config, ready_database(), directory, background_service=True)
    books = SharedBooks(directory, license_client)
    license_client.start(wait_for_check=False)
    try:
        books.server.start()
        try:
            print("READY", flush=True)
            for command in sys.stdin:
                if command.strip() == "STOP":
                    break
        finally:
            books.server.stop()
    finally:
        license_client.stop()


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        # The service log must never contain a connection string or credentials.
        print(f"Main Server could not run ({type(error).__name__}).", file=sys.stderr)
        sys.exit(1)

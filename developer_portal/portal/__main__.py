"""Configure signing keys, initialize the database, and set a developer password."""

import argparse
import getpass
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import database, security


def main():
    parser = argparse.ArgumentParser(prog="python -m portal")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("keygen", help="Print a new portal signing key pair")
    commands.add_parser("migrate", help="Initialize the portal database")
    admin = commands.add_parser("admin", help="Set or replace a developer's password")
    admin.add_argument("username")
    args = parser.parse_args()

    if args.command == "keygen":
        key = Ed25519PrivateKey.generate()
        print("PORTAL_SIGNING_KEY=" + security.encode(key.private_bytes_raw()))
        print("Desktop verification key: " + security.encode(key.public_key().public_bytes_raw()))
    elif args.command == "migrate":
        database.migrate(database.database_url())
        print("Portal database is ready.")
    else:
        username = args.username.strip().lower()
        if not re.fullmatch(r"[a-z0-9._@-]{1,80}", username):
            admin.error("Use 1 to 80 letters, digits, or . _ @ - for the username.")
        password = getpass.getpass("Developer password: ")
        if not 12 <= len(password) <= 256:
            admin.error("Use 12 to 256 characters for the developer password.")
        if password != getpass.getpass("Confirm password: "):
            admin.error("Passwords differ.")
        with database.connect(database.database_url()) as conn:
            database.set_developer(conn, username, security.password_hash(password))
        print("Developer account is ready.")


if __name__ == "__main__":
    main()

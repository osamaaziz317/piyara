"""Run a local portal or generate credentials for a private environment."""

import argparse
import getpass
import os
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import config, security


def local_app(directory=None):
    from .app import PORTAL_ROOT, configured_origin, create_app
    from .server import provision
    from .storage import STATE_FILENAME

    if any(os.getenv(name) for name in ("PORTAL_SIGNING_KEY", "PORTAL_ADMIN_PASSWORD_HASH", "PORTAL_STATE_FILE")):
        return create_app()

    directory = directory or PORTAL_ROOT / "data"
    directory.mkdir(mode=0o700, exist_ok=True)
    origin = configured_origin(os.getenv("PORTAL_PUBLIC_ORIGIN"))
    credentials = provision(directory, origin)
    os.environ["PORTAL_SIGNING_KEY"] = credentials["signing_key"]
    os.environ["PORTAL_ADMIN_PASSWORD_HASH"] = credentials["password_hash"]
    login = directory / "private" / "developer-login.txt"
    if login.exists():
        print(f"Save your local login from {login} before signing in.")
    return create_app(state_path=directory / STATE_FILENAME, initial_login=login,
                      recovery_directory=directory / "private")


def main():
    parser = argparse.ArgumentParser(prog="python -m portal")
    commands = parser.add_subparsers(dest="command", required=False)
    commands.add_parser("run", help="Start the local portal")
    commands.add_parser("keygen", help="Print a new portal signing key pair")
    admin = commands.add_parser("admin", help="Generate a developer password hash")
    admin.add_argument("username")
    args = parser.parse_args()

    if args.command in (None, "run"):
        import uvicorn

        uvicorn.run(local_app(), host=config.HOST, port=config.PORT, workers=1)
    elif args.command == "keygen":
        key = Ed25519PrivateKey.generate()
        print("SIGNING_KEY = " + repr(security.encode(key.private_bytes_raw())))
        print("VERIFICATION_KEY = " + repr(security.encode(key.public_key().public_bytes_raw())))
    else:
        username = args.username.strip().lower()
        if not re.fullmatch(r"[a-z0-9._@-]{1,80}", username):
            admin.error("Use 1 to 80 letters, digits, or . _ @ - for the username.")
        password = getpass.getpass("Developer password: ")
        if not 12 <= len(password) <= 256:
            admin.error("Use 12 to 256 characters for the developer password.")
        if password != getpass.getpass("Confirm password: "):
            admin.error("Passwords differ.")
        print("ADMIN_USERNAME = " + repr(username))
        print("ADMIN_PASSWORD_HASH = " + repr(security.password_hash(password)))


if __name__ == "__main__":
    main()

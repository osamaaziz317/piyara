"""Run the portal or print credentials to paste into config.py."""

import argparse
import getpass
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import config, security


def main():
    parser = argparse.ArgumentParser(prog="python -m portal")
    commands = parser.add_subparsers(dest="command", required=False)
    commands.add_parser("run", help="Start the portal using config.py")
    commands.add_parser("keygen", help="Print a new portal signing key pair")
    admin = commands.add_parser("admin", help="Print developer credentials for config.py")
    admin.add_argument("username")
    args = parser.parse_args()

    if args.command in (None, "run"):
        import uvicorn

        uvicorn.run("portal.app:create_app", factory=True, host=config.HOST, port=config.PORT, workers=1)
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

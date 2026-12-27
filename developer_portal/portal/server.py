"""Container entry point for a single portal on persistent storage."""

import json
import os
import secrets
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import security


def data_directory():
    directory = Path("/app/data")
    if os.getenv("RAILWAY_PROJECT_ID"):
        if os.getenv("RAILWAY_VOLUME_MOUNT_PATH") != directory.as_posix():
            raise RuntimeError("Attach the portal volume at /app/data before deploying.")
        if not os.getenv("PORTAL_PUBLIC_ORIGIN", "").startswith("https://"):
            raise RuntimeError("Set PORTAL_PUBLIC_ORIGIN to the HTTPS portal address.")
        if os.getenv("PORTAL_STATE_FILE", "/app/data/portal_state.py") != "/app/data/portal_state.py":
            raise RuntimeError("Keep portal_state.py on the portal volume.")
    return directory


def prepare_volume(directory):
    if not directory.is_dir() or directory.is_symlink():
        raise RuntimeError("Portal data directory is unavailable.")
    if os.geteuid() == 0:
        # Railway mounts the volume as root. Only the mount point needs chown.
        import pwd

        user = pwd.getpwnam("portal")
        os.chown(directory, user.pw_uid, user.pw_gid)
        os.chmod(directory, 0o700)
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
    if not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
        raise RuntimeError("The portal account cannot write to the data directory.")


def provision(directory, origin, *, recovered_key=None, recovery_backup=None):
    """Create new installation credentials on the volume, then reuse them across boots."""
    private = directory / "private"
    if recovered_key is not None and private.exists():
        raise RuntimeError("Refusing to overwrite portal credentials.")
    if not private.exists():
        if any((directory / name).exists() for name in ("portal_state.py", "portal-state.txt")):
            raise RuntimeError("Restore the missing credentials before opening an existing portal.")
        key = recovered_key if recovered_key is not None else Ed25519PrivateKey.generate()
        password = secrets.token_urlsafe(24)
        values = {
            "signing_key": security.encode(key.private_bytes_raw()),
            "password_hash": security.password_hash(password),
        }
        # Publish the initial login and its verifier together, even if startup is interrupted.
        with tempfile.TemporaryDirectory(dir=directory) as scratch:
            temp = Path(scratch)
            if recovery_backup is not None:
                from .recovery import FILENAME

                (temp / FILENAME).write_bytes(recovery_backup)
            (temp / "server.json").write_text(json.dumps(values), encoding="utf-8")
            (temp / "developer-login.txt").write_text(
                f"Portal  {origin}/login\nUsername  developer\nPassword  {password}\n", encoding="utf-8"
            )
            temp.rename(private)

    values = json.loads((private / "server.json").read_text(encoding="utf-8"))
    key = security.signing_key(values["signing_key"])
    desktop = {"portal_url": origin, "public_key": security.encode(key.public_key().public_bytes_raw())}
    (private / "fm-license.json").write_text(json.dumps(desktop, indent=2) + "\n", encoding="utf-8")
    return values


def main():
    os.umask(0o077)
    directory = data_directory()
    prepare_volume(directory)
    initial_login = None
    external_credentials = os.getenv("PORTAL_SIGNING_KEY") or os.getenv("PORTAL_ADMIN_PASSWORD_HASH")
    if os.getenv("RAILWAY_PROJECT_ID") or (not external_credentials and (directory / "private").is_dir()):
        from .recovery import prepare_for_recipient

        credentials = provision(directory, os.environ["PORTAL_PUBLIC_ORIGIN"])
        try:
            prepare_for_recipient(directory / "private", security.signing_key(credentials["signing_key"]),
                                  Path(__file__).with_name("recovery-recipient.json"))
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            print("Could not prepare the encrypted backup. Check the recipient settings and volume.")
        os.environ["PORTAL_SIGNING_KEY"] = credentials["signing_key"]
        os.environ["PORTAL_ADMIN_PASSWORD_HASH"] = credentials["password_hash"]
        initial_login = directory / "private" / "developer-login.txt"

    import uvicorn

    from .app import create_app

    app = create_app(initial_login=initial_login, recovery_directory=directory / "private")
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")), access_log=False)


if __name__ == "__main__":
    main()

"""ASGI entry point for the hosted developer portal."""

from os import getenv

from portal.app import create_app


required_settings = ("PORTAL_PUBLIC_ORIGIN", "PORTAL_ADMIN_PASSWORD_HASH", "PORTAL_SIGNING_KEY")
missing_settings = [name for name in required_settings if not getenv(name, "").strip()]
if missing_settings:
    raise RuntimeError("Set the required portal environment variables: " + ", ".join(missing_settings))
if not getenv("PORTAL_PUBLIC_ORIGIN", "").startswith("https://"):
    raise RuntimeError("Set PORTAL_PUBLIC_ORIGIN to the portal's HTTPS origin.")

app = create_app()

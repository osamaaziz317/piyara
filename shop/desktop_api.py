"""Shared license and session checks for the local desktop and the LAN service."""

from uuid import UUID

from . import api
from .db import connect
from .licensing import LicenseClient, LicenseError, read_license_config


def installation_identity(conn):
    value = conn.execute("SELECT current_setting('fm_solutions.installation', true) AS id").fetchone()["id"]
    if not value:
        raise ValueError("The shop database needs an FM Solutions installation ID.")
    return str(UUID(value))


def desktop_license(config, identity, directory, *, allow_loopback=False, background_service=False):
    def invalidate_sessions():
        with connect() as conn:
            conn.execute("DELETE FROM sessions")

    settings = read_license_config(config, allow_insecure_loopback=allow_loopback)
    portal_url = settings.get("portal_url")
    return LicenseClient(
        portal_url, settings["public_key"], identity, directory / "licenses" / f"{identity}.bin",
        on_lock=invalidate_sessions, allow_insecure_loopback=allow_loopback,
        allow_portal_selection=True, background_service=background_service,
    )


def licensed_request(client, payload, token, *, network=None):
    op = payload.get("op")
    if op == "licenseStatus":
        status = client.status() if client else {"state": "enabled", "offline": False, "expires_at": None}
        return {"value": status}, 200, None
    if op == "activateLicense" and client:
        portal_url = payload.get("portalUrl")
        if not isinstance(portal_url, str) or not portal_url.strip() or len(portal_url) > 2048:
            return {"error": "Enter the developer portal address."}, 400, None
        try:
            status = client.activate(payload.get("code"), portal_url=portal_url)
            return {"value": status}, 200, None
        except LicenseError as error:
            return {"error": str(error)}, 409, None
    if not client:
        # Source preview only. Both frozen launchers require their bundled key.
        return api.request(payload, token, network=network)
    with client.access() as access:
        if access["state"] != "enabled":
            return {"error": "FM Solutions access is locked.", "license": access}, 423, ""
        result, status, cookie = api.request(payload, token, network=network)
        if op in ("claimOwner", "signIn", "signOut", "bootstrap", "status") and status == 200:
            value = result["value"]
            session = value.get("session")
            client.set_username(session["username"] if session else value.get("username"))
        return result, status, cookie

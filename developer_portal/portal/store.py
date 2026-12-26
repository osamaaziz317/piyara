"""Portal state held in Python variables for the lifetime of one server process."""

import re
import secrets
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import RLock

from . import config
from .security import digest

DEVELOPERS = {}
SESSIONS = {}
LICENSES = {}
ACCESS_AUDIT = []
_LOCK = RLock()


@contextmanager
def locked():
    """Serialize a complete state transition across FastAPI worker threads."""
    with _LOCK:
        yield


class InstallationConflict(ValueError):
    pass


def developer_credentials():
    username = config.ADMIN_USERNAME.strip().lower()
    hashed = config.ADMIN_PASSWORD_HASH
    if not re.fullmatch(r"[a-z0-9._@-]{1,80}", username):
        raise RuntimeError("Set a valid config.ADMIN_USERNAME.")
    if not re.fullmatch(r"[0-9a-f]{32}\$[0-9a-f]{64}", hashed):
        raise RuntimeError("Set config.ADMIN_PASSWORD_HASH using python -m portal admin developer.")
    return username, hashed


def configure_developer(username, hashed):
    with locked():
        if DEVELOPERS.get(username) != hashed:
            set_developer(username, hashed)


def now():
    return datetime.now(UTC)


def audit(license_id, developer, action, version):
    ACCESS_AUDIT.append(dict(license_id=license_id, developer_username=developer,
                             action=action, version=version, happened_at=now()))


def create_license(label, developer):
    code = secrets.token_urlsafe(24)
    license_id = uuid.uuid4()
    LICENSES[license_id] = dict(
        id=license_id, label=label, enabled=True, version=1,
        activation_hash=digest(code), activation_expires_at=now() + timedelta(days=7),
        installation_id=None, device_hash=None, last_seen=None, username=None,
        app_state=None, applied_version=None, applied_enabled=None, deleted_at=None,
    )
    audit(license_id, developer, "created", 1)
    return code


def active(license_id):
    row = LICENSES.get(license_id)
    return row if row and row["deleted_at"] is None else None


def delete_license(license_id, developer):
    row = active(license_id)
    if row:
        row.update(deleted_at=now(), activation_expires_at=now(), enabled=False,
                   installation_id=None, device_hash=None)
        audit(license_id, developer, "deleted", row["version"])


def replace_device(license_id, developer):
    row = active(license_id)
    if row is None:
        return None
    code = secrets.token_urlsafe(24)
    row.update(activation_hash=digest(code), activation_expires_at=now() + timedelta(days=7),
               installation_id=None, device_hash=None, last_seen=None, username=None,
               app_state=None, applied_version=None, applied_enabled=None, version=row["version"] + 1)
    audit(license_id, developer, "replacement", row["version"])
    return code


def set_access(license_id, enabled, developer):
    row = active(license_id)
    if row is None:
        return False
    if row["enabled"] != enabled:
        row.update(enabled=enabled, version=row["version"] + 1)
        audit(license_id, developer, "enabled" if enabled else "disabled", row["version"])
    return True


def activate(installation_id, code, credential):
    row = next((r for r in LICENSES.values()
                if r["deleted_at"] is None and r["activation_hash"] == digest(code)), None)
    if row is None:
        return None
    hashed = digest(credential)
    if row["installation_id"] is not None:
        return dict(row) if (row["installation_id"], row["device_hash"]) == (installation_id, hashed) else None
    if row["activation_expires_at"] <= now():
        return None
    if any(r["deleted_at"] is None and
           (r["installation_id"] == installation_id or r["device_hash"] == hashed)
           for r in LICENSES.values()):
        raise InstallationConflict()
    row.update(installation_id=installation_id, device_hash=hashed)
    return dict(row)


def heartbeat(installation_id, credential, username, app_state, applied_version, applied_enabled):
    row = next((r for r in LICENSES.values() if r["deleted_at"] is None and
                r["installation_id"] == installation_id and r["device_hash"] == digest(credential)), None)
    if row is None:
        return None
    row.update(last_seen=now(), username=username if username is not None else row["username"], app_state=app_state)
    if row["version"] == applied_version and row["enabled"] == applied_enabled:
        row.update(applied_version=applied_version, applied_enabled=applied_enabled)
    return dict(row)


def license_rows():
    return [dict(r, online=bool(r["last_seen"] and r["last_seen"] > now() - timedelta(seconds=90)),
                 has_device=r["installation_id"] is not None)
            for r in sorted(LICENSES.values(), key=lambda r: (r["label"].lower(), r["id"]))
            if r["deleted_at"] is None]


def developer_hash(username):
    return DEVELOPERS.get(username)


def create_session(username, verified_hash):
    if username not in DEVELOPERS or DEVELOPERS[username] != verified_hash:
        return None
    current = now()
    for token in list(SESSIONS):
        if SESSIONS[token]["expires_at"] <= current:
            del SESSIONS[token]
    token = secrets.token_urlsafe(32)
    SESSIONS[digest(token)] = dict(username=username, expires_at=current + timedelta(hours=12))
    return token


def session_developer(token):
    row = SESSIONS.get(digest(token))
    return row["username"] if row and row["expires_at"] > now() else None


def save_activation_notice(token, code):
    # Each tab gets its own redirect. Only that session can collect the code.
    notices = SESSIONS[digest(token)].setdefault("notices", {})
    current = now()
    for key in list(notices):
        if notices[key]["expires_at"] <= current:
            del notices[key]
    notice_id = secrets.token_urlsafe(16)
    notices[notice_id] = dict(activation_hash=digest(code), expires_at=current + timedelta(minutes=2))
    return notice_id


def take_activation_notice(token, notice_id, code):
    session = SESSIONS.get(digest(token))
    if session:
        notice = session.get("notices", {}).pop(notice_id, None)
        if notice and notice["expires_at"] > now() and notice["activation_hash"] == digest(code):
            for row in LICENSES.values():
                if row["deleted_at"] is None and row["activation_hash"] == notice["activation_hash"]:
                    return row["label"]
    return None


def delete_session(token):
    SESSIONS.pop(digest(token), None)


def set_developer(username, hashed_password):
    DEVELOPERS[username] = hashed_password
    for token in list(SESSIONS):
        if SESSIONS[token]["username"] == username:
            del SESSIONS[token]

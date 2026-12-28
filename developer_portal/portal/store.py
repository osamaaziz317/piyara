"""Validated licenses, sessions and audit records for one portal dictionary."""

import calendar
import os
import re
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PositiveInt, model_validator
from typing_extensions import NotRequired, TypedDict

from . import config
from .security import digest


class InstallationConflict(ValueError):
    pass


def developer_credentials():
    username = config.ADMIN_USERNAME.strip().lower()
    hashed = os.getenv("PORTAL_ADMIN_PASSWORD_HASH", config.ADMIN_PASSWORD_HASH)
    if not re.fullmatch(r"[a-z0-9._@-]{1,80}", username):
        raise RuntimeError("Set a valid config.ADMIN_USERNAME.")
    if not re.fullmatch(r"[0-9a-f]{32}\$[0-9a-f]{64}", hashed):
        raise RuntimeError("Set PORTAL_ADMIN_PASSWORD_HASH using python -m portal admin developer.")
    return username, hashed


def now():
    return datetime.now(UTC)


def billing_today():
    return now().astimezone(timezone(timedelta(hours=5))).date()


# Keep the next due date representable even for dates in imported backups.
MAX_PAYMENT_MONTHS = 1000 * 12 - 1


class Billing(TypedDict):
    activated_on: Annotated[date, Field(le=date.max.replace(year=date.max.year - 1000))]
    payments: Annotated[list[date], Field(max_length=MAX_PAYMENT_MONTHS)]


def payment_due(billing: Billing):
    # Always count from activation so January 31 -> February 28 -> March 31.
    start = billing["activated_on"]
    year_offset, month_index = divmod(start.month + len(billing["payments"]), 12)
    year, month = start.year + year_offset, month_index + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


class Notice(TypedDict):
    activation_hash: str
    expires_at: AwareDatetime


class Session(TypedDict):
    username: str
    account: str
    expires_at: AwareDatetime
    notices: dict[str, Notice]


class License(TypedDict):
    id: uuid.UUID
    label: str
    enabled: bool
    version: PositiveInt
    activation_hash: str
    activation_expires_at: AwareDatetime
    installation_id: uuid.UUID | None
    device_hash: str | None
    last_seen: AwareDatetime | None
    username: str | None
    app_state: Literal["login", "signed_in", "locked"] | None
    desktop_open: NotRequired[bool | None]
    applied_version: PositiveInt | None
    applied_enabled: bool | None
    deleted_at: AwareDatetime | None
    billing: NotRequired[Billing]


class Event(TypedDict):
    license_id: uuid.UUID
    developer_username: str
    action: Literal["created", "deleted", "replacement", "enabled", "disabled"]
    version: PositiveInt
    happened_at: AwareDatetime


class PortalState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    format_version: Literal[1]
    sessions: dict[str, Session]
    licenses: dict[uuid.UUID, License]
    access_audit: list[Event]

    @classmethod
    def empty(cls):
        return cls(format_version=1, sessions={}, licenses={}, access_audit=[])

    @model_validator(mode="after")
    def check_bindings(self):
        devices, credentials = set(), set()
        for license_id, row in self.licenses.items():
            device, credential = row["installation_id"], row["device_hash"]
            if license_id != row["id"] or (device is None) != (credential is None):
                raise ValueError("Inconsistent license record")
            if device is not None:
                if device in devices or credential in credentials:
                    raise ValueError("Duplicate device binding")
                devices.add(device)
                credentials.add(credential)
        return self

    def audit(self, license_id, developer, action, version):
        self.access_audit.append(dict(
            license_id=license_id, developer_username=developer,
            action=action, version=version, happened_at=now(),
        ))

    def create_license(self, label, developer):
        code = secrets.token_urlsafe(24)
        license_id = uuid.uuid4()
        self.licenses[license_id] = dict(
            id=license_id, label=label, enabled=True, version=1,
            activation_hash=digest(code), activation_expires_at=now() + timedelta(days=7),
            installation_id=None, device_hash=None, last_seen=None, username=None,
            app_state=None, applied_version=None, applied_enabled=None, deleted_at=None,
        )
        self.audit(license_id, developer, "created", 1)
        return code

    def active(self, license_id):
        row = self.licenses.get(license_id)
        return row if row and row["deleted_at"] is None else None

    def delete_license(self, license_id, developer):
        row = self.active(license_id)
        if row:
            row.update(deleted_at=now(), activation_expires_at=now(), enabled=False,
                       installation_id=None, device_hash=None)
            self.audit(license_id, developer, "deleted", row["version"])

    def replace_device(self, license_id, developer):
        row = self.active(license_id)
        if row is None:
            return None
        code = secrets.token_urlsafe(24)
        row.update(activation_hash=digest(code), activation_expires_at=now() + timedelta(days=7),
                   installation_id=None, device_hash=None, last_seen=None, username=None,
                   app_state=None, applied_version=None, applied_enabled=None, version=row["version"] + 1)
        row.pop("desktop_open", None)
        self.audit(license_id, developer, "replacement", row["version"])
        return code

    def set_access(self, license_id, enabled, developer):
        row = self.active(license_id)
        if row is None:
            return False
        if row["enabled"] != enabled:
            row.update(enabled=enabled, version=row["version"] + 1)
            self.audit(license_id, developer, "enabled" if enabled else "disabled", row["version"])
        return True

    def activate(self, installation_id, code, credential):
        activation_hash = digest(code)
        row = next((r for r in self.licenses.values()
                    if r["deleted_at"] is None and r["activation_hash"] == activation_hash), None)
        if row is None:
            return None
        hashed = digest(credential)
        if row["installation_id"] is not None:
            return dict(row) if (row["installation_id"], row["device_hash"]) == (installation_id, hashed) else None
        if row["activation_expires_at"] <= now():
            return None
        if any(r["deleted_at"] is None and
               (r["installation_id"] == installation_id or r["device_hash"] == hashed)
               for r in self.licenses.values()):
            raise InstallationConflict()
        row.update(installation_id=installation_id, device_hash=hashed)
        row.setdefault("billing", Billing(activated_on=billing_today(), payments=[]))
        return dict(row)

    def heartbeat(self, installation_id, credential, username, app_state, applied_version, applied_enabled,
                  desktop_open=None):
        row = next((r for r in self.licenses.values() if r["deleted_at"] is None and
                    r["installation_id"] == installation_id and r["device_hash"] == digest(credential)), None)
        if row is None:
            return None
        row.update(last_seen=now(), username=username if username is not None else row["username"],
                   app_state=app_state, desktop_open=desktop_open)
        if row["version"] == applied_version and row["enabled"] == applied_enabled:
            row.update(applied_version=applied_version, applied_enabled=applied_enabled)
        return dict(row)

    def license_rows(self):
        cutoff = now() - timedelta(seconds=90)
        return [dict(r, online=bool(r.get("desktop_open") is not False and r["last_seen"] and r["last_seen"] > cutoff),
                     has_device=r["installation_id"] is not None)
                for r in sorted(self.licenses.values(), key=lambda r: (r["label"].lower(), r["id"]))
                if r["deleted_at"] is None]

    def create_session(self, username, account):
        current = now()
        for token, session in list(self.sessions.items()):
            if session["expires_at"] <= current or session["account"] != account:
                del self.sessions[token]
        token = secrets.token_urlsafe(32)
        self.sessions[digest(token)] = dict(username=username, account=account,
                                            expires_at=current + timedelta(hours=12), notices={})
        return token

    def session_developer(self, token, account):
        row = self.sessions.get(digest(token))
        if row and row["expires_at"] > now() and row["account"] == account:
            return row["username"]
        return None

    def save_activation_notice(self, token, code):
        # Each tab gets its own redirect. Only that session can collect the code.
        notices = self.sessions[digest(token)]["notices"]
        current = now()
        for key in list(notices):
            if notices[key]["expires_at"] <= current:
                del notices[key]
        notice_id = secrets.token_urlsafe(16)
        notices[notice_id] = dict(activation_hash=digest(code), expires_at=current + timedelta(minutes=2))
        return notice_id

    def take_activation_notice(self, token, notice_id, code):
        session = self.sessions.get(digest(token))
        if session:
            notice = session["notices"].pop(notice_id, None)
            if notice and notice["expires_at"] > now() and notice["activation_hash"] == digest(code):
                for row in self.licenses.values():
                    if row["deleted_at"] is None and row["activation_hash"] == notice["activation_hash"]:
                        return row["label"]
        return None

    def delete_session(self, token):
        self.sessions.pop(digest(token), None)

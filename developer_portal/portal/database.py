"""Shared PostgreSQL state for the hosted portal."""

import secrets
import uuid
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .security import digest


def connect(dsn):
    return PortalConnection.connect(dsn, row_factory=dict_row, connect_timeout=5, prepare_threshold=None)


def configure(dsn, username, hashed_password):
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with connect(dsn) as conn:
        # Serialize cold starts. A worker restart must preserve every active session.
        conn.execute("SELECT pg_advisory_xact_lock(1119341568)")
        conn.execute(schema)
        if conn.developer_hash(username) != hashed_password:
            conn.set_developer(username, hashed_password)


class PortalConnection(psycopg.Connection):
    def audit(self, license_id, developer, action, version):
        self.execute(
            "INSERT INTO portal_access_audit (license_id, developer_username, action, version) "
            "VALUES (%s, %s, %s, %s)",
            (license_id, developer, action, version),
        )

    def create_license(self, label, developer):
        code = secrets.token_urlsafe(24)
        license_id = uuid.uuid4()
        self.execute(
            "INSERT INTO portal_licenses (id, label, activation_hash, activation_expires_at) "
            "VALUES (%s, %s, %s, clock_timestamp() + interval '7 days')",
            (license_id, label, digest(code)),
        )
        self.audit(license_id, developer, "created", 1)
        return code

    def delete_license(self, license_id, developer):
        row = self.execute(
            """UPDATE portal_licenses
                  SET deleted_at = clock_timestamp(), activation_expires_at = clock_timestamp(),
                      enabled = false, installation_id = NULL, device_hash = NULL
                WHERE id = %s AND deleted_at IS NULL
                RETURNING version""", (license_id,),
        ).fetchone()
        if row:
            self.audit(license_id, developer, "deleted", row["version"])

    def replace_device(self, license_id, developer):
        code = secrets.token_urlsafe(24)
        row = self.execute(
            """UPDATE portal_licenses SET
                activation_hash = %s,
                activation_expires_at = clock_timestamp() + interval '7 days',
                installation_id = NULL, device_hash = NULL, last_seen = NULL, username = NULL,
                app_state = NULL, applied_version = NULL, applied_enabled = NULL, version = version + 1
               WHERE id = %s AND deleted_at IS NULL RETURNING version""",
            (digest(code), license_id),
        ).fetchone()
        if row is None:
            return None
        self.audit(license_id, developer, "replacement", row["version"])
        return code

    def set_access(self, license_id, enabled, developer):
        row = self.execute(
            "SELECT enabled, version FROM portal_licenses WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
            (license_id,),
        ).fetchone()
        if row is None:
            return False
        if row["enabled"] != enabled:
            version = row["version"] + 1
            self.execute(
                "UPDATE portal_licenses SET enabled = %s, version = %s WHERE id = %s",
                (enabled, version, license_id),
            )
            self.audit(license_id, developer, "enabled" if enabled else "disabled", version)
        return True

    def activate(self, installation_id, code, credential):
        hashed_code = digest(code)
        hashed_device = digest(credential)
        row = self.execute(
            """SELECT installation_id, device_hash, version, enabled,
                      activation_expires_at > clock_timestamp() AS unexpired
               FROM portal_licenses WHERE activation_hash = %s AND deleted_at IS NULL FOR UPDATE""",
            (hashed_code,),
        ).fetchone()
        if row is None:
            return None
        if row["installation_id"] is not None:
            if row["installation_id"] == installation_id and row["device_hash"] == hashed_device:
                return row
            return None
        if not row["unexpired"]:
            return None
        self.execute(
            "UPDATE portal_licenses SET installation_id = %s, device_hash = %s WHERE activation_hash = %s",
            (installation_id, hashed_device, hashed_code),
        )
        return row

    def heartbeat(self, installation_id, credential, username, app_state, applied_version, applied_enabled):
        return self.execute(
            """UPDATE portal_licenses SET
                last_seen = clock_timestamp(),
                username = coalesce(%s, username),
                app_state = %s,
                applied_version = CASE WHEN version = %s AND enabled = %s THEN version ELSE applied_version END,
                applied_enabled = CASE WHEN version = %s AND enabled = %s THEN enabled ELSE applied_enabled END
               WHERE installation_id = %s AND device_hash = %s AND deleted_at IS NULL
               RETURNING version, enabled""",
            (username, app_state, applied_version, applied_enabled, applied_version, applied_enabled,
             installation_id, digest(credential)),
        ).fetchone()

    def license_rows(self):
        return self.execute(
            """SELECT id, label, username, last_seen, app_state, enabled, version, applied_version, applied_enabled,
                      last_seen > clock_timestamp() - interval '90 seconds' AS online,
                      installation_id IS NOT NULL AS has_device
               FROM portal_licenses WHERE deleted_at IS NULL ORDER BY lower(label), id"""
        ).fetchall()

    def developer_hash(self, username):
        row = self.execute(
            "SELECT password_hash FROM portal_developers WHERE username = %s",
            (username,),
        ).fetchone()
        return row["password_hash"] if row else None

    def create_session(self, username, verified_hash):
        # Lock the account row to avoid creating a session with a password replaced mid-request.
        row = self.execute(
            "SELECT password_hash FROM portal_developers WHERE username = %s FOR UPDATE",
            (username,),
        ).fetchone()
        if row is None or row["password_hash"] != verified_hash:
            return None
        token = secrets.token_urlsafe(32)
        self.execute("DELETE FROM portal_sessions WHERE expires_at <= now()")
        self.execute(
            "INSERT INTO portal_sessions VALUES (%s, %s, now() + interval '12 hours')",
            (digest(token), username),
        )
        return token

    def session_developer(self, token):
        row = self.execute(
            "SELECT username FROM portal_sessions WHERE token_hash = %s AND expires_at > now()",
            (digest(token),),
        ).fetchone()
        return row["username"] if row else None

    def save_activation_notice(self, token, code):
        notice_id = secrets.token_urlsafe(16)
        self.execute("DELETE FROM portal_activation_notices WHERE expires_at <= now()")
        self.execute(
            """INSERT INTO portal_activation_notices (id, session_hash, activation_hash, expires_at)
               VALUES (%s, %s, %s, now() + interval '2 minutes')""",
            (notice_id, digest(token), digest(code)),
        )
        return notice_id

    def take_activation_notice(self, token, notice_id, code):
        row = self.execute(
            """DELETE FROM portal_activation_notices n USING portal_licenses l
               WHERE n.id = %s AND n.session_hash = %s AND n.activation_hash = %s
                 AND n.expires_at > now() AND l.activation_hash = n.activation_hash
                 AND l.deleted_at IS NULL RETURNING l.label""",
            (notice_id, digest(token), digest(code)),
        ).fetchone()
        return row["label"] if row else None

    def delete_session(self, token):
        self.execute("DELETE FROM portal_sessions WHERE token_hash = %s", (digest(token),))

    def set_developer(self, username, hashed_password):
        self.execute(
            "INSERT INTO portal_developers VALUES (%s, %s) "
            "ON CONFLICT (username) DO UPDATE SET password_hash = excluded.password_hash",
            (username, hashed_password),
        )
        self.execute("DELETE FROM portal_sessions WHERE username = %s", (username,))

"""PostgreSQL connections and portal state transitions."""

import os
import secrets
import uuid
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .security import digest


def database_url():
    value = os.environ.get("PORTAL_DATABASE_URL")
    if not value:
        raise RuntimeError("Set PORTAL_DATABASE_URL to the developer portal's PostgreSQL DSN.")
    return value


def connect(dsn):
    return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5)


def migrate(dsn):
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(1119341568)")
        conn.execute(schema)


def audit(conn, license_id, developer, action, version):
    conn.execute(
        "INSERT INTO portal_access_audit (license_id, developer_username, action, version) "
        "VALUES (%s, %s, %s, %s)",
        (license_id, developer, action, version),
    )


def create_license(conn, label, developer):
    code = secrets.token_urlsafe(24)
    license_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO portal_licenses (id, label, activation_hash, activation_expires_at) "
        "VALUES (%s, %s, %s, clock_timestamp() + interval '7 days')",
        (license_id, label, digest(code)),
    )
    audit(conn, license_id, developer, "created", 1)
    return code


def delete_license(conn, license_id, developer):
    row = conn.execute(
        """UPDATE portal_licenses
              SET deleted_at = clock_timestamp(), activation_expires_at = clock_timestamp(),
                  enabled = false, installation_id = NULL, device_hash = NULL
            WHERE id = %s AND deleted_at IS NULL
            RETURNING version""", (license_id,),
    ).fetchone()
    if row:
        audit(conn, license_id, developer, "deleted", row["version"])


def replace_device(conn, license_id, developer):
    code = secrets.token_urlsafe(24)
    row = conn.execute(
        """UPDATE portal_licenses SET
            activation_hash = %s,
            activation_expires_at = clock_timestamp() + interval '7 days',
            installation_id = NULL, device_hash = NULL, last_seen = NULL, username = NULL,
            app_state = NULL, applied_version = NULL, applied_enabled = NULL, version = version + 1
           WHERE id = %s AND deleted_at IS NULL RETURNING label, version""",
        (digest(code), license_id),
    ).fetchone()
    if row is None:
        return None
    audit(conn, license_id, developer, "replacement", row["version"])
    return code, row["label"]


def set_access(conn, license_id, enabled, developer):
    row = conn.execute(
        "SELECT enabled, version FROM portal_licenses WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
        (license_id,),
    ).fetchone()
    if row is None:
        return False
    if row["enabled"] != enabled:
        version = row["version"] + 1
        conn.execute(
            "UPDATE portal_licenses SET enabled = %s, version = %s WHERE id = %s",
            (enabled, version, license_id),
        )
        audit(conn, license_id, developer, "enabled" if enabled else "disabled", version)
    return True


def activate(conn, installation_id, code, credential):
    hashed_code = digest(code)
    hashed_device = digest(credential)
    row = conn.execute(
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
    conn.execute(
        "UPDATE portal_licenses SET installation_id = %s, device_hash = %s WHERE activation_hash = %s",
        (installation_id, hashed_device, hashed_code),
    )
    return row


def heartbeat(conn, installation_id, credential, username, app_state, applied_version, applied_enabled):
    return conn.execute(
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


def license_rows(conn):
    return conn.execute(
        """SELECT id, label, username, last_seen, app_state, enabled, version, applied_version, applied_enabled,
                  last_seen > clock_timestamp() - interval '90 seconds' AS online,
                  installation_id IS NOT NULL AS has_device
           FROM portal_licenses WHERE deleted_at IS NULL ORDER BY lower(label), id"""
    ).fetchall()


def developer_hash(conn, username):
    row = conn.execute(
        "SELECT password_hash FROM portal_developers WHERE username = %s",
        (username,),
    ).fetchone()
    return row["password_hash"] if row else None


def create_session(conn, username, verified_hash):
    # Lock the account row to avoid creating a session with a password replaced mid-request.
    row = conn.execute(
        "SELECT password_hash FROM portal_developers WHERE username = %s FOR UPDATE",
        (username,),
    ).fetchone()
    if row is None or row["password_hash"] != verified_hash:
        return None
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM portal_sessions WHERE expires_at <= now()")
    conn.execute(
        "INSERT INTO portal_sessions VALUES (%s, %s, now() + interval '12 hours')",
        (digest(token), username),
    )
    return token


def session_developer(conn, token):
    row = conn.execute(
        "SELECT username FROM portal_sessions WHERE token_hash = %s AND expires_at > now()",
        (digest(token),),
    ).fetchone()
    return row["username"] if row else None


def delete_session(conn, token):
    conn.execute("DELETE FROM portal_sessions WHERE token_hash = %s", (digest(token),))


def set_developer(conn, username, hashed_password):
    conn.execute(
        "INSERT INTO portal_developers VALUES (%s, %s) "
        "ON CONFLICT (username) DO UPDATE SET password_hash = excluded.password_hash",
        (username, hashed_password),
    )
    conn.execute("DELETE FROM portal_sessions WHERE username = %s", (username,))

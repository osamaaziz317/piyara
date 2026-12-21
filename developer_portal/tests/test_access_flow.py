"""Exercise the portal against PostgreSQL using a disposable schema."""

import json
import os
import re
import secrets
import unittest
import uuid
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from portal import database, security
from portal.app import create_app

ORIGIN = "http://127.0.0.1:8000"
TEST_DSN = os.getenv("PORTAL_TEST_DATABASE_URL")


class LoginForm(unittest.TestCase):
    def setUp(self):
        key = Ed25519PrivateKey.generate()
        with patch.dict(os.environ, {
            "PORTAL_DATABASE_URL": "dbname=unused",
            "PORTAL_PUBLIC_ORIGIN": ORIGIN,
            "PORTAL_SIGNING_KEY": security.encode(key.private_bytes_raw()),
        }):
            app = create_app()
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))

    def test_login_form_retains_same_origin_on_submission(self):
        response = self.client.get("/login")
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")

    def test_expired_login_renders_a_fresh_form(self):
        response = self.client.post("/login", data={
            "csrf_token": secrets.token_urlsafe(32), "username": "developer", "password": "unused",
        }, headers={"Origin": ORIGIN})
        self.assertEqual(response.status_code, 403)
        self.assertIn("Your sign-in form expired.", response.text)
        self.assertIn(f'value="{self.client.cookies["fm_portal_csrf"]}"', response.text)

    def test_cross_origin_login_is_rejected_with_matching_token(self):
        self.client.get("/login")
        response = self.client.post("/login", data={
            "csrf_token": self.client.cookies["fm_portal_csrf"], "username": "developer", "password": "unused",
        }, headers={"Origin": "http://localhost:8000"})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("fm_portal_session", self.client.cookies)


@unittest.skipUnless(TEST_DSN, "Set PORTAL_TEST_DATABASE_URL to a test database.")
class AccessFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema_name = "portal_test_" + uuid.uuid4().hex
        cls.schema = sql.Identifier(schema_name)
        with database.connect(TEST_DSN) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(cls.schema))
        cls.addClassCleanup(cls.drop_schema)
        cls.dsn = make_conninfo(TEST_DSN, options="-csearch_path=" + schema_name)
        database.migrate(cls.dsn)
        cls.key = Ed25519PrivateKey.generate()
        cls.password = secrets.token_urlsafe(20)
        with database.connect(cls.dsn) as conn:
            database.set_developer(conn, "developer", security.password_hash(cls.password))

    @classmethod
    def drop_schema(cls):
        with database.connect(TEST_DSN) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(cls.schema))

    def setUp(self):
        with patch.dict(os.environ, {
            "PORTAL_DATABASE_URL": self.dsn,
            "PORTAL_PUBLIC_ORIGIN": ORIGIN,
            "PORTAL_SIGNING_KEY": security.encode(self.key.private_bytes_raw()),
        }):
            app = create_app()
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN, follow_redirects=False))

    def form(self, path, **fields):
        return self.client.post(
            path, data={"csrf_token": self.client.cookies["fm_portal_csrf"], **fields},
            headers={"Origin": ORIGIN},
        )

    def register(self, label):
        response = self.form("/licenses", label=label)
        self.assertEqual(response.status_code, 200)
        code = re.search(r'<code id="activation-code">([A-Za-z0-9_-]+)</code>', response.text).group(1)
        with database.connect(self.dsn) as conn:
            record = conn.execute("SELECT id FROM portal_licenses WHERE label = %s", (label,)).fetchone()
        return record["id"], {
            "code": code, "installation_id": str(uuid.uuid4()), "device_token": secrets.token_urlsafe(32),
        }

    def activate(self, device):
        return self.client.post("/api/v1/activate", json=device)

    def heartbeat(self, device, *, state="signed_in", version=1, enabled=True):
        return self.client.post("/api/v1/heartbeat", json={
            "installation_id": device["installation_id"],
            "username": "same_username",
            "app_state": state,
            "applied_version": version,
            "applied_enabled": enabled,
        }, headers={"Authorization": "Bearer " + device["device_token"]})

    def decision(self, response, device, enabled, version):
        self.assertEqual(response.status_code, 200)
        content, signature = map(security.decode, response.json()["decision"].split(".", 1))
        self.key.public_key().verify(signature, content)
        claims = json.loads(content)
        self.assertEqual(claims["installation_id"], device["installation_id"])
        self.assertIs(claims["enabled"], enabled)
        self.assertEqual(claims["version"], version)
        expiry = claims["issued_at"] + 86_400 if enabled else None
        self.assertEqual(claims["expires_at"], expiry)

    def test_deleting_a_license_revokes_its_code_and_device(self):
        self.client.get("/login")
        self.assertEqual(self.form("/login", username="developer", password=self.password).status_code, 303)
        unused_id, unused = self.register("Accidental shop")
        active_id, active = self.register("Active shop")
        self.decision(self.activate(active), active, True, 1)
        page = self.client.get("/").text
        unused_url = f"/licenses/{unused_id}/delete"
        active_url = f"/licenses/{active_id}/delete"
        self.assertIn(unused_url, page)
        self.assertIn(active_url, page)
        self.assertEqual(self.form(unused_url, csrf_token="wrong").status_code, 403)
        self.assertEqual(self.form(unused_url).status_code, 303)
        self.assertEqual(self.form(unused_url).status_code, 303)
        page = self.client.get("/").text
        self.assertNotIn("Accidental shop", page)
        self.assertIn("Active shop", page)
        self.assertEqual(self.activate(unused).status_code, 403)
        self.assertEqual(self.form(f"/licenses/{unused_id}/replace").status_code, 404)
        self.assertEqual(self.form(f"/licenses/{unused_id}/access", enabled="true").status_code, 404)
        self.decision(self.heartbeat(active), active, True, 1)
        self.assertEqual(self.form(active_url).status_code, 303)
        self.assertNotIn("Active shop", self.client.get("/").text)
        self.assertEqual(self.activate(active).status_code, 403)
        self.assertEqual(self.heartbeat(active).status_code, 401)
        _, replacement = self.register("New license")
        replacement["installation_id"] = active["installation_id"]
        self.decision(self.activate(replacement), replacement, True, 1)
        with database.connect(self.dsn) as conn:
            for license_id in (unused_id, active_id):
                events = conn.execute("SELECT action FROM portal_access_audit WHERE license_id = %s ORDER BY id",
                                      (license_id,)).fetchall()
                self.assertEqual([event["action"] for event in events], ["created", "deleted"])

    def test_toggle_applies_to_only_the_bound_installation(self):
        self.assertEqual(self.client.get("/").status_code, 303)
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.form("/login", username="developer", password=self.password).status_code, 303)
        first_id, first = self.register("First shop")
        _, second = self.register("Second shop")
        self.decision(self.activate(first), first, True, 1)
        self.decision(self.activate(first), first, True, 1)
        thief = {**first, "device_token": secrets.token_urlsafe(32)}
        self.assertEqual(self.activate(thief).status_code, 403)
        self.assertEqual(self.heartbeat(thief).status_code, 401)
        self.decision(self.activate(second), second, True, 1)
        self.decision(self.heartbeat(first), first, True, 1)
        self.decision(self.heartbeat(second), second, True, 1)
        access = f"/licenses/{first_id}/access"
        self.assertEqual(self.form(access, enabled="false", csrf_token="wrong").status_code, 403)
        self.assertEqual(self.form(access, enabled="false").status_code, 303)
        self.assertIn("Lock pending", self.client.get("/").text)
        self.decision(self.heartbeat(first), first, False, 2)
        self.decision(self.heartbeat(second), second, True, 1)
        self.decision(self.heartbeat(first, state="locked", version=2, enabled=False), first, False, 2)
        self.assertNotIn("Lock pending", self.client.get("/").text)
        self.assertEqual(self.form(access, enabled="false").status_code, 303)
        self.assertEqual(self.form(access, enabled="true").status_code, 303)
        self.decision(self.heartbeat(first, state="locked", version=2, enabled=False), first, True, 3)
        self.assertEqual(self.form(f"/licenses/{first_id}/replace").status_code, 200)
        self.assertEqual(self.heartbeat(first).status_code, 401)
        self.assertEqual(self.activate(first).status_code, 403)
        with database.connect(self.dsn) as conn:
            events = conn.execute(
                "SELECT action, version FROM portal_access_audit WHERE license_id = %s ORDER BY id",
                (first_id,),
            ).fetchall()
        self.assertEqual(
            [(event["action"], event["version"]) for event in events],
            [("created", 1), ("disabled", 2), ("enabled", 3), ("replacement", 4)],
        )
        self.assertEqual(self.form("/logout").status_code, 303)
        self.assertEqual(self.client.get("/").status_code, 303)


if __name__ == "__main__":
    unittest.main()

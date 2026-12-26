"""Exercise session and license handoff between hosted workers."""

import json
import os
import re
import secrets
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from portal import config, database, security
from portal.app import create_app

TEST_DSN = os.getenv("PORTAL_TEST_DATABASE_URL")
ORIGIN = "https://portal.example.test"


@unittest.skipUnless(TEST_DSN, "Set PORTAL_TEST_DATABASE_URL to a disposable PostgreSQL database.")
class SharedPortal(unittest.TestCase):
    def setUp(self):
        schema_name = "portal_test_" + uuid.uuid4().hex
        self.schema = sql.Identifier(schema_name)
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.drop_schema)
        self.dsn = make_conninfo(TEST_DSN, options="-csearch_path=" + schema_name)
        self.password = secrets.token_urlsafe(24)
        self.signing_key = Ed25519PrivateKey.generate()
        self.enterContext(patch.multiple(
            config, ADMIN_USERNAME="developer", ADMIN_PASSWORD_HASH=security.password_hash(self.password),
            SIGNING_KEY=security.encode(self.signing_key.private_bytes_raw()),
        ))
        self.first = self.worker()
        self.sign_in(self.first)

    def drop_schema(self):
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))

    def worker(self):
        app = create_app(public_origin=ORIGIN, database_url=self.dsn)
        return self.enterContext(TestClient(app, base_url=ORIGIN, follow_redirects=False))

    def post(self, client, path, **fields):
        return client.post(path, headers={"Origin": ORIGIN}, data={
            "csrf_token": client.cookies["__Host-fm_portal_csrf"], **fields,
        })

    def sign_in(self, client):
        client.get("/login")
        response = self.post(client, "/login", username="developer", password=self.password)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/")

    def assert_enabled(self, response, device):
        self.assertEqual(response.status_code, 200)
        payload, signature = map(security.decode, response.json()["decision"].split("."))
        self.signing_key.public_key().verify(signature, payload)
        claims = json.loads(payload)
        self.assertTrue(claims["enabled"])
        self.assertEqual(claims["installation_id"], device["installation_id"])
        self.assertEqual(claims["expires_at"] - claims["issued_at"], 7 * 24 * 60 * 60)

    def test_create_replace_and_activate_across_cold_starts(self):
        response = self.post(self.first, "/licenses", label="Trial client")
        self.assertEqual(response.status_code, 303)
        location = response.headers["location"]
        other = self.worker()
        self.sign_in(other)
        self.assertNotIn('id="activation-code"', other.get(location).text)
        second = self.worker()
        second.cookies.update(self.first.cookies)
        self.assertNotIn('id="activation-code"', second.get("/").text)
        page = second.get(location)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Activation code for Trial client", page.text)
        code = re.search(r'<code id="activation-code">([^<]+)</code>', page.text)[1]
        self.assertNotIn(code, location)
        refreshed = self.first.get(location)
        self.assertNotIn(code, refreshed.text)
        self.assertIn("The one-time code is no longer visible", refreshed.text)
        self.assertEqual(second.get("/").text.count('class="client-label">Trial client'), 1)
        replace = re.search(r'action="(/licenses/[^/]+/replace)"', page.text)[1]
        replacement = self.post(second, replace)
        self.assertEqual(replacement.status_code, 303)
        self.first.cookies.update(second.cookies)
        page = self.first.get(replacement.headers["location"])
        new_code = re.search(r'<code id="activation-code">([^<]+)</code>', page.text)[1]
        self.assertNotEqual(new_code, code)
        device = {"installation_id": str(uuid.uuid4()), "device_token": secrets.token_urlsafe(32)}
        self.assertEqual(other.post("/api/v1/activate", json={**device, "code": code}).status_code, 403)
        self.assert_enabled(other.post("/api/v1/activate", json={**device, "code": new_code}), device)
        heartbeat = self.worker().post("/api/v1/heartbeat", json={
            "installation_id": device["installation_id"], "app_state": "login",
        }, headers={"Authorization": "Bearer " + device["device_token"]})
        self.assert_enabled(heartbeat, device)
        self.assertEqual(self.post(second, "/logout").status_code, 303)
        self.assertEqual(self.first.get("/").headers["location"], "/login")
        self.assertEqual(other.get("/").status_code, 200)

    def test_notice_is_collected_once_even_with_parallel_requests(self):
        response = self.post(self.first, "/licenses", label="One code")
        browsers = [self.worker(), self.worker()]
        for browser in browsers:
            browser.cookies.update(self.first.cookies)
        with ThreadPoolExecutor(max_workers=2) as pool:
            pages = list(pool.map(lambda client: client.get(response.headers["location"]), browsers))
        self.assertEqual([page.status_code for page in pages], [200, 200])
        self.assertEqual(sum('id="activation-code"' in page.text for page in pages), 1)

    def test_unused_license_and_copied_code_survive_refresh_and_new_login(self):
        created = self.post(self.first, "/licenses", label="Phone trial")
        location = created.headers["location"]
        issued = self.first.get(location)
        code = re.search(r'<code id="activation-code">([^<]+)</code>', issued.text)[1]
        license_id = re.search(r'action="/licenses/([^/]+)/access"', issued.text)[1]

        restarted = self.worker()
        restarted.cookies.update(self.first.cookies)
        for path in ("/", location):
            page = restarted.get(path)
            self.assertEqual(page.status_code, 200)
            self.assertIn(f'action="/licenses/{license_id}/access"', page.text)
            self.assertNotIn(code, page.text)

        self.assertEqual(self.post(restarted, "/logout").status_code, 303)
        fresh = self.worker()
        self.sign_in(fresh)
        dashboard = fresh.get("/")
        self.assertEqual(dashboard.text.count('class="client-label">Phone trial'), 1)
        self.assertIn(f'action="/licenses/{license_id}/access"', dashboard.text)
        self.assertIn("Awaiting activation", dashboard.text)
        device = {"installation_id": str(uuid.uuid4()), "device_token": secrets.token_urlsafe(32)}
        self.assert_enabled(fresh.post("/api/v1/activate", json={**device, "code": code}), device)

    def test_failed_notice_rolls_back_the_new_license(self):
        with patch.object(database.PortalConnection, "save_activation_notice", side_effect=psycopg.OperationalError):
            response = self.post(self.first, "/licenses", label="Interrupted")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("Interrupted", self.first.get("/").text)
        with database.connect(self.dsn) as conn:
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM portal_access_audit").fetchone()["n"], 0)

    def test_shared_notice_expires_and_replacement_is_available(self):
        created = self.post(self.first, "/licenses", label="Expired notice")
        with database.connect(self.dsn) as conn:
            conn.execute("UPDATE portal_activation_notices SET expires_at = now() - interval '1 second'")
        page = self.first.get(created.headers["location"])
        self.assertNotIn('id="activation-code"', page.text)
        self.assertIn("Replace activation code", page.text)
        replace = re.search(r'action="(/licenses/[^/]+/replace)"', page.text)[1]
        replaced = self.post(self.first, replace)
        self.assertIn('id="activation-code"', self.first.get(replaced.headers["location"]).text)

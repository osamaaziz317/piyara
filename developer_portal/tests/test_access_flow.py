"""Exercise dashboard and device access using Python variables."""

import json
import re
import secrets
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from portal import config, store, security
from portal.app import create_app

ORIGIN = "http://127.0.0.1:8000"
ADMIN_HASH = security.password_hash("test-password-123")


class LoginForm(unittest.TestCase):
    def setUp(self):
        key = Ed25519PrivateKey.generate()
        with patch.multiple(config, **{
            "ADMIN_PASSWORD_HASH": ADMIN_HASH,
            "PUBLIC_ORIGIN": ORIGIN,
            "SIGNING_KEY": security.encode(key.private_bytes_raw()),
        }):
            app = create_app()
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))

    def test_login_form_retains_same_origin_on_submission(self):
        response = self.client.get("/login")
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")

    def test_localhost_redirects_before_rendering_the_login_form(self):
        response = self.client.get("http://localhost:8000/login", follow_redirects=False)
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], ORIGIN + "/login")
        self.assertNotIn("set-cookie", response.headers)

    def test_login_works_after_opening_localhost(self):
        response = self.client.get("http://localhost:8000/login")
        self.assertEqual(str(response.url), ORIGIN + "/login")
        response = self.client.post(ORIGIN + "/login", data={
            "csrf_token": self.client.cookies["fm_portal_csrf"],
            "username": "developer", "password": "test-password-123",
        }, headers={"Origin": ORIGIN}, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertIn("fm_portal_session", self.client.cookies)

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


class AccessFlow(unittest.TestCase):
    def setUp(self):
        with store.locked():
            for data in (store.DEVELOPERS, store.SESSIONS, store.LICENSES, store.ACCESS_AUDIT):
                data.clear()
        self.key = Ed25519PrivateKey.generate()
        self.password = "test-password-123"
        with patch.multiple(config, **{
            "ADMIN_USERNAME": "developer",
            "ADMIN_PASSWORD_HASH": ADMIN_HASH,
            "PUBLIC_ORIGIN": ORIGIN,
            "SIGNING_KEY": security.encode(self.key.private_bytes_raw()),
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
        self.assertEqual(response.status_code, 303)
        response = self.client.get(response.headers["location"])
        self.assertEqual(response.status_code, 200)
        code = re.search(r'<code id="activation-code">([A-Za-z0-9_-]+)</code>', response.text).group(1)
        with store.locked():
            record = next(r for r in store.LICENSES.values() if r["label"] == label)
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
        expiry = claims["issued_at"] + 604_800 if enabled else None
        self.assertEqual(claims["expires_at"], expiry)

    def test_concurrent_activation_binds_only_one_device(self):
        with store.locked():
            code = store.create_license("Concurrent shop", "developer")
        def activate(_):
            with store.locked():
                return store.activate(uuid.uuid4(), code, secrets.token_urlsafe(32))
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(activate, range(8)))
        self.assertEqual(sum(result is not None for result in results), 1)

    def test_expired_codes_and_sessions_are_rejected(self):
        with store.locked():
            code = store.create_license("Expired shop", "developer")
            row = next(iter(store.LICENSES.values()))
            row["activation_expires_at"] = store.now() - timedelta(seconds=1)
            self.assertIsNone(store.activate(uuid.uuid4(), code, secrets.token_urlsafe(32)))
            token = store.create_session("developer", ADMIN_HASH)
            store.SESSIONS[security.digest(token)]["expires_at"] = store.now() - timedelta(seconds=1)
            self.assertIsNone(store.session_developer(token))

    def test_refresh_after_create_and_replace_keeps_one_license_and_the_issued_code(self):
        self.client.get("/login")
        self.form("/login", username="developer", password=self.password)
        response = self.form("/licenses", label="New user")
        for action in ("created", "replacement"):
            with self.subTest(action=action):
                self.assertEqual(response.status_code, 303)
                location = response.headers["location"]
                self.assertNotIn('id="activation-code"', self.client.get("/").text)
                page = self.client.get(location)
                code = re.search(r'<code id="activation-code">([^<]+)</code>', page.text).group(1)
                self.assertNotIn(code, location)
                for _ in range(2):
                    refreshed = self.client.get(location)
                    self.assertEqual(refreshed.status_code, 200)
                    self.assertNotIn(code, refreshed.text)
                    self.assertEqual(refreshed.text.count('class="client-label">New user</span>'), 1)
                with store.locked():
                    self.assertEqual(len(store.LICENSES), 1)
                    record = next(iter(store.LICENSES.values()))
                    self.assertEqual(record["activation_hash"], security.digest(code))
                    self.assertEqual(sum(e["action"] == action for e in store.ACCESS_AUDIT), 1)
            if action == "created":
                response = self.form(f"/licenses/{record['id']}/replace")

    def test_duplicate_installation_is_rejected(self):
        self.client.get("/login")
        self.form("/login", username="developer", password=self.password)
        _, first = self.register("First")
        _, second = self.register("Second")
        self.decision(self.activate(first), first, True, 1)
        second["installation_id"] = first["installation_id"]
        self.assertEqual(self.activate(second).status_code, 409)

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
        with store.locked():
            for license_id in (unused_id, active_id):
                events = [e for e in store.ACCESS_AUDIT if e["license_id"] == license_id]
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
        self.assertEqual(self.form(f"/licenses/{first_id}/replace").status_code, 303)
        self.assertEqual(self.heartbeat(first).status_code, 401)
        self.assertEqual(self.activate(first).status_code, 403)
        with store.locked():
            events = [e for e in store.ACCESS_AUDIT if e["license_id"] == first_id]
        self.assertEqual(
            [(event["action"], event["version"]) for event in events],
            [("created", 1), ("disabled", 2), ("enabled", 3), ("replacement", 4)],
        )
        self.assertEqual(self.form("/logout").status_code, 303)
        self.assertEqual(self.client.get("/").status_code, 303)


if __name__ == "__main__":
    unittest.main()

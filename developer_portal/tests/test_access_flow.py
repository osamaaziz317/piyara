"""Exercise dashboard and device access with a fresh portal file per test."""

import json
import re
import secrets
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from portal import config, security, storage
from portal.app import create_app

ORIGIN = "http://127.0.0.1:8000"
ADMIN_HASH = security.password_hash("test-password-123")


class PortalTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "portal_state.py"
        self.key = Ed25519PrivateKey.generate()
        self.password = "test-password-123"
        self.enterContext(patch.multiple(
            config, ADMIN_USERNAME="developer", ADMIN_PASSWORD_HASH=ADMIN_HASH,
            PUBLIC_ORIGIN=ORIGIN, SIGNING_KEY=security.encode(self.key.private_bytes_raw()),
        ))
        self.client = self.worker()

    def worker(self):
        app = create_app(public_origin=ORIGIN, state_path=self.path)
        return self.enterContext(TestClient(app, base_url=ORIGIN, follow_redirects=False))

    def state(self):
        return storage.read_state(self.path.read_bytes()).model_dump(mode="json")


class LoginForm(PortalTest):
    def test_login_form_retains_same_origin_on_submission(self):
        response = self.client.get("/login")
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")

    def test_localhost_redirects_before_rendering_the_login_form(self):
        response = self.client.get("http://localhost:8000/login", follow_redirects=False)
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], ORIGIN + "/login")
        self.assertNotIn("set-cookie", response.headers)

    def test_login_works_after_opening_localhost(self):
        response = self.client.get("http://localhost:8000/login", follow_redirects=True)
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


class AccessFlow(PortalTest):
    def test_monthly_payments_follow_first_activation_in_pakistan_time(self):
        self.client.get("/login")
        self.form("/login", username="developer", password=self.password)
        license_id, device = self.register("Monthly")
        path = f"/licenses/{license_id}/billing"
        self.assertNotIn("billing", self.state()["licenses"][license_id])
        self.form(path, action="start", activated_on="2026-01-31")
        self.assertNotIn("billing", self.state()["licenses"][license_id])
        with patch("portal.store.now", return_value=datetime(2026, 1, 30, 19, tzinfo=UTC)):
            self.assertEqual(self.activate(device).status_code, 200)
        self.assertEqual(self.activate(device).status_code, 200)
        for day, status in [(20, "Upcoming"), (21, "Due soon"), (28, "Due today")]:
            with patch("portal.store.billing_today", return_value=date(2026, 2, day)):
                page = self.client.get("/").text
                self.assertIn(f'data-payment="{status}"', page)
                self.assertIn("31 Jan 2026", page)
                self.assertIn("28 Feb 2026", page)
        with patch("portal.store.billing_today", return_value=date(2026, 3, 4)):
            page = self.client.get("/").text
            self.assertIn('data-payment="Overdue"', page)
            self.assertIn("4 days late", page)
            self.assertTrue(self.state()["licenses"][license_id]["enabled"])
            pay = dict(action="pay", expected_due="2026-02-28")
            self.assertEqual(self.form(path, **pay, csrf_token="wrong").status_code, 403)
            self.assertEqual(self.form(path, **pay).status_code, 303)
            self.assertIn("schedule-changed", self.form(path, **pay).headers["location"])
            page = self.client.get("/").text
            self.assertIn("31 Mar 2026", page)
            self.assertIn("Paid on 04 Mar 2026", page)
        replacement = self.form(f"/licenses/{license_id}/replace")
        device["code"] = re.search(r'<code id="activation-code">([^<]+)', self.client.get(replacement.headers["location"]).text)[1]
        self.assertEqual(self.activate(device).status_code, 200)
        self.assertIn("31 Mar 2026", self.client.get("/").text)
        self.form(path, action="undo", expected_due="2026-03-31")
        self.assertIn("28 Feb 2026", self.client.get("/").text)

    def test_legacy_activation_needs_a_real_start_date(self):
        self.client.get("/login")
        self.form("/login", username="developer", password=self.password)
        license_id, device = self.register("Legacy")
        self.activate(device)
        state = self.state()
        del state["licenses"][license_id]["billing"]
        self.path.write_bytes(storage.encode_state(state))
        self.heartbeat(device)
        self.assertIn("Set activation date", self.client.get("/").text)
        path = f"/licenses/{license_id}/billing"
        self.form(path, action="start", activated_on="2099-01-01")
        self.assertNotIn("billing", self.state()["licenses"][license_id])
        self.form(path, action="start", activated_on="2024-01-31")
        self.form(path, action="start", activated_on="2024-02-01")
        self.assertIn("29 Feb 2024", self.client.get("/").text)

    def test_portal_proof_binds_the_configured_origin_and_challenge(self):
        challenge = secrets.token_urlsafe(32)
        result = self.client.post("/api/v1/identity", json={"challenge": challenge})
        self.assertEqual(result.status_code, 200)
        message = b"FM Solutions portal v1\0" + ORIGIN.encode() + b"\0" + challenge.encode()
        self.key.public_key().verify(security.decode(result.json()["proof"]), message)
        self.assertFalse(self.path.exists())
        bad = self.client.post("/api/v1/identity", json={"challenge": "invalid"})
        self.assertEqual(bad.status_code, 422)

    def test_software_presence_is_independent_from_activation_and_access(self):
        self.client.get("/login")
        self.form("/login", username="developer", password=self.password)
        license_id, device = self.register("Presence check")
        self.assertIn("Awaiting activation", self.client.get("/").text)
        self.assertEqual(self.activate(device).status_code, 200)
        self.assertIn("Waiting for first check", self.client.get("/").text)

        def report(is_open, state="login", token=device["device_token"]):
            return self.client.post("/api/v1/heartbeat", json={
                "installation_id": device["installation_id"], "desktop_open": is_open, "app_state": state,
            }, headers={"Authorization": "Bearer " + token})

        self.assertEqual(report(True).status_code, 200)
        self.assertIn(">At login<", self.client.get("/").text)
        self.assertEqual(report(True, "signed_in").status_code, 200)
        self.assertEqual(report(False, token=secrets.token_urlsafe(32)).status_code, 401)
        self.assertEqual(report("false").status_code, 422)
        page = self.client.get("/").text
        self.assertIn(">Activated<", page)
        self.assertIn(">Running<", page)
        self.assertIn(">Signed in<", page)
        seen = datetime.fromisoformat(self.state()["licenses"][license_id]["last_seen"])
        with patch("portal.store.now", return_value=seen + timedelta(seconds=90)):
            page = self.client.get("/").text
            self.assertIn(">No signal<", page)
            self.assertNotIn(">Signed in<", page)
            self.assertNotIn(">Closed<", page)
        self.assertEqual(report(False).status_code, 200)
        page = self.client.get("/").text
        self.assertIn(">Closed<", page)
        self.assertIn(">Activated<", page)
        self.assertTrue(self.state()["licenses"][license_id]["enabled"])
        self.assertEqual(report(True, "locked").status_code, 200)
        self.assertIn(">Locked<", self.client.get("/").text)
        self.assertEqual(self.heartbeat(device).status_code, 200)
        self.assertIn(">Connected<", self.client.get("/").text)
        self.form(f"/licenses/{license_id}/replace")
        page = self.client.get("/").text
        self.assertIn("Awaiting activation", page)
        self.assertNotIn(">Connected<", page)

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
        license_id = next(key for key, row in self.state()["licenses"].items() if row["label"] == label)
        return license_id, {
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
        self.client.get("/login")
        self.form("/login", username="developer", password=self.password)
        _, device = self.register("Concurrent shop")
        workers = [self.worker() for _ in range(8)]

        def activate(worker):
            return worker.post("/api/v1/activate", json={
                "code": device["code"], "installation_id": str(uuid.uuid4()), "device_token": secrets.token_urlsafe(32),
            }).status_code

        with ThreadPoolExecutor(max_workers=len(workers)) as pool:
            self.assertCountEqual(pool.map(activate, workers), [200] + [403] * 7)

    def test_expired_codes_and_sessions_are_rejected(self):
        self.client.get("/login")
        self.form("/login", username="developer", password=self.password)
        license_id, device = self.register("Expired shop")
        token = self.client.cookies["fm_portal_session"]
        expired = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        state = self.state()
        state["licenses"][license_id]["activation_expires_at"] = expired
        state["sessions"][security.digest(token)]["expires_at"] = expired
        self.path.write_bytes(storage.encode_state(state))
        self.assertEqual(self.activate(device).status_code, 403)
        self.assertEqual(self.client.get("/").headers["location"], "/login")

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
                state = self.state()
                self.assertEqual(len(state["licenses"]), 1)
                license_id, record = next(iter(state["licenses"].items()))
                self.assertEqual(record["activation_hash"], security.digest(code))
                self.assertEqual(sum(e["action"] == action for e in state["access_audit"]), 1)
            if action == "created":
                response = self.form(f"/licenses/{license_id}/replace")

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
        audit = self.state()["access_audit"]
        for license_id in (unused_id, active_id):
            events = [e for e in audit if e["license_id"] == license_id]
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
        events = [e for e in self.state()["access_audit"] if e["license_id"] == first_id]
        self.assertEqual(
            [(event["action"], event["version"]) for event in events],
            [("created", 1), ("disabled", 2), ("enabled", 3), ("replacement", 4)],
        )
        self.assertEqual(self.form("/logout").status_code, 303)
        self.assertEqual(self.client.get("/").status_code, 303)


if __name__ == "__main__":
    unittest.main()

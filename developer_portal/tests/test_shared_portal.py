"""Exercise session and license handoff between workers sharing one Python dictionary."""

import json
import os
import re
import secrets
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from portal import config, security, storage, store
from portal.app import create_app

ORIGIN = "https://portal.example.test"


class SharedPortal(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "portal_state.py"
        self.password = secrets.token_urlsafe(24)
        self.signing_key = Ed25519PrivateKey.generate()
        self.enterContext(patch.multiple(
            config, ADMIN_USERNAME="developer", ADMIN_PASSWORD_HASH=security.password_hash(self.password),
            SIGNING_KEY=security.encode(self.signing_key.private_bytes_raw()),
        ))
        self.first = self.worker()
        self.sign_in(self.first)

    def state(self):
        return storage.read_state(self.path.read_bytes()).model_dump(mode="json")

    def worker(self):
        app = create_app(public_origin=ORIGIN, state_path=self.path)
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
        before = self.path.read_bytes()
        with patch.object(store.PortalState, "save_activation_notice", side_effect=storage.StorageError()):
            response = self.post(self.first, "/licenses", label="Interrupted")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("Interrupted", self.first.get("/").text)

    def test_failed_file_replacement_preserves_the_last_good_save(self):
        self.assertEqual(self.post(self.first, "/licenses", label="Saved client").status_code, 303)
        before = self.path.read_bytes()
        with patch("portal.storage.os.replace", side_effect=PermissionError("Write denied")):
            response = self.post(self.first, "/licenses", label="Unsaved client")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.path.read_bytes(), before)
        restarted = self.worker()
        restarted.cookies.update(self.first.cookies)
        dashboard = restarted.get("/")
        self.assertIn("Saved client", dashboard.text)
        self.assertNotIn("Unsaved client", dashboard.text)
        self.assertEqual(self.post(restarted, "/licenses", label="Retry").status_code, 303)

    def test_password_change_revokes_existing_sessions_but_preserves_licenses(self):
        self.assertEqual(self.post(self.first, "/licenses", label="Existing client").status_code, 303)
        new_password = secrets.token_urlsafe(24)
        with patch.object(config, "ADMIN_PASSWORD_HASH", security.password_hash(new_password)):
            restarted = self.worker()
            restarted.cookies.update(self.first.cookies)
            self.assertEqual(restarted.get("/").headers["location"], "/login")
            restarted.get("/login")
            old = self.post(restarted, "/login", username="developer", password=self.password)
            self.assertEqual(old.status_code, 401)
            new = self.post(restarted, "/login", username="developer", password=new_password)
            self.assertEqual(new.status_code, 303)
            self.assertIn("Existing client", restarted.get("/").text)

    def test_corruption_is_reported_without_overwriting_the_file(self):
        self.post(self.first, "/licenses", label="Original")
        mismatched = self.state()
        next(iter(mismatched["licenses"].values()))["id"] = str(uuid.uuid4())
        for damaged in (b"", b'{"licenses":', b'{}', b"not UTF-8: \xff", storage.encode_state(mismatched)):
            with self.subTest(damaged=damaged):
                self.path.write_bytes(damaged)
                response = self.post(self.first, "/licenses", label="Must not be saved")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(self.path.read_bytes(), damaged)

    def test_only_hashes_of_credentials_are_saved(self):
        created = self.post(self.first, "/licenses", label="Trial")
        pending = self.path.read_text(encoding="utf-8")
        page = self.first.get(created.headers["location"])
        code = re.search(r'<code id="activation-code">([^<]+)</code>', page.text)[1]
        device = {"code": code, "installation_id": str(uuid.uuid4()), "device_token": secrets.token_urlsafe(32)}
        self.assert_enabled(self.first.post("/api/v1/activate", json=device), device)
        saved = self.path.read_text(encoding="utf-8")
        session = self.first.cookies["__Host-fm_portal_session"]
        for credential in (self.password, session, code, device["device_token"]):
            self.assertNotIn(credential, pending)
            self.assertNotIn(credential, saved)
        state = self.state()
        self.assertIn(security.digest(session), state["sessions"])
        license_row = next(iter(state["licenses"].values()))
        self.assertEqual(license_row["activation_hash"], security.digest(code))
        self.assertEqual(license_row["device_hash"], security.digest(device["device_token"]))

    def test_read_only_dashboard_refresh_does_not_rewrite_the_file(self):
        os.utime(self.path, (1_600_000_000, 1_600_000_000))
        before = self.path.stat().st_mtime_ns
        self.assertEqual(self.first.get("/").status_code, 200)
        self.assertEqual(self.path.stat().st_mtime_ns, before)

    def test_parallel_creates_preserve_each_license_and_its_notice(self):
        labels = [f"دکان {index}" for index in range(6)]
        workers = [self.worker() for _ in labels]
        for worker in workers:
            worker.cookies.update(self.first.cookies)

        def create(worker, label):
            return self.post(worker, "/licenses", label=label)

        with ThreadPoolExecutor(max_workers=len(labels)) as pool:
            responses = list(pool.map(create, workers, labels))
        for worker, label, response in zip(workers, labels, responses):
            self.assertEqual(response.status_code, 303)
            page = worker.get(response.headers["location"])
            self.assertIn(f"Activation code for {label}", page.text)
            self.assertIn('id="activation-code"', page.text)
        state = self.state()
        self.assertCountEqual([row["label"] for row in state["licenses"].values()], labels)
        self.assertCountEqual([event["license_id"] for event in state["access_audit"]], state["licenses"].keys())

    def test_shared_notice_expires_and_replacement_is_available(self):
        created = self.post(self.first, "/licenses", label="Expired notice")
        state = self.state()
        session = state["sessions"][security.digest(self.first.cookies["__Host-fm_portal_session"])]
        notice = next(iter(session["notices"].values()))
        notice["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        self.path.write_bytes(storage.encode_state(state))
        page = self.first.get(created.headers["location"])
        self.assertNotIn('id="activation-code"', page.text)
        self.assertIn("Replace activation code", page.text)
        replace = re.search(r'action="(/licenses/[^/]+/replace)"', page.text)[1]
        replaced = self.post(self.first, replace)
        self.assertIn('id="activation-code"', self.first.get(replaced.headers["location"]).text)

"""Exercise dashboard backup transfers with separate files, keys and developer accounts."""

import json
import re
import secrets
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from portal import backup, config, security, storage
from portal.app import create_app


class ClientBackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.source_key = Ed25519PrivateKey.generate()
        self.dest_key = Ed25519PrivateKey.generate()
        self.password = secrets.token_urlsafe(24)
        self.hash = security.password_hash(self.password)
        self.source = self.portal("source", self.source_key, self.password, self.hash)
        other = secrets.token_urlsafe(24)
        self.dest = self.portal("dest", self.dest_key, other, security.password_hash(other))

    def portal(self, name, key, password, password_hash):
        origin = f"https://{name}.example.test"
        with patch.multiple(config, ADMIN_USERNAME="developer", ADMIN_PASSWORD_HASH=password_hash,
                            SIGNING_KEY=security.encode(key.private_bytes_raw())):
            app = create_app(public_origin=origin, state_path=self.directory / (name + ".py"))
        client = self.enterContext(TestClient(app, base_url=origin, follow_redirects=False))
        client.headers["Origin"] = origin
        client.get("/login")
        self.assertEqual(self.post(client, "/login", username="developer", password=password).status_code, 303)
        return client

    def post(self, client, path, **fields):
        return client.post(path, data={"csrf_token": client.cookies["__Host-fm_portal_csrf"], **fields})

    def create(self, client, label):
        redirect = self.post(client, "/licenses", label=label)
        page = client.get(redirect.headers["location"])
        code = re.search(r'<code id="activation-code">([^<]+)</code>', page.text)[1]
        row = re.search(r'id="license-client-([a-f0-9-]+)" class="client-label">' + re.escape(label), page.text)
        return row[1], code

    def download(self):
        result = self.post(self.source, "/backups/download")
        self.assertEqual(result.status_code, 200)
        self.assertRegex(result.headers["content-disposition"], r'^attachment; filename="FM-clients-.*\.json"$')
        self.assertEqual(result.headers["cache-control"], "no-store")
        return result.content

    def upload(self, content, csrf=None):
        return self.dest.post("/backups/restore", files={"file": ("backup.json", content, "application/json")},
                              data={"csrf_token": csrf or self.dest.cookies["__Host-fm_portal_csrf"]})

    def test_full_round_trip_new_origin_and_signing_key(self):
        active, code = self.create(self.source, "Alif دکان")
        linked = dict(installation_id=str(uuid.uuid4()), device_token=secrets.token_urlsafe(32))
        self.assertEqual(self.source.post("/api/v1/activate", json={**linked, "code": code}).status_code, 200)
        source_page = self.source.get("/").text
        due = re.search(r'name="expected_due" value="([0-9-]+)"', source_page)[1]
        self.post(self.source, f"/licenses/{active}/billing", action="pay", expected_due=due)
        self.post(self.source, f"/licenses/{active}/access", enabled="false")
        _, pending = self.create(self.source, "Pending")
        removed, _ = self.create(self.source, "Deleted")
        self.post(self.source, f"/licenses/{removed}/delete")
        self.create(self.dest, "Existing")
        source_before = (self.directory / "source.py").read_bytes()
        content = self.download()
        self.assertEqual((self.directory / "source.py").read_bytes(), source_before)
        session = self.source.cookies["__Host-fm_portal_session"]
        for value in (self.password, self.hash, code, pending, session, security.digest(session), linked["device_token"],
                      security.encode(self.source_key.private_bytes_raw()), "Deleted", removed, '"sessions"', '"notices"'):
            self.assertNotIn(value.encode(), content)
        data = json.loads(content)["backup"]
        self.assertEqual(len(data["licenses"]), 2)
        self.assertEqual(len(data["access_audit"]), 3)
        result = self.upload(content)
        self.assertEqual(result.json(), {"added": 2, "skipped": 0, "different_portal": True})
        before = (self.directory / "dest.py").read_bytes()
        self.assertEqual(self.upload(content).json()["skipped"], 2)
        self.assertEqual(before, (self.directory / "dest.py").read_bytes())
        dest = storage.read_state(before)
        self.assertEqual(len(dest.sessions), 1)
        self.assertEqual(len(dest.access_audit), 4)
        self.assertFalse(dest.licenses[uuid.UUID(active)]["enabled"])
        billing = dest.licenses[uuid.UUID(active)]["billing"]
        self.assertEqual(len(billing["payments"]), 1)
        self.assertEqual(billing["activated_on"], billing["payments"][0])
        page = self.dest.get("/")
        self.assertIn("Alif دکان", page.text)
        self.assertIn("Existing", page.text)
        self.assertIn("Pending", page.text)
        heartbeat = self.dest.post("/api/v1/heartbeat", json={
            "installation_id": linked["installation_id"], "app_state": "login",
        }, headers={"Authorization": "Bearer " + linked["device_token"]})
        body, sig = map(security.decode, heartbeat.json()["decision"].split("."))
        self.dest_key.public_key().verify(sig, body)
        self.assertFalse(json.loads(body)["enabled"])
        desktop = self.dest.get("/backups/desktop-config")
        self.assertEqual(desktop.json(), {"portal_url": "https://dest.example.test",
                                         "public_key": security.encode(self.dest_key.public_key().public_bytes_raw())})
        self.assertEqual(self.dest.post("/api/v1/activate", json={
            "installation_id": str(uuid.uuid4()), "device_token": secrets.token_urlsafe(32), "code": pending,
        }).status_code, 200)

    def test_restore_skips_modified_and_deleted_ids_but_adds_new_ones(self):
        first, _ = self.create(self.source, "One")
        second, _ = self.create(self.source, "Two")
        self.upload(self.download())
        self.post(self.dest, f"/licenses/{first}/access", enabled="false")
        self.post(self.dest, f"/licenses/{second}/delete")
        self.create(self.source, "Three")
        result = self.upload(self.download())
        self.assertEqual(result.json(), {"added": 1, "skipped": 2, "different_portal": True})
        state = storage.read_state((self.directory / "dest.py").read_bytes())
        self.assertFalse(state.active(uuid.UUID(first))["enabled"])
        self.assertIsNone(state.active(uuid.UUID(second)))
        self.assertEqual(len(state.license_rows()), 2)

    def test_signed_in_session_and_csrf_required(self):
        content = self.download()
        self.assertEqual(self.upload(content, "x" * 43).status_code, 403)
        self.assertEqual(self.post(self.source, "/backups/download", csrf_token="x" * 43).status_code, 403)
        self.dest.headers["Origin"] = "https://wrong.example.test"
        self.assertEqual(self.upload(content).status_code, 403)
        self.dest.headers["Origin"] = "https://dest.example.test"
        self.post(self.dest, "/logout")
        for result in (self.upload(content), self.post(self.dest, "/backups/download"),
                       self.dest.get("/backups/desktop-config")):
            self.assertEqual(result.status_code, 303)
            self.assertEqual(result.headers["location"], "/login")

    def test_malformed_tampered_or_oversized_upload_does_not_touch_state(self):
        self.create(self.source, "Original")
        content = self.download()
        before = (self.directory / "dest.py").read_bytes()
        for invalid in (b"", b"not JSON", b"{}", content[:-4], content.replace(b"Original", b"Changed"),
                        b'{"backup":{},' + content[1:], b'{"backup":null,"signature":12}'):
            self.assertEqual(self.upload(invalid).status_code, 400)
        with patch.object(backup, "MAX_BYTES", 64):
            self.assertEqual(self.upload(content).status_code, 400)
            self.assertEqual(self.upload(b"x" * 18000).status_code, 413)
            self.assertEqual(self.post(self.source, "/backups/download").status_code, 400)
        self.assertEqual((self.directory / "dest.py").read_bytes(), before)

    def test_device_conflict_and_failed_save_are_atomic(self):
        self.create(self.source, "Should not partially import")
        identity = str(uuid.uuid4())
        for client in [self.source, self.dest]:
            license_id, code = self.create(client, "Shared device")
            if client is self.source:
                source_id = license_id
            self.assertEqual(client.post("/api/v1/activate", json={
                "installation_id": identity, "device_token": secrets.token_urlsafe(32), "code": code,
            }).status_code, 200)
        content = self.download()
        before = (self.directory / "dest.py").read_bytes()
        self.assertEqual(self.upload(content).status_code, 400)
        self.assertEqual((self.directory / "dest.py").read_bytes(), before)
        self.post(self.source, f"/licenses/{source_id}/delete")
        content = self.download()
        with patch("portal.storage.os.replace", side_effect=PermissionError()):
            self.assertEqual(self.upload(content).status_code, 503)
        self.assertEqual((self.directory / "dest.py").read_bytes(), before)

    def test_signed_invalid_schema_is_rejected_before_merge(self):
        self.create(self.source, "One")
        content = self.download()
        before = (self.directory / "dest.py").read_bytes()
        for change in ("sessions", "duplicate", "unbound", "unknown", "history"):
            with self.subTest(change=change):
                data = json.loads(content)["backup"]
                if change == "sessions":
                    data["sessions"] = {}
                elif change == "duplicate":
                    data["licenses"].append(data["licenses"][0])
                elif change == "unbound":
                    data["licenses"][0]["device_hash"] = "a" * 64
                elif change == "unknown":
                    data["format"] = "unknown"
                else:
                    data["access_audit"][0]["license_id"] = str(uuid.uuid4())
                signature = security.encode(self.source_key.sign(backup.HEADER + backup.canonical(data)))
                modified = backup.canonical({"backup": data, "signature": signature})
                self.assertEqual(self.upload(modified).status_code, 400)
                self.assertEqual((self.directory / "dest.py").read_bytes(), before)

    def test_empty_backup_and_same_portal(self):
        self.assertEqual(self.upload(self.download()).json()["added"], 0)
        self.create(self.source, "Test")
        result = self.source.post("/backups/restore", files={"file": ("backup.json", self.download())},
                                  data={"csrf_token": self.source.cookies["__Host-fm_portal_csrf"]})
        self.assertEqual(result.json(), {"added": 0, "skipped": 1, "different_portal": False})

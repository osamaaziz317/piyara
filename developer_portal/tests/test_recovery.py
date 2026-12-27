"""Check owner recovery against new volumes and the signed-in dashboard."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from portal import backup, recovery, security
from portal.app import create_app
from portal.server import provision


class SigningKeyRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.volume = self.root / "original"
        self.volume.mkdir()
        self.origin = "https://original.example.test"
        self.creds = provision(self.volume, self.origin)
        self.private = self.volume / "private"
        self.public = json.loads((self.private / "fm-license.json").read_bytes())["public_key"]
        self.password_file = self.root / "recovery-password.txt"
        self.archive = self.private / recovery.FILENAME
        self.target = self.root / "destination"
        self.target_url = "https://new.example.test"

    def prepare(self):
        recovery.prepare(self.private, self.password_file)
        return self.archive.read_bytes(), self.password_file.read_text().strip()

    def test_restores_same_identity_at_new_address_with_separate_login(self):
        data, password = self.prepare()
        for value in (password, *self.creds.values(), "developer-login", "password_hash", "licenses"):
            self.assertNotIn(value.encode(), data)
        self.assertIn(b"BEGIN ENCRYPTED PRIVATE KEY", data)
        recovery.restore(self.target, self.target_url, data, password, self.public)
        creds = provision(self.target, self.target_url)
        self.assertEqual(creds["signing_key"], self.creds["signing_key"])
        self.assertNotEqual(creds["password_hash"], self.creds["password_hash"])
        self.assertEqual(recovery.published_backup(self.target / "private", self.public), data)
        settings = json.loads((self.target / "private/fm-license.json").read_bytes())
        self.assertEqual(settings, {"portal_url": self.target_url, "public_key": self.public})
        self.assertTrue((self.target / "private/developer-login.txt").is_file())
        self.assertFalse((self.target / "portal_state.py").exists())
        with self.assertRaises(backup.BackupError):
            backup.ClientBackup.load(data)

    def test_delivery_to_owner_uses_only_recipient_public_key_on_server(self):
        owner = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        recipient = owner.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")
        settings = self.root / "recovery-recipient.json"
        key = security.signing_key(self.creds["signing_key"])
        recovery.prepare_for_recipient(self.private, key, settings)
        self.assertFalse(self.archive.exists())
        settings.write_text(json.dumps({"public_key": "other", "recipient": recipient}))
        with self.assertRaises(recovery.RecoveryError):
            recovery.prepare_for_recipient(self.private, key, settings)
        settings.write_text(json.dumps({"public_key": self.public, "recipient": recipient}))
        recovery.prepare_for_recipient(self.private, key, settings)
        data = recovery.published_backup(self.private, self.public)
        password = recovery.receive_password(data, self.public, owner)
        self.assertNotIn(password.encode(), data)
        self.assertNotIn(self.creds["signing_key"].encode(), data)
        with self.assertRaises(recovery.RecoveryError):
            recovery.receive_password(data, self.public, rsa.generate_private_key(public_exponent=65537, key_size=3072))
        self.assertEqual(recovery.public_id(recovery.unlock(data, password, self.public)), self.public)
        recovery.prepare_for_recipient(self.private, key, settings)
        self.assertEqual(data, self.archive.read_bytes())
        recovery.restore(self.target, self.target_url, data, password, self.public)
        self.assertEqual(data, recovery.published_backup(self.target / "private", self.public))

    def test_no_overwrites_or_partial_recovery(self):
        data, password = self.prepare()
        with self.assertRaises(recovery.RecoveryError):
            recovery.prepare(self.private, self.root / "other.txt")
        self.assertFalse((self.root / "other.txt").exists())
        for secret, pub in (("incorrect", self.public), (password, "a" * 43)):
            with self.assertRaises(recovery.RecoveryError):
                recovery.restore(self.target, self.target_url, data, secret, pub)
            self.assertFalse(self.target.exists())
        self.target.mkdir()
        state = self.target / "portal_state.py"
        state.write_bytes(b"existing")
        with self.assertRaises(recovery.RecoveryError):
            recovery.restore(self.target, self.target_url, data, password, self.public)
        self.assertEqual(state.read_bytes(), b"existing")
        self.assertFalse((self.target / "private").exists())
        self.assertEqual(self.archive.read_bytes(), data)

    def test_bad_downloads_are_never_served(self):
        data, _ = self.prepare()
        extra = recovery.encode_backup(dict(json.loads(data), password="secret"))
        for invalid in (b"x" * 4097, b"[", b"{}", self.creds["signing_key"].encode(),
                        data.replace(b"BEGIN ENCRYPTED", b"BEGIN INVALID"), extra,
                        recovery.encode_backup(dict(json.loads(data), signature="z" * 86))):
            self.archive.write_bytes(invalid)
            self.assertIsNone(recovery.published_backup(self.private, self.public))
        self.archive.write_bytes(data)
        self.assertIsNone(recovery.published_backup(self.private, "a" * 43))

    def test_dashboard_download_is_read_only_and_requires_login_and_csrf(self):
        with patch.dict(os.environ, PORTAL_SIGNING_KEY=self.creds["signing_key"],
                        PORTAL_ADMIN_PASSWORD_HASH=self.creds["password_hash"]):
            app = create_app(public_origin=self.origin, state_path=self.volume / "portal_state.py",
                             recovery_directory=self.private)
        web = self.enterContext(TestClient(app, base_url=self.origin, follow_redirects=False))
        web.headers["Origin"] = self.origin
        url = "/backups/signing-key"
        web.get("/login")

        def post(path, **fields):
            return web.post(path, data={"csrf_token": web.cookies["__Host-fm_portal_csrf"], **fields})

        self.assertEqual(post(url).status_code, 303)
        password = (self.private / "developer-login.txt").read_text().split()[-1]
        self.assertEqual(post("/login", username="developer", password=password).status_code, 303)
        self.assertNotIn(url, web.get("/").text)
        self.assertEqual(post(url).status_code, 404)
        data, secret = self.prepare()
        self.assertIn(url, web.get("/").text)
        self.assertEqual(web.get(url).status_code, 405)
        self.assertEqual(web.post(url, data={"csrf_token": "invalid"}).status_code, 403)
        web.headers["Origin"] = "https://other.example.test"
        self.assertEqual(post(url).status_code, 403)
        web.headers["Origin"] = self.origin
        for _ in range(2):
            result = post(url, password="cannot-change-this")
            self.assertEqual(result.content, data)
            self.assertIn("no-store", result.headers["cache-control"])
            self.assertIn("attachment", result.headers["content-disposition"])
            self.assertIn(recovery.FILENAME, result.headers["content-disposition"])
        clients = post("/backups/download")
        self.assertEqual(clients.status_code, 200)
        for response in (clients, web.get("/")):
            for value in (secret, self.creds["signing_key"], "BEGIN ENCRYPTED PRIVATE KEY"):
                self.assertNotIn(value, response.text)
        post("/logout")
        self.assertEqual(post(url).status_code, 303)

    def test_password_file_is_created_once_and_separate(self):
        self.password_file.write_text("preserve")
        with self.assertRaises(FileExistsError):
            recovery.prepare(self.private, self.password_file)
        with self.assertRaises(recovery.RecoveryError):
            recovery.prepare(self.private, self.private / "password.txt")
        self.assertEqual(self.password_file.read_text(), "preserve")
        self.assertFalse(self.archive.exists())

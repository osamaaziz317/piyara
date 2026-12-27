"""Data compatibility and safe loading of the generated Python module."""

import ast
import os
import runpy
import secrets
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from portal import config, security
from portal.__main__ import local_app
from portal.storage import LEGACY_FILENAME, STATE_FILENAME, LocalFile, StorageError, read_state
from portal.store import PortalState


class StateFileTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = directory / STATE_FILENAME
        self.previous = directory / LEGACY_FILENAME
        self.file = LocalFile(self.path)

    def test_asgi_on_a_regular_host_writes_the_private_dictionary(self):
        origin = "https://portal.example.test"
        password = secrets.token_urlsafe(18)
        settings = {
            "PORTAL_STATE_FILE": str(self.path),
            "PORTAL_PUBLIC_ORIGIN": origin, "PORTAL_ADMIN_PASSWORD_HASH": security.password_hash(password),
            "PORTAL_SIGNING_KEY": security.encode(Ed25519PrivateKey.generate().private_bytes_raw()),
        }
        with patch.dict(os.environ, settings), patch.object(config, "ADMIN_USERNAME", "developer"):
            app = runpy.run_module("asgi")["app"]
            with TestClient(app, base_url=origin) as client:
                client.get("/login")
                response = client.post("/login", headers={"Origin": origin}, data={
                    "username": "developer", "password": password,
                    "csrf_token": client.cookies["__Host-fm_portal_csrf"],
                })
                self.assertEqual(response.url.path, "/")
                self.assertEqual(client.get("/data/portal_state.py").status_code, 404)
        self.assertEqual(len(read_state(self.path.read_bytes()).sessions), 1)

    def test_unconfigured_asgi_cannot_use_shared_credentials(self):
        with patch.dict(os.environ, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PORTAL_SIGNING_KEY"):
                runpy.run_module("asgi")

    def test_local_launcher_keeps_its_own_login_and_key_across_restarts(self):
        root = self.path.parent
        login = root / "data" / "private" / "developer-login.txt"
        desktop = login.with_name("fm-license.json")
        for boot in range(2):
            with patch.dict(os.environ, clear=True):
                with patch("builtins.print"):
                    worker = local_app(root / "data")
                if boot == 0:
                    password = login.read_text(encoding="utf-8").splitlines()[-1].split()[-1]
                    original = desktop.read_bytes()
                else:
                    self.assertFalse(login.exists())
                    self.assertEqual(desktop.read_bytes(), original)
                with TestClient(worker, base_url=config.PUBLIC_ORIGIN) as client:
                    client.get("/login")
                    response = client.post("/login", headers={"Origin": config.PUBLIC_ORIGIN}, data={
                        "username": "developer", "password": password,
                        "csrf_token": client.cookies["fm_portal_csrf"],
                    })
                    self.assertEqual(response.url.path, "/")
                self.assertFalse(login.exists())

    def test_records_are_literal_values_and_each_worker_reads_the_latest_file(self):
        second = LocalFile(self.path)
        label = "دکان 'A' \\ test\nPORTAL_STATE = {}"
        self.file.run(lambda data: data.create_license(label, "developer"))
        second.run(lambda data: data.create_license("Second", "developer"))
        assignment, = ast.parse(self.path.read_text(encoding="utf-8")).body
        self.assertEqual(assignment.targets[0].id, "PORTAL_STATE")
        values = ast.literal_eval(assignment.value)
        self.assertEqual([row["label"] for row in values["licenses"].values()], [label, "Second"])
        self.assertEqual(len(values["access_audit"]), 2)
        self.assertEqual(len(self.file.run(lambda data: data.license_rows())), 2)

    def test_old_file_is_migrated_once_including_live_sessions_and_devices(self):
        old = PortalState.empty()
        session = old.create_session("developer", "account")
        device_id, token = uuid.uuid4(), secrets.token_urlsafe(32)
        code = old.create_license("Original", "developer")
        old.activate(device_id, code, token)
        original = old.model_dump_json().encode()
        self.previous.write_bytes(original)
        self.assertEqual(self.file.run(lambda data: data.session_developer(session, "account")), "developer")
        self.assertEqual(read_state(self.path.read_bytes()), old)
        self.assertEqual(self.previous.read_bytes(), original)
        self.file.run(lambda data: data.create_license("Next", "developer"))
        restarted = LocalFile(self.previous)
        self.assertEqual(restarted.path, self.path)
        self.assertEqual(len(restarted.run(lambda data: data.license_rows())), 2)
        heartbeat = restarted.run(lambda data: data.heartbeat(device_id, token, None, "login", 1, True))
        self.assertTrue(heartbeat["enabled"])
        self.assertEqual(self.previous.read_bytes(), original)

    def test_first_save_failure_leaves_legacy_source_available_for_retry(self):
        self.previous.write_text(PortalState.empty().model_dump_json(), encoding="utf-8")
        with patch("portal.storage.os.replace", side_effect=PermissionError()):
            with self.assertRaises(StorageError):
                self.file.run(lambda data: data.create_license("Interrupted", "developer"))
        self.assertFalse(self.path.exists())
        self.assertEqual(self.file.run(lambda data: data.license_rows()), [])
        self.assertTrue(self.path.exists())

    def test_extra_code_or_duplicate_keys_are_rejected_without_falling_back(self):
        self.previous.write_text(PortalState.empty().model_dump_json(), encoding="utf-8")
        fields = repr(PortalState.empty().model_dump(mode="json"))
        invalid = [
            "PORTAL_STATE = " + fields + "\nraise AssertionError()",
            "PORTAL_STATE = dict()",
            "PORTAL_STATE = {'licenses': {}, " + fields[1:],
            "OTHER = " + fields,
        ]
        for source in invalid:
            with self.subTest(source=source):
                self.path.write_text(source, encoding="utf-8")
                with self.assertRaises(StorageError):
                    self.file.run(lambda data: data.create_license("Rejected", "developer"))
                self.assertEqual(self.path.read_text(encoding="utf-8"), source)

"""Check that container restarts keep the same disk, account and key."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pyotp

from portal import config, security
from portal.app import create_app
from portal.server import data_directory, provision

ORIGIN = "https://portal.example.test"


class ContainerTests(unittest.TestCase):
    def test_volume_and_origin_required_on_railway(self):
        with patch.dict(os.environ, RAILWAY_PROJECT_ID="test", PORTAL_PUBLIC_ORIGIN=ORIGIN,
                        RAILWAY_VOLUME_MOUNT_PATH="", PORTAL_STATE_FILE="/app/data/portal_state.py"):
            with self.assertRaises(RuntimeError):
                data_directory()
            os.environ["RAILWAY_VOLUME_MOUNT_PATH"] = "/app/data"
            self.assertEqual(data_directory(), Path("/app/data"))
            os.environ["PORTAL_PUBLIC_ORIGIN"] = "http://portal.example.test"
            with self.assertRaises(RuntimeError):
                data_directory()

    def test_existing_records_without_keys_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "portal_state.py").touch()
            with self.assertRaises(RuntimeError):
                provision(root, ORIGIN)
            self.assertFalse((root / "private").exists())

    def test_key_and_password_persist_and_bootstrap_file_is_consumed_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            initial = root / "private" / "developer-login.txt"
            credentials = provision(root, ORIGIN)
            password = initial.read_text(encoding="utf-8").splitlines()[-1].split()[-1]
            self.assertTrue(security.check_password(password, credentials["password_hash"]))
            key = security.signing_key(credentials["signing_key"])
            desktop = json.loads((root / "private" / "fm-license.json").read_text(encoding="utf-8"))
            self.assertEqual(desktop, {
                "public_key": security.encode(key.public_key().public_bytes_raw()),
                "portal_url": ORIGIN,
            })
            self.assertEqual(provision(root, ORIGIN), credentials)

            def worker():
                with patch.object(config, "ADMIN_USERNAME", "developer"), patch.dict(os.environ,
                        PORTAL_ADMIN_PASSWORD_HASH=credentials["password_hash"],
                        PORTAL_SIGNING_KEY=credentials["signing_key"]):
                    return create_app(public_origin=ORIGIN, state_path=root / "portal_state.py",
                                      initial_login=initial)

            with TestClient(worker(), base_url=ORIGIN) as web:
                web.get("/login")
                def login(value):
                    return web.post("/login", headers={"Origin": ORIGIN}, data={
                        "csrf_token": web.cookies["__Host-fm_portal_csrf"], "username": "developer", "password": value,
                    })
                self.assertEqual(login("incorrect").status_code, 401)
                self.assertTrue(initial.exists())
                self.assertEqual(login(password).url.path, "/")
                self.assertFalse(initial.exists())
                self.assertEqual(login(password).url.path, "/")
                self.assertEqual(web.get("/data/private/server.json").status_code, 404)
                cookie = web.cookies["__Host-fm_portal_session"]
            self.assertEqual(provision(root, ORIGIN), credentials)
            self.assertFalse(initial.exists())
            with TestClient(worker(), base_url=ORIGIN) as restarted:
                restarted.cookies.set("__Host-fm_portal_session", cookie)
                self.assertEqual(restarted.get("/").url.path, "/")
                new_password = "a temporary test password"
                response = restarted.post("/account/password", headers={"Origin": ORIGIN}, data={
                    "csrf_token": restarted.cookies["__Host-fm_portal_csrf"], "current_password": password,
                    "new_password": new_password, "confirm_password": new_password,
                })
                self.assertTrue(response.json()["changed"])
            updated = provision(root, ORIGIN)
            self.assertEqual(updated["signing_key"], credentials["signing_key"])
            self.assertTrue(security.check_password(new_password, updated["password_hash"]))
            self.assertFalse(security.check_password(password, updated["password_hash"]))
            self.assertFalse(initial.exists())
            with TestClient(worker(), base_url=ORIGIN) as web:
                web.get("/login")
                self.assertEqual(login(new_password).url.path, "/")
                def setup(**fields):
                    return web.post("/account/two-step", headers={"Origin": ORIGIN}, data={
                        "csrf_token": web.cookies["__Host-fm_portal_csrf"], **fields,
                    }).json()
                challenge = setup(action="begin", current_password=new_password)
                self.assertTrue(setup(action="enable", code=pyotp.TOTP(challenge["key"]).now())["changed"])
            persisted = provision(root, ORIGIN)
            self.assertEqual(persisted["signing_key"], credentials["signing_key"])
            self.assertNotIn(challenge["codes"][0], json.dumps(persisted))
            with TestClient(worker(), base_url=ORIGIN) as web:
                web.get("/login")
                self.assertEqual(login(new_password).status_code, 401)
                self.assertFalse(initial.exists())

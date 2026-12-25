"""Desktop role separation and private service operations without installed books."""

import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import app
from shop.network import DesktopLink, SharedBooks, installed_role


class NetworkDesktopTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_frozen_client_skips_all_local_database_and_owner_work(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys, "frozen", True, create=True))
            stack.enter_context(patch.object(sys, "argv", ["app.py"]))
            stack.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}))
            stack.enter_context(patch("shop.db.config_dir", return_value=self.root))
            stack.enter_context(patch("shop.db.connect", side_effect=AssertionError("Opened local books")))
            stack.enter_context(patch("shop.windows_setup.installation_dir", return_value=self.root))
            launch = stack.enter_context(patch("app.launch_desktop"))
            (self.root / "role.txt").write_text("client\n")
            app.main()
            _, _, license_client, owner_ready, _, link = launch.call_args.args
            self.assertIsNone(license_client)
            self.assertTrue(owner_ready)
            self.assertFalse(link.status()["paired"])
            self.assertEqual(link.request({"op": "bootstrap"}, "")[1], 502)

    def test_invalid_role_fails_closed(self):
        self.assertEqual(installed_role(self.root), "standalone")
        (self.root / "role.txt").write_text("invalid")
        with self.assertRaises(ValueError):
            installed_role(self.root)

    def test_private_calls_cannot_be_sent_by_the_browser(self):
        for role in ("server", "client"):
            link = DesktopLink(role, self.root)
            for op in ("_transferLicense", "_backupOnClose"):
                with self.assertRaises(PermissionError):
                    link.request({"op": op}, "")

    def test_server_reports_addresses_without_generating_pairing_code(self):
        link = DesktopLink("server", self.root)
        with patch("shop.network.lan_addresses", return_value=["192.168.3.21"]), \
                patch.object(link.client, "request", return_value=({}, 200, None)) as request:
            result, status, _ = link.request({"op": "networkStatus"}, "")
            self.assertEqual(status, 200)
            self.assertEqual(result["value"]["addresses"], ["192.168.3.21"])
            request.assert_called_once_with({"op": "licenseStatus"}, "")
            with self.assertRaises(PermissionError):
                link.request({"op": "updateServerAddress", "host": "192.168.3.22"}, "")

    def test_paired_remote_cannot_manage_the_main_server(self):
        with patch("shop.network.LanServer"):
            service = SharedBooks(self.root, unittest.mock.Mock())
        for op in ("claimOwner", "activateLicense", "restore", "pairingInfo", "_transferLicense"):
            with self.assertRaises(PermissionError):
                service.remote({"op": op}, "session")
        with self.assertRaises(PermissionError):
            service.remote({"op": "_backupOnClose", "ticket": "unissued"}, "")

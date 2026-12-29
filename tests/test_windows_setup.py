"""Exercise role provisioning in a temporary directory with all Windows operations mocked."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import configure_desktop_profile
from shop import windows_setup as setup


class DesktopProfileTests(unittest.TestCase):
    def test_autofill_disabled_without_resetting_other_profile_or_printer_preferences(self):
        profile = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = profile / "Default" / "Preferences"
        path.parent.mkdir()
        path.write_text(json.dumps({
            "autofill": {"profile_enabled": True, "credit_card_enabled": True},
            "credentials_enable_autofill_passwords": True,
            "printing": {"print_preview_sticky_settings": {"appState": json.dumps({"version": 2, "copies": 2})}},
        }), encoding="utf-8")
        for _ in range(2):
            configure_desktop_profile(profile)
        prefs = json.loads(path.read_text(encoding="utf-8"))
        for key in ("credentials_enable_service", "credentials_enable_autofill_passwords", "credentials_enable_autosave"):
            self.assertFalse(prefs[key])
        self.assertFalse(prefs["autofill"]["profile_enabled"])
        self.assertTrue(prefs["autofill"]["credit_card_enabled"])
        settings = json.loads(prefs["printing"]["print_preview_sticky_settings"]["appState"])
        self.assertFalse(settings["isHeaderFooterEnabled"])
        self.assertEqual(settings["copies"], 2)


class WindowsSetupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(setup, "installation_dir", return_value=self.root))
        self.enterContext(patch.object(setup, "secure_root"))
        self.enterContext(patch.object(setup, "system_exe", side_effect=lambda name: name))
        self.enterContext(patch.object(setup, "close_desktop"))
        self.command = self.enterContext(patch.object(setup, "command"))
        self.status = self.enterContext(patch.object(setup, "service_status", return_value=4))
        self.pc = setup.Installation(self.root / "Program Files" / "FM Solutions")
        self.pc.registered_service_image = Mock(return_value=None)

        def provision(seed, fresh_client):
            (self.root / "connection").mkdir(exist_ok=True)
            if not self.pc.state:
                self.pc.state = {"id": "old", "shop_sid": "S-1-5-21-1", "ready": True}
            if fresh_client:
                self.pc.state.update(client_id="new", shop_sid="S-1-5-21-2")

        self.pc.provision = Mock(side_effect=provision)

    def commands(self, *prefix):
        return [call.args for call in self.command.call_args_list if call.args[:len(prefix)] == prefix]

    def rules(self, action):
        return self.commands("netsh.exe", "advfirewall", "firewall", action, "rule")

    def assert_inbound(self, rule, program, protocol, port):
        self.assertEqual(set(rule[6:]), {
            f"program={program}", "dir=in", "action=allow", f"protocol={protocol}", f"localport={port}",
            "profile=private", "remoteip=localsubnet", "enable=yes",
        })

    def test_clean_client_and_silent_update_do_not_create_local_books(self):
        self.pc.install("client", None, False)
        self.pc.install(None, None, False)
        self.assertEqual(self.pc.role_file.read_text().strip(), "client")
        self.pc.provision.assert_not_called()
        self.assertFalse(self.pc.state_file.exists())
        self.assertFalse(self.pc.lan_dir.exists())
        self.assertFalse(self.commands("sc.exe"))
        initial, update = self.rules("add")
        self.assert_inbound(initial, self.pc.app_path / "app" / "FM Solutions.exe", "UDP", 5353)
        self.assertEqual(initial, update)
        self.assertEqual(len([r for r in self.rules("delete") if r[5:] == initial[5:7]]), 2)
        self.assertIn("*S-1-5-11:R", self.commands("icacls.exe", self.pc.role_file)[0])
        with self.assertRaises(ValueError):
            self.pc.install("client", None, True)

    def test_server_service_and_firewall_are_limited_to_the_worker(self):
        self.pc.install("server", self.root, False)
        create, = self.commands("sc.exe", "create", setup.LAN_SERVICE)
        self.assertIn(r"NT AUTHORITY\LocalService", create)
        self.assertEqual(create[create.index("depend=") + 1], setup.SERVICE)
        self.assertEqual(create[create.index("start=") + 1], "auto")
        mdns, tcp, udp = self.rules("add")
        worker = self.pc.lan_host.with_name("FM Solutions LAN.exe")
        self.assert_inbound(mdns, worker, "UDP", 5353)
        self.assert_inbound(tcp, worker, "TCP", setup.LAN_PORT)
        self.assert_inbound(udp, worker, "UDP", setup.LAN_PORT)
        service = f"NT SERVICE\\{setup.LAN_SERVICE}:(OI)(CI)"
        self.assertIn(service + "RX", self.commands("icacls.exe", self.root / "connection")[0])
        self.assertIn(service + "M", self.commands("icacls.exe", self.pc.lan_dir)[0])
        self.assertFalse(self.commands("icacls.exe", self.pc.data))
        for name in ("local", "backups"):
            access, = self.commands("icacls.exe", self.pc.lan_dir / name)
            self.assertIn("*S-1-5-21-1:(OI)(CI)RX", access)

    def test_keep_then_fresh_business_across_role_changes(self):
        self.pc.install("server", self.root, False)
        folder = self.pc.lan_dir
        previous = folder / "backups" / "shop.json"
        previous.write_text("old business")
        token = folder / "local" / "server.json"
        token.write_text("old token")
        self.pc.registered_service_image.return_value = "registered"
        self.status.return_value = 1
        self.pc.install("standalone", self.root, False)
        self.assertTrue(self.commands("sc.exe", "delete", setup.LAN_SERVICE))
        self.assertFalse(self.commands("sc.exe", "delete", setup.SERVICE))
        self.status.return_value = 4
        self.pc.registered_service_image.return_value = None
        self.pc.install("server", self.root, False)
        self.assertEqual(token.read_text(), "old token")
        self.assertEqual(previous.read_text(), "old business")
        self.pc.install("standalone", self.root, True)
        self.assertFalse(folder.exists())
        archive, = (self.root / "recovery").glob("lan-*")
        self.assertEqual((archive / "backups" / "shop.json").read_text(), "old business")
        self.assertTrue(self.commands("icacls.exe", folder / "backups", "/reset"))
        self.pc.install("server", self.root, False)
        self.assertEqual(self.pc.state["lan_id"], "new")
        self.assertFalse(token.exists())
        self.assertFalse(previous.exists())
        self.assertIn("*S-1-5-21-2:(OI)(CI)RX", self.commands("icacls.exe", folder / "local")[-1])

    def test_switch_to_client_removes_listener_before_database_and_keeps_books(self):
        self.pc.install("server", self.root, False)
        server_rules = {r[5:7] for r in self.rules("add")}
        self.pc.data.mkdir()
        books = self.pc.data / "sample"
        books.write_text("books")
        self.command.reset_mock()
        self.status.return_value = 1
        self.pc.registered_service_image.return_value = "registered"
        self.pc.install("client", None, False)
        self.assertEqual([c[2] for c in self.commands("sc.exe", "delete")], [setup.LAN_SERVICE, setup.SERVICE])
        self.assertTrue(server_rules.issubset({r[5:] for r in self.rules("delete")}))
        client_rule, = self.rules("add")
        self.assert_inbound(client_rule, self.pc.app_path / "app" / "FM Solutions.exe", "UDP", 5353)
        self.assertEqual(books.read_text(), "books")
        self.assertEqual(self.pc.role_file.read_text().strip(), "client")

    def test_uninstall_client_removes_mdns_without_any_services(self):
        self.pc.install("client", None, False)
        client_rule, = self.rules("add")
        self.command.reset_mock()
        self.pc.uninstall()
        self.assertIn(client_rule[5:7], [r[5:] for r in self.rules("delete")])
        self.assertFalse(self.rules("add"))
        self.assertFalse(self.commands("sc.exe"))

    def test_standalone_has_no_inbound_rules_and_cleans_up_previous_role(self):
        self.pc.install("standalone", self.root, False)
        self.assertFalse(self.commands("netsh.exe"))
        self.pc.install("client", None, False)
        client_rule, = self.rules("add")
        self.command.reset_mock()
        self.pc.install("standalone", self.root, False)
        self.assertIn(client_rule[5:7], [r[5:] for r in self.rules("delete")])
        self.assertFalse(self.rules("add"))

    def test_mdns_policy_failure_preserves_main_server_and_legacy_firewall_rules(self):
        def restricted(program, *args, **options):
            if "localport=5353" in args:
                raise RuntimeError("Denied by policy.")

        self.command.side_effect = restricted
        with patch("sys.stderr") as log:
            self.pc.install("server", self.root, False)
        self.assertIn("Denied by policy.", str(log.write.call_args_list))
        self.assertTrue(self.commands("sc.exe", "start", setup.LAN_SERVICE))
        self.assertEqual(sum(f"localport={setup.LAN_PORT}" in r for r in self.rules("add")), 2)

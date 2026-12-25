"""TLS and local-network tests use synthetic books and temporary, loopback-only services."""

import os
import socket
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from shop import lan
from shop.network import DesktopLink


class LanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch("shop.lan.DISCOVERY_HOSTS", ("127.0.0.1",)))
        self.identity = uuid4()
        self.calls = []
        self.start_server()
        self.client = lan.LanClient(self.root / "one", port=self.port)
        self.other = lan.LanClient(self.root / "two", port=self.port)
        self.desktop = lan.LanClient.local(self.root / "server", port=self.port)

    def start_server(self, port=0):
        def remote(payload, session):
            self.calls.append((payload, session))
            if payload["op"] == "denied":
                raise PermissionError("Permission denied.")
            return {"session": session, **payload}, 200, "next-cookie"

        self.server = lan.LanServer(
            self.root / "server", remote, local_request=lambda payload, session: ({"local": True}, 200, None),
            installation_id=self.identity, host="127.0.0.1", name="Main", port=port,
        )
        self.server.start()
        self.addCleanup(self.server.stop)
        self.port = self.server.port

    def pair(self, client):
        info = self.server.pairing_info()
        self.assertEqual(info["port"], self.port)
        self.assertEqual(client.pair("127.0.0.1", info["code"].lower()), {"name": "Main", "host": "127.0.0.1"})
        return info["code"]

    def test_two_independent_devices_and_local_desktop(self):
        self.assertFalse(self.client.paired)
        with self.assertRaises(lan.LanError):
            self.client.request({"op": "get"}, "")
        code = self.pair(self.client)
        with self.assertRaisesRegex(lan.LanError, "new pairing code"):
            self.other.pair("127.0.0.1", code)
        self.pair(self.other)
        self.assertNotEqual(self.client._peer["token"], self.other._peer["token"])
        if os.name == "nt":
            self.assertNotIn(self.client._peer["token"].encode(), self.client._state.read_bytes())
        self.assertNotIn(self.client._peer["token"].encode(), self.server._devices_file.read_bytes())

        item = {"op": "save", "amount": Decimal("123456789012345678.012345")}
        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = [executor.submit(client.request, item, token)
                        for client, token in ((self.client, "user1"), (self.other, "user2"))]
            self.assertEqual([task.result() for task in requests],
                             [({"session": token, **item}, 200, "next-cookie") for token in ("user1", "user2")])
        self.assertCountEqual(self.calls, [(item, "user1"), (item, "user2")])
        for op in ("activateLicense", "claimOwner"):
            self.assertEqual(self.client.request({"op": op}, "")[1], 403)
            self.assertEqual(self.desktop.request({"op": op}, ""), ({"local": True}, 200, None))
        self.assertEqual(self.client.request({"op": "denied"}, ""), ({"error": "Permission denied."}, 403, None))
        self.assertTrue(self.client.paired)
        self.assertIsNone(self.server.authorize("Bearer " + self.server._local_token, "192.168.2.1"))

    def test_bad_expired_and_rate_limited_codes(self):
        stale = self.server.pairing_info()["code"]
        self.server.pairing_info()
        with self.assertRaisesRegex(lan.LanError, "Incorrect"):
            self.client.pair("127.0.0.1", stale)
        code = self.server.pairing_info()["code"]
        with self.assertRaisesRegex(lan.LanError, "IPv4"):
            self.client.pair("8.8.8.8", code)
        wrong_pin = ("A" if code[0] != "A" else "B") + code[1:]
        with self.assertRaisesRegex(lan.LanError, "does not match"):
            self.client.pair("127.0.0.1", wrong_pin)
        self.assertEqual(self.server._attempts, lan.PAIR_ATTEMPTS)
        wrong_secret = code[:-1] + ("A" if code[-1] != "A" else "B")
        for _ in range(lan.PAIR_ATTEMPTS):
            with self.assertRaisesRegex(lan.LanError, "Incorrect"):
                self.client.pair("127.0.0.1", wrong_secret)
        with self.assertRaisesRegex(lan.LanError, "new pairing code"):
            self.client.pair("127.0.0.1", code)
        code = self.server.pairing_info()["code"]
        self.server._expires = 0
        with self.assertRaisesRegex(lan.LanError, "new pairing code"):
            self.client.pair("127.0.0.1", code)
        self.assertFalse(self.client.paired)
        self.assertFalse(self.calls)

    def test_shutdown_drains_pending_calls(self):
        started = threading.Event()
        finish = threading.Event()

        def pending(payload, token):
            started.set()
            finish.wait(5)
            return {"done": True}, 200, None

        self.server.local_request = pending
        with ThreadPoolExecutor(max_workers=2) as executor:
            call = executor.submit(self.desktop.request, {"op": "save"}, "")
            self.assertTrue(started.wait(3))
            stop = executor.submit(self.server.stop)
            try:
                self.assertTrue(self.server._stopping.wait(1))
                with self.assertRaises(TimeoutError):
                    stop.result(0.5)
            finally:
                finish.set()
            stop.result(2)
            self.assertEqual(call.result(), ({"done": True}, 200, None))

    def test_discovery_reconnect_and_fresh_identity(self):
        self.assertEqual(self.client.discover(), [{"host": "127.0.0.1", "name": "Main", "port": self.port}])
        self.pair(self.client)
        self.server.stop()
        self.start_server(self.port)
        client = lan.LanClient(self.root / "one", port=self.port)
        self.assertTrue(client.paired)
        self.assertEqual(client.request({"op": "read"}, "")[1], 200)
        self.assertEqual(self.desktop.request({"op": "read"}, "")[1], 200)
        client._peer["host"] = "127.0.0.2"
        self.assertEqual(client.request({"op": "read"}, "")[1], 200)
        self.assertEqual(client.host, "127.0.0.1")

        self.server.stop()
        self.identity = uuid4()
        self.start_server(self.port)
        with self.assertRaises(lan.LanError):
            client.request({"op": "read"}, "")
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(client.paired)
        self.pair(client)
        self.assertEqual(client.request({"op": "read"}, "")[1], 200)
        self.server._devices.clear()
        with self.assertRaisesRegex(lan.LanError, "Pair this computer"):
            client.request({"op": "read"}, "")
        self.assertFalse(client.paired)
        self.assertFalse(client._state.exists())

    def test_manual_repair_uses_original_credential_and_preserves_session(self):
        self.pair(self.client)
        old = dict(self.client._peer)
        # Simulate a saved V1.1.0 address after the router has reassigned it.
        self.client._save_peer(dict(old, host="127.0.0.2"))
        link = DesktopLink("client", self.root / "one", port=self.port)
        link._ticket = "existing-backup-ticket"
        with patch.object(link.client, "discover", side_effect=AssertionError("Unnecessary discovery")):
            result, status, cookie = link.request({"op": "updateServerAddress", "host": " 127.0.0.1 "}, "my-session")
            self.assertEqual((status, cookie, link._ticket), (200, None, "existing-backup-ticket"))
            self.assertTrue(result["value"]["connected"] and result["value"]["paired"])
            self.assertEqual(result["value"]["host"], "127.0.0.1")
            self.assertEqual(self.calls, [({"op": "licenseStatus"}, "")])
            self.assertEqual(link.request({"op": "status"}, "my-session")[0]["session"], "my-session")
        restored = lan.LanClient(self.root / "one", port=self.port)
        self.assertEqual(restored._peer, old)
        self.assertEqual(len(self.server._devices), 1)

    def test_manual_repair_does_not_trust_another_server_or_invalid_address(self):
        self.pair(self.client)
        link = DesktopLink("client", self.root / "one", port=self.port)
        original = self.client._state.read_bytes()
        self.server.stop()
        self.identity = uuid4()
        self.start_server(self.port)
        for host in ("127.0.0.1", "8.8.8.8", "host.local", "192.168.1.2:18765", None, ""):
            self.assertEqual(link.request({"op": "updateServerAddress", "host": host}, "")[1], 400)
            self.assertEqual(self.client._state.read_bytes(), original)
        self.assertEqual(self.calls, [])
        self.assertTrue(link.client.paired)
        self.assertFalse(self.server._devices)

    def test_manual_repair_requires_valid_pairing(self):
        link = DesktopLink("client", self.root / "one", port=self.port)
        payload = {"op": "updateServerAddress", "host": "127.0.0.1"}
        self.assertEqual(link.request(payload, "")[1], 409)
        self.pair(link.client)
        self.server._devices.clear()
        self.assertEqual(link.request(payload, "")[1], 409)
        self.assertFalse(link.client.paired)
        self.assertFalse(link.client._state.exists())
        self.assertEqual(self.calls, [])

    def test_mdns_recovers_when_broadcast_fails_and_deduplicates(self):
        self.pair(self.client)
        self.client._save_peer(dict(self.client._peer, host="127.0.0.2"))
        row = {"host": "127.0.0.1", "name": "Main", "pin": self.server.pin, "port": self.port}
        other = dict(row, host="127.0.0.3", pin="B" * 52)
        self.enterContext(patch.object(lan, "DISCOVERY_HOSTS", ("255.255.255.255",)))
        browser = self.enterContext(patch.object(lan.mdns, "Browser"))
        browser.return_value.results.return_value = [
            row, dict(row, host="127.0.0.2"), other, dict(row, pin="bad"), dict(row, pin="D" * 52),
            dict(row, host="8.8.8.8", pin="A" * 52), dict(row, port=0, pin="C" * 52),
        ]
        udp = self.enterContext(patch.object(self.client, "_broadcast", return_value=[row]))
        self.assertEqual(self.client.discover(), [
            {"host": host, "name": "Main", "port": self.port} for host in ("127.0.0.1", "127.0.0.3")
        ])
        udp.side_effect = OSError("Blocked")
        self.assertEqual(self.client.request({"op": "save"}, "session")[1], 200)
        self.assertEqual(self.calls, [({"op": "save"}, "session")])
        self.assertEqual(lan.LanClient(self.root / "one", port=self.port).host, "127.0.0.1")
        self.client.close()
        browser.return_value.start.assert_called_once()
        browser.return_value.close.assert_called_once()

    def test_unavailable_discovery_retains_pairing_and_does_not_replay_writes(self):
        self.pair(self.client)
        original = self.client._state.read_bytes()
        with patch.object(lan, "_connect", side_effect=OSError()), patch.object(self.client, "_broadcast", return_value=[]):
            with self.assertRaises(lan.LanError):
                self.client.request({"op": "save"}, "session")
        self.assertTrue(self.client.paired)
        self.assertEqual(self.client._state.read_bytes(), original)
        self.assertEqual(self.calls, [])
        original_post = lan._post
        def interrupted(*args):
            original_post(*args)
            raise lan.LanError("Response lost")
        with patch.object(lan, "_post", side_effect=interrupted):
            with self.assertRaisesRegex(lan.LanError, "Response lost"):
                self.client.request({"op": "save"}, "session")
        self.assertEqual(self.calls, [({"op": "save"}, "session")])

    def test_https_starts_even_if_udp_port_is_busy(self):
        self.server.stop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as busy:
            busy.bind(("127.0.0.1", self.port))
            self.start_server(self.port)
            self.assertIsNone(self.server._udp)
            self.pair(self.client)
            self.assertEqual(self.client.request({"op": "status"}, "")[1], 200)

    def test_existing_udp_fallback_works_when_mdns_is_unavailable(self):
        self.client._browser = Mock()
        self.client._browser.results.return_value = []
        self.assertEqual(self.client.discover(), [{"host": "127.0.0.1", "name": "Main", "port": self.port}])
        self.client.close()


if __name__ == "__main__":
    unittest.main()

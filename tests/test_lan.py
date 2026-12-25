"""TLS and local-network tests use synthetic books and temporary, loopback-only services."""

import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from shop import lan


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


if __name__ == "__main__":
    unittest.main()

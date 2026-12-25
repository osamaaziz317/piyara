"""Exercise DNS-SD without joining a live network or publishing service records."""

import socket
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from shop import LAN_PORT, mdns


PIN = "B" * 52
INSTANCE = "fm-test." + mdns.SERVICE_TYPE


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.module = MagicMock()
        self.enterContext(patch.dict(sys.modules, {"zeroconf": self.module}))
        self.zc = self.module.Zeroconf.return_value.__enter__.return_value
        self.ips = ["192.168.1.20"]

    def test_private_addresses_and_dns_fallback(self):
        def adapter(name, *addresses):
            return SimpleNamespace(nice_name=name, ips=[
                SimpleNamespace(ip=ip, nice_name="Wi-Fi") for ip in addresses
            ])

        adapters = [
            adapter("Ethernet", "10.0.0.5", "169.254.22.44", "127.0.0.1"),
            adapter("Intel(R) Wi-Fi 6", "192.168.1.2", "192.168.1.2", ("::1", 0, 0)),
            adapter("WireGuard Tunnel", "10.0.0.4"),
            adapter("Microsoft Wi-Fi Direct Virtual Adapter", "192.168.100.1"),
            adapter("Bluetooth", "169.254.1.2", "8.8.8.8"),
        ]
        with patch.dict(sys.modules, {"ifaddr": SimpleNamespace(get_adapters=lambda: adapters)}):
            self.assertEqual(mdns.lan_addresses(), ["10.0.0.5", "192.168.1.2"])
        with patch.dict(sys.modules, {"ifaddr": None}), patch.object(socket, "getaddrinfo") as resolve:
            resolve.return_value = [(("172.16.1.20", 0),), (("127.0.0.1", 0),)]
            self.assertEqual(mdns.lan_addresses(), ["172.16.1.20"])
            resolve.side_effect = OSError("offline")
            self.assertEqual(mdns.lan_addresses(), [])

    def start_endpoint(self, endpoint):
        self.enterContext(patch.object(mdns, "lan_addresses", side_effect=lambda: list(self.ips)))
        self.addCleanup(endpoint.close)
        endpoint.start()
        endpoint.start()

    def test_offline_boot_port_failure_dhcp_and_sleep(self):
        self.ips.clear()
        clock = self.enterContext(patch.object(mdns, "time"))
        clock.time.return_value = 123
        self.enterContext(patch.object(mdns, "lan_addresses", side_effect=lambda: list(self.ips)))
        self.module.Zeroconf.side_effect = [OSError("port occupied")] + [self.module.Zeroconf.return_value] * 3
        advertiser = mdns.Advertiser("Shop PC", PIN, LAN_PORT)
        first, second = "192.168.1.10", "192.168.1.25"
        changes = iter([(first, 126), (first, 129), (first, 132), (second, 135), (second, 240)])

        def tick(_timeout):
            event = next(changes, None)
            if event is None:
                advertiser._closed.set()
                return True
            host, now = event
            self.ips[:] = [host]
            clock.time.return_value = now
            return False

        with patch.object(advertiser._closed, "wait", side_effect=tick):
            advertiser._run()
        attempts = self.module.Zeroconf.call_args_list
        self.assertEqual([c.kwargs["interfaces"] for c in attempts], [[first], [first], [second], [second]])
        self.assertTrue(all(c.kwargs["ip_version"] == self.module.IPVersion.V4Only for c in attempts))
        self.assertEqual(self.zc.register_service.call_count, 3)
        self.zc.update_interfaces.assert_called_once_with()
        for host, info in zip((first, second, second), self.module.ServiceInfo.call_args_list, strict=True):
            self.assertEqual(info.args[0], "_fmsolutions._tcp.local.")
            self.assertEqual(info.kwargs["parsed_addresses"], [host])
            self.assertEqual(info.kwargs["port"], LAN_PORT)
            self.assertEqual(info.kwargs["properties"], {"name": "Shop PC", "pin": PIN})
        self.assertEqual(self.module.Zeroconf.return_value.__exit__.call_count, 3)

    def test_browser_refresh_update_withdrawal_and_invalid_records(self):
        ready = threading.Event()
        self.module.ServiceBrowser.return_value.__enter__.side_effect = ready.set
        browser = mdns.Browser(LAN_PORT)
        self.start_endpoint(browser)
        self.assertTrue(ready.wait(2))
        self.module.ServiceBrowser.assert_called_once_with(self.zc, mdns.SERVICE_TYPE, listener=browser)
        args = self.zc, mdns.SERVICE_TYPE, INSTANCE
        info = self.zc.get_service_info.return_value
        info.port = LAN_PORT
        info.properties = {b"name": b"Main", b"pin": PIN.encode()}
        info.parsed_addresses.return_value = ["127.0.0.1", "10.1.1.1", "8.8.8.8", "::1"]
        browser.add_service(*args)
        self.assertEqual(browser.results(), [{"host": "10.1.1.1", "name": "Main", "port": LAN_PORT, "pin": PIN}])
        browser._last_query -= 10
        browser.results()
        browser.results()
        self.zc.send.assert_called_once()
        info.parsed_addresses.return_value = ["10.1.1.2"]
        browser.update_service(*args)
        self.assertEqual([server["host"] for server in browser.results()], ["10.1.1.2"])
        browser.remove_service(*args)
        self.assertFalse(browser.results())
        info.port = 443
        browser.add_service(*args)
        self.assertFalse(browser.results())
        info.port = LAN_PORT
        for name, pin in [(b"Main", b"short"), (b"\xff", PIN.encode()), (b"\n", PIN.encode()), (None, None)]:
            info.properties = {b"name": name, b"pin": pin}
            browser.add_service(*args)
            self.assertFalse(browser.results())
        info.properties = {b"name": b"Main", b"pin": PIN.encode()}
        browser.add_service(*args)
        self.assertTrue(browser.results())
        browser.close()
        browser.add_service(*args)
        self.assertFalse(browser.results())
        self.module.ServiceBrowser.return_value.__exit__.assert_called_once()

    def test_missing_library_and_bounded_shutdown(self):
        browser = mdns.Browser(LAN_PORT)
        with patch.dict(sys.modules, {"zeroconf": None}):
            browser.start()
            browser.close()
        self.assertEqual(browser.results(), [])
        self.assertFalse(browser._thread.is_alive())
        endpoint = mdns.Advertiser("Shop", PIN, LAN_PORT)
        with patch.object(threading, "Thread", return_value=Mock()) as worker:
            endpoint.start()
            endpoint.close()
            self.assertTrue(worker.call_args.kwargs["daemon"])
            self.assertLessEqual(worker.return_value.join.call_args.kwargs["timeout"], 1)

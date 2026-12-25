"""Optional IPv4 DNS-SD discovery for the local FM Solutions service."""

import ipaddress
import re
import socket
import threading
import time
from contextlib import ExitStack, suppress


SERVICE_TYPE = "_fmsolutions._tcp.local."
CHECK_INTERVAL = 2.5
# Windows can keep link-local 169.254 addresses on disconnected adapters.
NETWORKS = tuple(ipaddress.IPv4Network(block) for block in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
))
VIRTUAL = re.compile(
    r"virtual|vpn|tunnel|wireguard|tailscale|zerotier|hyper-v|vethernet|vmware|docker|"
    r"\b(?:tap|tun|wg|veth|utun)\d*\b", re.IGNORECASE,
)


def _lan_ip(address):
    if not isinstance(address, str):
        return False
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return any(ip in block for block in NETWORKS)


def lan_addresses():
    """Use adapter addresses rather than cached host DNS after a DHCP change."""
    try:
        from ifaddr import get_adapters

        return sorted({
            item.ip for adapter in get_adapters() for item in adapter.ips
            if _lan_ip(item.ip) and not VIRTUAL.search(f"{adapter.nice_name} {item.nice_name}")
        })
    except (ImportError, OSError, ValueError, AttributeError, AssertionError):
        with suppress(OSError):
            endpoints = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
            return sorted({address[0] for *_, address in endpoints if _lan_ip(address[0])})
        return []


class _Endpoint:
    """Keep multicast setup, adapter changes and teardown off desktop and service threads."""

    def __init__(self, port):
        self.port = port
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    def start(self):
        with self._lock:
            if self._thread or self._closed.is_set():
                return
            thread = threading.Thread(target=self._run, name="FM mDNS", daemon=True)
            with suppress(RuntimeError):
                thread.start()
                self._thread = thread

    def close(self):
        self._closed.set()
        with self._lock:
            thread = self._thread
        if thread:
            thread.join(timeout=1)

    def _run(self):
        try:
            import zeroconf
        except (ImportError, OSError):
            return
        while not self._closed.is_set():
            try:
                addresses = lan_addresses()
                with ExitStack() as stack:
                    if addresses and not self._closed.is_set():
                        zc = stack.enter_context(zeroconf.Zeroconf(
                            interfaces=addresses, ip_version=zeroconf.IPVersion.V4Only,
                        ))
                        if self._closed.is_set():
                            return
                        self._bind(zeroconf, zc, addresses, stack)
                    last = time.time()
                    while not self._closed.wait(CHECK_INTERVAL):
                        now = time.time()
                        # Sleep/resume can invalidate sockets without changing the IP.
                        if now - last > 3 * CHECK_INTERVAL or lan_addresses() != addresses:
                            break
                        # A multicast join can fail silently while Windows brings
                        # the adapter up. Retry missing sockets on unchanged IPs.
                        if addresses:
                            zc.update_interfaces()
                        last = now
            except Exception:
                # Missing multicast support, an occupied port or a disappearing
                # interface must not stop direct HTTPS or the UDP responder.
                self._closed.wait(CHECK_INTERVAL)


class Advertiser(_Endpoint):
    def __init__(self, name, pin, port):
        super().__init__(port)
        self.name = name
        self.pin = pin

    def _bind(self, module, zc, addresses, stack):
        hostname = "fm-" + self.pin[:16].lower()
        # DNS TXT entries have a 255-byte limit including the property key.
        label = self.name[:80].encode("utf-8")[:250].decode("utf-8", "ignore")
        info = module.ServiceInfo(
            SERVICE_TYPE, f"{hostname}.{SERVICE_TYPE}", port=self.port, server=f"{hostname}.local.",
            parsed_addresses=addresses, properties={"name": label, "pin": self.pin},
            host_ttl=30, other_ttl=30,
        )
        # Zeroconf.close() withdraws registered services before leaving the group.
        zc.register_service(info, allow_name_change=True)


class Browser(_Endpoint):
    def __init__(self, port):
        super().__init__(port)
        self._changed = threading.Condition()
        self._records = {}
        self._zc = None

    def _bind(self, module, zc, addresses, stack):
        with self._changed:
            self._zc = zc
            self._last_query = time.monotonic()
        stack.callback(self._clear)
        stack.enter_context(module.ServiceBrowser(zc, SERVICE_TYPE, listener=self))

    def _clear(self):
        with self._changed:
            self._zc = None
            self._records.clear()
            self._changed.notify_all()

    def close(self):
        self._closed.set()
        self._clear()
        super().close()

    def _resolve(self, zc, service_type, instance):
        info = zc.get_service_info(service_type, instance, timeout=600)
        if not info or info.port != self.port:
            return []
        name = info.properties[b"name"].decode("utf-8")
        pin = info.properties[b"pin"].decode("ascii")
        if not (1 <= len(name) <= 80 and name.isprintable() and re.fullmatch("[A-Z2-7]{52}", pin)):
            return []
        return [
            {"host": host, "name": name, "port": self.port, "pin": pin}
            for host in info.parsed_addresses() if _lan_ip(host)
        ]

    def add_service(self, zc, service_type, instance):
        if service_type != SERVICE_TYPE or self._closed.is_set():
            return
        # Resolve on ServiceBrowser's callback thread. A bad advertisement
        # must not terminate that listener or poison subsequent scans.
        try:
            entries = self._resolve(zc, service_type, instance)
        except Exception:
            entries = []
        with self._changed:
            if zc is self._zc:
                key = instance.lower()
                if entries:
                    self._records[key] = entries
                    self._changed.notify_all()
                else:
                    self._records.pop(key, None)

    update_service = add_service

    def remove_service(self, zc, service_type, instance):
        with self._changed:
            if zc is self._zc and service_type == SERVICE_TYPE:
                self._records.pop(instance.lower(), None)

    def results(self, timeout=0):
        """Return only discovery hints. The LAN client must verify the TLS pin."""
        with self._changed:
            now = time.monotonic()
            if self._zc and now - self._last_query >= 2:
                # Re-query on a new scan even if startup announcements were
                # missed while the router was restarting. Ask for IN PTR records.
                self._last_query = now
                with suppress(Exception):
                    from zeroconf import DNSOutgoing, DNSQuestion

                    packet = DNSOutgoing(0)
                    packet.add_question(DNSQuestion(SERVICE_TYPE, 12, 1))
                    self._zc.send(packet)
            if timeout > 0:
                self._changed.wait_for(lambda: self._records or self._closed.is_set(), timeout)
            return [dict(record) for entries in self._records.values() for record in entries]

"""Private-network desktop transport. PostgreSQL and the license stay on the Main Server."""

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

import psycopg
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import LAN_PORT as PORT, api, mdns
from .db import dumps
from .licensing import protect_windows


DISCOVERY = b"FM-SOLUTIONS/1 "
DISCOVERY_HOSTS = ("255.255.255.255", "127.0.0.1")
DISCOVERY_SECONDS = 0.9
MAX_BODY = 129 * 1024 * 1024
MAX_CONNECTIONS = 24
LOCAL_RESERVE = 4
PAIR_SECONDS = 300
PAIR_ATTEMPTS = 5
PIN_LENGTH = 12
DISCONNECTED = "Main Server disconnected. Check that it is on and connected to the same Wi-Fi."
NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16",
))


class LanError(ValueError):
    """A network problem or pairing error that can be shown on the desktop."""


class PairingRequired(LanError):
    """The client has no valid credential for this installation."""


def _local_ip(host):
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return any(address in network for network in NETWORKS)


def _check_host(value):
    if not isinstance(value, str) or not _local_ip(value.strip()):
        raise LanError("Enter the Main Server's local IPv4 address.")
    return value.strip()


def _save(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _fingerprint(der):
    return base64.b32encode(hashlib.sha256(der).digest()).decode("ascii").rstrip("=")


def _server_tls(path):
    # Setup restricts this directory to the service, administrators and SYSTEM.
    if not path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        now = datetime.now(timezone.utc)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "FM Solutions Main Server")])
        certificate = (
            x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3650))
            .sign(key, hashes.SHA256())
        )
        pem = certificate.public_bytes(serialization.Encoding.PEM)
        pem += key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
        _save(path, pem)
    cert = x509.load_pem_x509_certificate(path.read_bytes())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(path)
    return context, _fingerprint(cert.public_bytes(serialization.Encoding.DER))


class LanServer(ThreadingHTTPServer):
    """A per-business HTTPS endpoint with independent UDP and mDNS discovery."""

    def __init__(self, directory, request, *, local_request, installation_id, name=None, host="0.0.0.0", port=PORT):
        directory = Path(directory)
        identity = str(UUID(str(installation_id)))
        self.name = (name or socket.gethostname())[:80]
        self.remote_request = request
        self.local_request = local_request
        self.tls, self.pin = _server_tls(directory / f"{identity}.pem")
        self._devices_file = directory / f"{identity}.json"
        self._devices = set(json.loads(self._devices_file.read_bytes())) if self._devices_file.exists() else set()
        self._local_file = directory / "local" / "server.json"
        self._local_token = secrets.token_urlsafe(32)
        self._lock = threading.Lock()
        self._code = None
        self._attempts = 0
        self._expires = 0
        self._stopping = threading.Event()
        self._listener = self._beacon = None
        self._workers = threading.Condition()
        self._active = 0
        super().__init__((host, port), _Handler)
        self.port = self.server_port
        self._advertiser = None
        self._udp = None
        try:
            self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._udp.bind((host, self.port))
            self._udp.settimeout(0.25)
        except OSError:
            # A blocked discovery socket must not prevent HTTPS or local use.
            if self._udp:
                self._udp.close()
                self._udp = None

    def start(self):
        local = {"name": self.name, "host": "127.0.0.1", "pin": self.pin, "token": self._local_token}
        _save(self._local_file, dumps(local).encode())
        self._listener = threading.Thread(target=self.serve_forever, args=(0.2,), daemon=True)
        self._listener.start()
        if self._udp:
            self._beacon = threading.Thread(target=self._discovery_loop, daemon=True)
            self._beacon.start()
        if self.server_address[0] == "0.0.0.0":
            self._advertiser = mdns.Advertiser(self.name, self.pin, self.port)
            self._advertiser.start()

    def stop(self):
        if self._stopping.is_set():
            return
        self._stopping.set()
        if self._advertiser:
            self._advertiser.close()
        if self._listener and self._listener.is_alive():
            self.shutdown()
            self._listener.join()
        if self._udp:
            self._udp.close()
        self.server_close()
        if self._beacon and self._beacon.is_alive():
            self._beacon.join()
        # The Windows host allows 30 seconds for shutdown. Give in-flight
        # transactions and backups time to complete before stopping licensing.
        with self._workers:
            self._workers.wait_for(lambda: self._active == 0, timeout=25)

    def verify_request(self, request, client_address):
        return _local_ip(client_address[0])

    def process_request(self, request, client_address):
        # Bound unauthenticated TLS handshakes and leave room for the main desktop.
        limit = MAX_CONNECTIONS if client_address[0] == "127.0.0.1" else MAX_CONNECTIONS - LOCAL_RESERVE
        with self._workers:
            if self._active >= limit:
                self.shutdown_request(request)
                return
            self._active += 1
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._worker_done()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._worker_done()

    def _worker_done(self):
        with self._workers:
            self._active -= 1
            self._workers.notify_all()

    def finish_request(self, request, client_address):
        # Perform the handshake in the worker, never in the accept loop.
        request.settimeout(8)
        with suppress(OSError):
            with self.tls.wrap_socket(request, server_side=True) as stream:
                super().finish_request(stream, client_address)

    def _discovery_loop(self):
        while not self._stopping.is_set():
            try:
                query, address = self._udp.recvfrom(256)
                if (_local_ip(address[0]) and query.startswith(DISCOVERY)
                        and len(query) == len(DISCOVERY) + 16):
                    info = dumps({"name": self.name, "pin": self.pin}).encode()
                    self._udp.sendto(query + info, address)
            except OSError:
                continue

    def pairing_info(self):
        """Only the authenticated main desktop can ask for a one-use code."""
        with self._lock:
            self._code = base64.b32encode(secrets.token_bytes(5)).decode("ascii")
            self._expires = time.monotonic() + PAIR_SECONDS
            self._attempts = PAIR_ATTEMPTS
            compact = self.pin[:PIN_LENGTH] + self._code
            code = "-".join(compact[i:i + 4] for i in range(0, len(compact), 4))
            expires = int(time.time() + self._expires - time.monotonic())
        return {"name": self.name, "addresses": mdns.lan_addresses(), "port": self.port,
                "code": code, "expiresAt": expires}

    def pair(self, code):
        with self._lock:
            if not self._code or time.monotonic() >= self._expires:
                raise LanError("Request a new pairing code from the Main Server.")
            if not isinstance(code, str) or not code.isascii() or not hmac.compare_digest(code, self._code):
                self._attempts -= 1
                if self._attempts <= 0:
                    self._code = None
                raise LanError("Incorrect pairing code. Check the code on the Main Server.")
            token = secrets.token_urlsafe(32)
            devices = self._devices | {hashlib.sha256(token.encode()).hexdigest()}
            _save(self._devices_file, dumps(sorted(devices)).encode())
            self._devices = devices
            self._code = None
            return {"name": self.name, "token": token}

    def authorize(self, header, address):
        if not header.startswith("Bearer "):
            return None
        token = header[7:]
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        if address == "127.0.0.1" and hmac.compare_digest(token, self._local_token):
            return self.local_request, True
        if hashlib.sha256(token.encode()).hexdigest() in self._devices:
            return self.remote_request, False
        return None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, content):
        body = dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path not in ("/rpc", "/pair") or self.headers.get("Content-Type") != "application/json":
            self._send(400, {"error": "Invalid desktop request."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= (512 if self.path == "/pair" else MAX_BODY):
                raise ValueError()
            if self.path == "/rpc":
                auth = self.server.authorize(self.headers.get("Authorization", ""), self.client_address[0])
                if auth is None:
                    # On Windows an unread TLS record can reset the connection,
                    # hiding the rejection from a previously paired desktop.
                    self.rfile.read(min(length, 65536))
                    self._send(403, {"error": "Pair this computer with the Main Server again."})
                    return
                callback, local = auth
            data = json.loads(self.rfile.read(length), parse_float=Decimal)
            if not isinstance(data, dict):
                raise ValueError()
            if self.path == "/pair":
                self._send(200, self.server.pair(data.get("code")))
                return
            payload, token = data["request"], data["session"]
            if not isinstance(payload, dict) or not isinstance(token, str) or len(token) > 256:
                raise ValueError()
        except LanError as error:
            self._send(400, {"error": str(error)})
            return
        except (ValueError, KeyError, TypeError, RecursionError):
            self._send(400, {"error": "Invalid request."})
            return
        try:
            if not local and payload.get("op") in ("activateLicense", "claimOwner", "pairingInfo"):
                raise PermissionError("Complete setup on the Main Server.")
            reply = callback(payload, token)
        except PermissionError as error:
            reply = {"error": str(error)}, 403, None
        except api.Conflict as error:
            reply = {"error": str(error)}, 409, None
        except (KeyError, ValueError, TypeError, IndexError, ArithmeticError) as error:
            reply = {"error": str(error)}, 400, None
        except psycopg.IntegrityError:
            reply = {"error": "This record conflicts with an existing record."}, 409, None
        except psycopg.Error:
            reply = {"error": "The Main Server database is unavailable."}, 503, None
        self._send(200, reply)


def _connect(host, port, expected, *, timeout=2):
    # Main Servers have no public DNS name. Authenticate the peer certificate
    # against the out-of-band pairing code before sending any secret or request.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    connection = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
    try:
        connection.connect()
        pin = _fingerprint(connection.sock.getpeercert(binary_form=True))
        if not hmac.compare_digest(pin[:len(expected)], expected):
            raise LanError("The Main Server does not match this pairing. Check its address and code.")
        connection.sock.settimeout(90)
        return connection, pin
    except BaseException:
        connection.close()
        raise


def _post(connection, path, body, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        connection.request("POST", path, body=dumps(body).encode(), headers=headers)
        reply = connection.getresponse()
        return reply.status, json.loads(reply.read(MAX_BODY + 1), parse_float=Decimal)
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise LanError(DISCONNECTED) from error
    finally:
        connection.close()


class LanClient:
    def __init__(self, directory, *, port=PORT):
        self.port = port
        self._lock = threading.Lock()
        self._search_lock = threading.Lock()
        self._browser = None
        self._local = False
        self._state = Path(directory) / "pairing.bin"
        try:
            self._peer = self._read_peer()
        except (OSError, ValueError):
            self._peer = None

    @classmethod
    def local(cls, directory, *, port=PORT):
        client = cls(directory, port=port)
        client._local = True
        client._state = Path(directory) / "local" / "server.json"
        client._peer = None
        return client

    @property
    def paired(self):
        return self._local or bool(self._peer)

    @property
    def name(self):
        return self._peer["name"] if self._peer else ""

    @property
    def host(self):
        return self._peer["host"] if self._peer else ""

    def _save_peer(self, peer):
        try:
            _save(self._state, protect_windows(dumps(peer).encode()))
        except OSError as error:
            raise LanError("Could not save the pairing on this computer.") from error
        self._peer = peer

    def _read_peer(self):
        data = self._state.read_bytes()
        peer = json.loads(data if self._local else protect_windows(data, decrypt=True))
        if (not isinstance(peer, dict)
                or not all(isinstance(peer.get(key), str) for key in ("host", "name", "pin", "token"))
                or not _local_ip(peer["host"]) or (self._local and peer["host"] != "127.0.0.1")
                or not re.fullmatch("[A-Z2-7]{52}", peer["pin"])
                or not re.fullmatch("[A-Za-z0-9_-]{43}", peer["token"])):
            raise LanError(DISCONNECTED)
        return peer

    def close(self):
        with self._search_lock:
            if self._browser:
                self._browser.close()
                self._browser = None

    def discover(self, *, matching_pin=None):
        """Merge untrusted hints. TLS verifies the peer before sending any credential."""
        with self._search_lock:
            loopback_only = DISCOVERY_HOSTS and all(host.startswith("127.") for host in DISCOVERY_HOSTS)
            if not self._local and not loopback_only:
                if self._browser is None:
                    self._browser = mdns.Browser(self.port)
                    self._browser.start()
                # Start the multicast query in parallel with the V1.1 UDP exchange.
                self._browser.results(timeout=0)
            deadline = time.monotonic() + DISCOVERY_SECONDS
            rows = []
            with suppress(OSError):
                rows.extend(self._broadcast(deadline))
            if self._browser:
                rows.extend(self._browser.results(timeout=max(0, deadline - time.monotonic())))

        servers = {}
        endpoints = set()
        for row in rows:
            host, name, pin = row.get("host"), row.get("name"), row.get("pin")
            if row.get("port") != self.port or not isinstance(host, str) or not _local_ip(host):
                continue
            if not isinstance(name, str) or not 1 <= len(name) <= 80 or not name.isprintable():
                continue
            if not isinstance(pin, str) or not re.fullmatch("[A-Z2-7]{52}", pin):
                continue
            if matching_pin and pin != matching_pin:
                continue
            # A fresh UDP reply precedes a possibly stale mDNS cache entry.
            # Show one row per server but try all of its addresses on reconnect.
            key = host if matching_pin else pin
            if key not in servers and host not in endpoints:
                servers[key] = {"name": name, "host": host, "port": self.port}
                endpoints.add(host)
        return list(servers.values())

    def _broadcast(self, deadline):
        query = DISCOVERY + secrets.token_bytes(16)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for destination in DISCOVERY_HOSTS:
                with suppress(OSError):
                    udp.sendto(query, (destination, self.port))
            while time.monotonic() < deadline:
                udp.settimeout(max(0.001, deadline - time.monotonic()))
                try:
                    reply, (host, port) = udp.recvfrom(1024)
                except ConnectionResetError:
                    continue  # Windows may report ICMP from an unused loopback port.
                except OSError:
                    break
                if port != self.port or not _local_ip(host) or not reply.startswith(query):
                    continue
                try:
                    info = json.loads(reply[len(query):])
                    yield {"host": host, "port": port, "pin": info["pin"], "name": info["name"]}
                except (ValueError, TypeError, KeyError):
                    continue

    def pair(self, host, code):
        if self._local:
            raise LanError("The Main Server is already local.")
        host = _check_host(host)
        compact = re.sub(r"[\s-]+", "", code).upper() if isinstance(code, str) else ""
        if not re.fullmatch(r"[A-Z2-7]{20}", compact):
            raise LanError("Enter the pairing code displayed on the Main Server.")
        try:
            connection, pin = _connect(host, self.port, compact[:PIN_LENGTH])
        except OSError as error:
            raise LanError(DISCONNECTED) from error
        status, reply = _post(connection, "/pair", {"code": compact[PIN_LENGTH:]})
        if status != 200:
            raise LanError(reply.get("error", "Could not pair with the Main Server."))
        with self._lock:
            self._save_peer({"host": host, "pin": pin, "token": reply["token"], "name": reply["name"]})
            return {"name": self.name, "host": self.host}

    def _revoke(self):
        self._peer = None
        with suppress(OSError):
            self._state.unlink(missing_ok=True)

    def update_address(self, host):
        """Repair the address of the paired server without creating a new session."""
        if self._local:
            raise LanError("Change the server address on the Client Computer.")
        host = _check_host(host)
        with self._lock:
            if not self._peer:
                raise PairingRequired("Pair this computer with the Main Server first.")
            try:
                connection, _ = _connect(host, self.port, self._peer["pin"])
            except LanError as error:
                raise LanError("This address belongs to a different server. Check the IP on your paired Main Server.") from error
            except OSError as error:
                raise LanError(DISCONNECTED) from error
            # A read-only probe proves the saved device token is still accepted.
            # Never send a session or replay a pending write to test a new IP.
            connection.sock.settimeout(4)
            status, reply = _post(connection, "/rpc", {
                "request": {"op": "licenseStatus"}, "session": "",
            }, self._peer["token"])
            if status == 403:
                self._revoke()
                raise PairingRequired("Pair this computer with the Main Server again.")
            if status != 200 or not isinstance(reply, list) or len(reply) != 3 or reply[1] != 200:
                raise LanError(DISCONNECTED)
            self._save_peer(dict(self._peer, host=host))

    def _open(self):
        if self._local:
            # The service rotates this ACL-protected credential at startup.
            self._peer = self._read_peer()
        if not self._peer:
            raise LanError("Pair this computer with the Main Server.")
        pin = self._peer["pin"]
        try:
            return _connect(self.host, self.port, pin, timeout=2 if self._local else 1.25)[0], self.host
        except (OSError, LanError):
            if self._local:
                raise
        # A router can assign a different address when the laptop returns.
        for candidate in self.discover(matching_pin=pin):
            host = candidate["host"]
            if host == self.host:
                continue
            try:
                connection, _ = _connect(host, self.port, pin)
            except (OSError, LanError):
                continue
            return connection, host
        raise LanError(DISCONNECTED)

    def request(self, payload, token):
        try:
            with self._lock:
                connection, host = self._open()
                peer = self._peer
        except (OSError, KeyError, json.JSONDecodeError) as error:
            raise LanError(DISCONNECTED) from error
        # Re-discovery only occurs before sending. Leave retries of committed
        # writes to the desktop's existing idempotent request keys.
        status, reply = _post(connection, "/rpc", {"request": payload, "session": token or ""}, peer["token"])
        if not self._local and (status == 403 or host != peer["host"]):
            with self._lock:
                if self._peer is peer:
                    if status == 403:
                        self._revoke()
                    elif status == 200:
                        # Never report a committed voucher as failed because
                        # the local address cache could not be updated.
                        with suppress(LanError):
                            self._save_peer(dict(peer, host=host))
        if status != 200:
            raise LanError(reply.get("error", DISCONNECTED))
        result, code, cookie = reply
        return result, code, cookie

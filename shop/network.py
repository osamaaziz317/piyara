"""Keep the browser on loopback. Send only authenticated desktop requests over LAN."""

import json
import secrets
import threading
from collections import OrderedDict

import psycopg

from .backups import save_current_backup
from .desktop_api import licensed_request
from .lan import PORT, LanClient, LanError, LanServer, PairingRequired
from .licensing import protect_windows
from .mdns import lan_addresses


def installed_role(directory):
    # Editions predating the role selector only supported local books.
    try:
        role = (directory / "role.txt").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return "standalone"
    if role not in ("standalone", "server", "client"):
        raise ValueError("Invalid FM Solutions computer type. Run Setup again.")
    return role


class SharedBooks:
    def __init__(self, directory, license_client, *, host="0.0.0.0", port=PORT):
        self.license = license_client
        self.invoice_revisions = range(0)
        self.backup_root = directory / "backups"
        self._tickets = OrderedDict()
        self._lock = threading.Lock()
        self._backup_lock = threading.Lock()
        self.server = LanServer(
            directory, self.remote, local_request=self.local, host=host, port=port,
            installation_id=license_client.installation_id,
        )

    def pairing_info(self):
        return self.server.pairing_info()

    def local(self, payload, token):
        if payload.get("op") == "_transferLicense":
            return {"value": self.license.adopt_standalone(payload["state"])}, 200, None
        return self._dispatch(payload, token)

    def remote(self, payload, token):
        if payload.get("op") in ("activateLicense", "claimOwner", "pairingInfo", "restore", "_transferLicense"):
            raise PermissionError("Complete this step on the Main Server.")
        return self._dispatch(payload, token)

    def _dispatch(self, payload, token):
        op = payload["op"]
        if op == "_backupOnClose":
            return self._backup(payload["ticket"])
        if op == "licenseStatus" and "window" in payload:
            self.license.desktop_activity(payload["window"], payload.get("closed", False))
        result, status, cookie = licensed_request(self.license, payload, token, network=self)
        if status == 200 and op in ("bootstrap", "claimOwner", "signIn", "status"):
            value = result["value"]
            session = value.get("sessionId") or (value.get("session") or {}).get("id")
            if session:
                # The native launcher can still request its closing snapshot
                # after sign-out. This ticket never grants read access to data.
                with self._lock:
                    if session not in self._tickets:
                        self._tickets[session] = secrets.token_urlsafe(32)
                    self._tickets.move_to_end(session)
                    if len(self._tickets) > 256:
                        self._tickets.popitem(last=False)
                    result["_backupTicket"] = self._tickets[session]
        return result, status, cookie

    def _backup(self, ticket):
        with self._lock:
            session = next((key for key, value in self._tickets.items() if value == ticket), None)
            if not session:
                raise PermissionError("Sign in to the Main Server again to save a backup.")
            del self._tickets[session]
        try:
            with self._backup_lock:
                target = save_current_backup(self.backup_root)
                large = target.stat().st_size > 120 * 1024 * 1024
        except (OSError, psycopg.Error, ValueError, KeyError, TypeError, ArithmeticError):
            return {"error": "Automatic backup failed. Check disk space and the database on the Main Server."}, 503, None
        return {"value": "Backup saved on the Main Server. It exceeds the 120 MB restore limit." if large else ""}, 200, None


class DesktopLink:
    def __init__(self, role, directory, *, port=PORT):
        self.role = role
        self.client = (LanClient.local(directory, port=port) if role == "server"
                       else LanClient(directory, port=port))
        self._ticket = None
        self._window = secrets.token_urlsafe(24)
        self._reported = False

    def close(self):
        try:
            if self._reported:
                self._reported = False
                self.client.request({"op": "licenseStatus", "window": self._window, "closed": True}, "")
        except (LanError, OSError):
            pass
        finally:
            self.client.close()

    def transfer_license(self, previous):
        # Only the installed desktop and the local Windows service participate.
        # The service checks its own key, installation UUID and saved decision.
        if self.role != "server":
            return
        try:
            state = json.loads(protect_windows(previous.read_bytes(), decrypt=True))
            if isinstance(state, dict) and state.get("decision"):
                self.client.request({"op": "_transferLicense", "state": state}, "")
        except (OSError, ValueError):
            pass

    def status(self):
        connected = False
        if self.client.paired:
            try:
                _, status, _ = self.client.request({"op": "licenseStatus"}, "")
                connected = status == 200
            except LanError:
                pass
        return self._connection_info(connected)

    def _connection_info(self, connected):
        info = {"paired": self.client.paired, "connected": connected,
                "serverName": self.client.name, "host": self.client.host}
        if self.role == "server":
            info["addresses"] = lan_addresses()
        return info

    def request(self, payload, token):
        op = payload["op"]
        if not isinstance(op, str) or op.startswith("_"):
            raise PermissionError("Unknown desktop operation.")
        if op == "networkStatus":
            return {"value": self.status()}, 200, None
        if op in ("discoverServers", "pairServer", "updateServerAddress"):
            if self.role != "client":
                raise PermissionError("Use a Client Computer to connect to a Main Server.")
            try:
                if op == "discoverServers":
                    return {"value": self.client.discover()}, 200, None
                if op == "updateServerAddress":
                    self.client.update_address(payload.get("host"))
                    return {"value": self._connection_info(True)}, 200, None
                self.client.pair(payload["host"], payload["code"])
                self._ticket = None
                return {"value": self.status()}, 200, ""
            except PairingRequired as error:
                return {"error": str(error)}, 409, None
            except (LanError, OSError) as error:
                return {"error": str(error)}, 400, None
        if op == "licenseStatus":
            # Only the native desktop can report its lifetime. Connection probes have no window.
            payload = {"op": op, "window": self._window}
        try:
            result, status, cookie = self.client.request(payload, token)
        except LanError as error:
            return {"error": str(error)}, 502, None
        if op == "licenseStatus" and status == 200:
            self._reported = True
        if "_backupTicket" in result:
            self._ticket = result.pop("_backupTicket")
        return result, status, cookie

    def backup(self):
        if not self._ticket:
            return ""
        try:
            result, status, _ = self.client.request({"op": "_backupOnClose", "ticket": self._ticket}, "")
            if status == 200:
                return result["value"]
        except LanError:
            pass
        return ("Could not confirm the automatic backup on the Main Server. "
                "Check the connection and save a backup from Setup on the Main Server.")

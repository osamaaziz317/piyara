"""FM Solutions desktop activation and signed access decisions."""

import base64
import ctypes
import json
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager, suppress
from ctypes import wintypes
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


OFFLINE_SECONDS = 7 * 24 * 60 * 60
LEGACY_OFFLINE_SECONDS = 24 * 60 * 60
POLL_SECONDS = 30
WINDOW_TIMEOUT = 90
REQUEST_TIMEOUT = 4
MAX_RESPONSE = 8192
URLSAFE = re.compile(r"[A-Za-z0-9_-]+")


class LicenseError(ValueError):
    """A license operation failed and can be reported to the desktop."""


class CredentialRejected(LicenseError):
    """The portal no longer recognizes the activated installation."""


def decode_urlsafe(value):
    if not isinstance(value, str) or not URLSAFE.fullmatch(value):
        raise ValueError("Invalid base64url value")
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def portal_origin(value, allow_insecure_loopback):
    try:
        if (not isinstance(value, str) or len(value) > 2048 or not value.isascii()
                or any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value):
            raise ValueError()
        url = urlsplit(value)
        loopback = allow_insecure_loopback and url.scheme == "http" and url.hostname in ("127.0.0.1", "::1")
        if (url.scheme != "https" and not loopback or not url.hostname or url.username is not None
                or url.path not in ("", "/") or url.query or url.fragment
                or url.port == 0 or "?" in value or "#" in value or url.netloc.endswith(":")
                or not re.fullmatch(r"[a-zA-Z0-9.:-]+", url.hostname)):
            raise ValueError()
    except ValueError as error:
        raise LicenseError("The license portal address must be an HTTPS origin.") from error
    authority = url.netloc.lower()
    if url.scheme == "https" and url.port == 443:
        authority = authority.rsplit(":", 1)[0]
    return f"{url.scheme}://{authority}"


def activation_origin(value, allow_insecure_loopback):
    if isinstance(value, str):
        value = value.strip().removesuffix("/").removesuffix("/login")
    return portal_origin(value, allow_insecure_loopback)


def verification_key(value):
    try:
        return Ed25519PublicKey.from_public_bytes(value if isinstance(value, bytes) else decode_urlsafe(value))
    except (ValueError, TypeError) as error:
        raise LicenseError("The license portal verification key is invalid.") from error


def read_license_config(path, *, allow_insecure_loopback=False):
    try:
        settings = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LicenseError("The license portal configuration could not be read.") from error
    if (not isinstance(settings, dict) or settings.keys() not in ({"public_key"}, {"portal_url", "public_key"})
            or not isinstance(settings["public_key"], str)):
        raise LicenseError("The license configuration requires a public key and can include a portal address.")
    if "portal_url" in settings:
        settings["portal_url"] = portal_origin(settings["portal_url"], allow_insecure_loopback)
    verification_key(settings["public_key"])
    return settings


@dataclass(frozen=True)
class Decision:
    encoded: str
    enabled: bool
    version: int
    issued_at: int
    expires_at: int | None

    @classmethod
    def verify(cls, encoded, key, installation_id):
        try:
            if not isinstance(encoded, str) or len(encoded) > MAX_RESPONSE:
                raise ValueError()
            body, signature = map(decode_urlsafe, encoded.split("."))
            key.verify(signature, body)
            claims = json.loads(body)
            enabled, version, issued, expires = (
                claims["enabled"], claims["version"], claims["issued_at"], claims["expires_at"]
            )
            if (claims["installation_id"] != installation_id or type(enabled) is not bool
                    or type(version) is not int or version < 1 or type(issued) is not int or issued < 0):
                raise ValueError()
            # Honor previously signed one-day grants until their original expiry.
            if enabled and (type(expires) is not int or expires - issued not in (LEGACY_OFFLINE_SECONDS, OFFLINE_SECONDS)):
                raise ValueError()
            if not enabled and expires is not None:
                raise ValueError()
            return cls(encoded, enabled, version, issued, expires)
        except (InvalidSignature, KeyError, TypeError, ValueError) as error:
            raise LicenseError("The portal returned an invalid access decision.") from error


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        return None


class DataBlob(ctypes.Structure):
    _fields_ = (("length", wintypes.DWORD), ("data", ctypes.c_void_p))


def protect_windows(data, *, decrypt=False):
    if os.name != "nt":
        return data

    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel.LocalFree.restype = ctypes.c_void_p
    process = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    process.argtypes = (ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob))
    process.restype = wintypes.BOOL

    source = ctypes.create_string_buffer(data)
    protected = DataBlob()
    if not process(ctypes.byref(DataBlob(len(data), ctypes.addressof(source))),
                   None, None, None, None, 1, ctypes.byref(protected)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(protected.data, protected.length)
    finally:
        kernel.LocalFree(protected.data)


class LicenseClient:
    def __init__(self, portal_url, public_key, installation_id, state_path, *, on_lock=None,
                 allow_insecure_loopback=False, allow_portal_selection=False, background_service=False,
                 clock=time.time, monotonic=time.monotonic, transport=None):
        self.origin = (None if portal_url is None and allow_portal_selection
                       else portal_origin(portal_url, allow_insecure_loopback))
        self._allow_portal_selection = allow_portal_selection
        self._allow_insecure_loopback = allow_insecure_loopback
        self._pending_activation = None
        self.key = verification_key(public_key)
        self.installation_id = str(UUID(str(installation_id)))
        self.state_path = Path(state_path)
        self.on_lock = on_lock
        self._clock = clock
        self._monotonic = monotonic
        self._binding = [self.origin, self.key.public_bytes_raw().hex(), self.installation_id]
        self._opener = build_opener(NoRedirects())
        self._request = transport or self._post
        self._lock = threading.RLock()
        self._network_lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._first_check = threading.Event()
        self._worker = None
        self._decision = None
        self._device_token = None
        self._username = None
        # The LAN service outlives the desktops and may serve multiple laptops.
        self._windows = {} if background_service else None
        self._last_window_closed = False
        self._online = False
        self._storage_error = False
        self._wipe_pending = on_lock is not None
        self._was_enabled = False
        self._wipe_retry_at = 0
        self._time_mark = monotonic()
        self._time_floor = clock()
        self._saved_time = 0
        self._clock_unverified = False
        self._can_transfer = True
        self._load()

    def _load(self):
        try:
            state = json.loads(protect_windows(self.state_path.read_bytes(), decrypt=True))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self._can_transfer = False
            return
        self._can_transfer = isinstance(state, dict) and state.get("can_transfer") is True
        self._read_state(state)

    def _read_state(self, state, *, transfer=False):
        try:
            binding = state["binding"]
            if not isinstance(binding, list) or len(binding) != 3 or binding[1:] != self._binding[1:]:
                return
            saved_origin = portal_origin(binding[0], self._allow_insecure_loopback)
            if not self._allow_portal_selection and saved_origin != self.origin:
                return
            token = state["device_token"]
            encoded = state["decision"]
            checkpoint = state["time_floor"]
            pending = state["wipe_pending"]
            if (token is not None and (len(token) != 43 or len(decode_urlsafe(token)) != 32)
                    or type(checkpoint) is not int or checkpoint < 0 or type(pending) is not bool
                    or encoded is not None and token is None):
                return
            decision = Decision.verify(encoded, self.key, self.installation_id) if encoded is not None else None
            if transfer and decision is None:
                return
            retry = state.get("pending_activation")
            if retry is not None and (not isinstance(retry, list) or len(retry) != 2
                                      or portal_origin(retry[0], self._allow_insecure_loopback) != retry[0]
                                      or len(decode_urlsafe(retry[1])) != 32):
                return
        except (OSError, ValueError, TypeError, KeyError):
            return
        self.origin = self._binding[0] = saved_origin
        self._pending_activation = retry
        self._decision = decision
        self._device_token = token
        self._wipe_pending = pending and self.on_lock is not None
        self._was_enabled = bool(decision and decision.enabled)
        self._saved_time = checkpoint
        self._clock_unverified = self._time_floor < checkpoint - 5
        self._time_floor = max(self._time_floor, checkpoint, decision.issued_at if decision else 0)

    def adopt_standalone(self, state):
        """Revalidate a previous user's signed grant once, before first service activation."""
        with self._network_lock, self._lock:
            if not self._can_transfer or self._decision or self._device_token or self._stop.is_set():
                return False
            self._read_state(state, transfer=True)
            if not self._decision:
                return False
            self._can_transfer = False
            self._status(save=True)
            self._wake.set()
            return not self._storage_error

    def _save(self):
        data = {
            "binding": self._binding,
            "device_token": self._device_token,
            "decision": self._decision.encoded if self._decision else None,
            "time_floor": int(self._time_floor),
            "wipe_pending": self._wipe_pending,
            "can_transfer": self._can_transfer,
            "pending_activation": self._pending_activation,
        }
        temporary = None
        try:
            self.state_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".license-", dir=self.state_path.parent)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(protect_windows(json.dumps(data, separators=(",", ":")).encode("utf-8")))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_path)
        except OSError:
            self._storage_error = True
            return False
        finally:
            if temporary is not None:
                with suppress(OSError):
                    Path(temporary).unlink(missing_ok=True)
        self._saved_time = data["time_floor"]
        self._storage_error = False
        return True

    def _now(self):
        stamp = self._monotonic()
        self._time_floor = max(self._clock(), self._time_floor + max(0, stamp - self._time_mark))
        self._time_mark = stamp
        return self._time_floor

    def _status(self, *, save=False):
        if self._stop.is_set():
            return {"state": "verification_required", "expires_at": None, "offline": True}
        now = self._now()
        decision = self._decision
        expires = decision.expires_at if decision else None
        if decision is None:
            state = "activation_required"
        elif not decision.enabled:
            state = "disabled"
        elif self._clock_unverified or now >= expires:
            state = "verification_required"
        else:
            state = "enabled"

        if state != "enabled" and self._was_enabled:
            self._was_enabled = False
            self._username = None
            self._wipe_pending = self.on_lock is not None
            save = True
        if save or ((decision and decision.enabled or self._storage_error) and now - self._saved_time >= POLL_SECONDS):
            self._save()
        if self._wipe_pending and self._time_mark >= self._wipe_retry_at:
            try:
                self.on_lock()
            except Exception:
                self._wipe_retry_at = self._time_mark + 5
            else:
                self._wipe_pending = False
                self._save()

        if state == "enabled" and (self._wipe_pending or self._storage_error):
            state = "verification_required"
        self._was_enabled = state == "enabled"
        status = {"state": state, "expires_at": expires, "offline": not self._online}
        can_move = (self._allow_portal_selection and state == "verification_required"
                    and expires is not None and now >= expires)
        if self.origin and (state == "activation_required" or can_move):
            status["portal_url"] = self._pending_activation[0] if self._pending_activation else self.origin
        return status

    def status(self):
        with self._lock:
            return self._status()

    @contextmanager
    def access(self):
        with self._lock:
            yield self._status()

    def set_username(self, username):
        with self._lock:
            if self._username != username:
                self._username = username
                if self._windows is None:
                    self._wake.set()

    def _desktop_open(self):
        if self._windows is None:
            return True
        cutoff = self._monotonic() - WINDOW_TIMEOUT
        for window, seen in list(self._windows.items()):
            if seen <= cutoff:
                del self._windows[window]
        if self._windows:
            return True
        self._username = None
        # A lost connection does not prove that a desktop was closed.
        return False if self._last_window_closed else None

    def desktop_activity(self, window, closed):
        if (self._windows is None or not isinstance(window, str) or len(window) != 32
                or not URLSAFE.fullmatch(window) or type(closed) is not bool):
            return
        with self._lock:
            before = self._desktop_open()
            if closed:
                if window not in self._windows:
                    return
                del self._windows[window]
                self._last_window_closed = not self._windows
            elif window in self._windows or len(self._windows) < 256:
                self._windows[window] = self._monotonic()
                self._last_window_closed = False
            if before != self._desktop_open():
                self._wake.set()

    def _post(self, path, payload, token=None, *, origin=None):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request((origin or self.origin) + path, json.dumps(payload).encode("utf-8"), headers, method="POST")
        timeout = 1.5 if payload.get("desktop_open") is False else REQUEST_TIMEOUT
        try:
            with self._opener.open(request, timeout=timeout) as response:
                body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise ValueError()
            return json.loads(body)
        except HTTPError as error:
            error.close()
            if path == "/api/v1/identity":
                raise LicenseError("This address does not support FM portal verification.") from error
            if token and error.code == 401:
                raise CredentialRejected("The portal requires this installation to be activated again.") from error
            if not token and error.code in (400, 401, 403, 409, 410, 422):
                raise LicenseError("The portal could not accept this activation code.") from error
            raise LicenseError("The license portal is temporarily unavailable.") from error
        except (OSError, HTTPException, ValueError) as error:
            raise LicenseError("The license portal could not be reached or returned an invalid response.") from error

    def _apply(self, reply, *, new_binding=None):
        decision = Decision.verify(
            reply.get("decision") if isinstance(reply, dict) else None, self.key, self.installation_id
        )
        previous = self._decision if new_binding is None else None
        if previous and (
            decision.version < previous.version or
            decision.version == previous.version and
            (decision.enabled != previous.enabled or decision.issued_at < previous.issued_at)
        ):
            raise LicenseError("The portal returned an older access decision.")

        now = self._now()
        fresh = previous is None or decision.version > previous.version or decision.issued_at > previous.issued_at
        verified_time = max(self._clock() if fresh else now, decision.issued_at)
        if decision.enabled and verified_time >= decision.expires_at:
            raise LicenseError("The portal returned an expired access decision. Check the computer clock.")
        self._status()
        if new_binding is not None:
            self.origin = self._binding[0] = new_binding[0]
            self._device_token = new_binding[1]
            self._pending_activation = None
        self._time_floor = verified_time
        self._clock_unverified = False
        self._decision = decision
        self._online = True
        return self._status(save=decision != previous)

    def _verify_portal(self, origin):
        challenge = secrets.token_urlsafe(32)
        reply = self._request("/api/v1/identity", {"challenge": challenge}, origin=origin)
        message = b"FM Solutions portal v1\0" + origin.encode() + b"\0" + challenge.encode("ascii")
        try:
            self.key.verify(decode_urlsafe(reply["proof"]), message)
        except (InvalidSignature, ValueError, TypeError, KeyError) as error:
            raise LicenseError("This portal does not match your FM verification key. Contact your provider.") from error

    def activate(self, code, *, portal_url=None):
        if not isinstance(code, str) or not 1 <= len(code.strip()) <= 128:
            raise LicenseError("Enter the activation code from your software provider.")
        with self._network_lock:
            with self._lock:
                if self._stop.is_set():
                    raise LicenseError("FM Solutions is closing.")
                origin = self.origin if portal_url is None else activation_origin(
                    portal_url, self._allow_insecure_loopback
                )
                if origin is None:
                    raise LicenseError("Enter the developer portal address.")
                if not self._allow_portal_selection and origin != self.origin:
                    raise LicenseError("Enter the configured developer portal address.")
                if self._decision is not None:
                    status = self._status()
                    if "portal_url" not in status:
                        return status
                    if origin == self.origin:
                        raise LicenseError("Reconnect to the current portal or enter the new portal URL.")
            if self._allow_portal_selection:
                self._verify_portal(origin)
            with self._lock:
                if self._stop.is_set():
                    raise LicenseError("FM Solutions is closing.")
                if origin == self.origin and self._device_token:
                    token = self._device_token
                elif self._pending_activation and self._pending_activation[0] == origin:
                    token = self._pending_activation[1]
                else:
                    token = secrets.token_urlsafe(32)
                # Persist retries before sending the code. Keep the old binding until a signed reply arrives.
                if self.origin is None:
                    self.origin = self._binding[0] = origin
                self._can_transfer = False
                self._pending_activation = [origin, token]
                if not self._save():
                    raise LicenseError("The activation credential could not be saved on this computer.")
            destination = {"origin": origin} if origin != self.origin else {}
            reply = self._request("/api/v1/activate", {
                "installation_id": self.installation_id, "device_token": token, "code": code.strip(),
            }, **destination)
            with self._lock:
                if self._stop.is_set():
                    raise LicenseError("FM Solutions is closing.")
                status = self._apply(reply, new_binding=[origin, token])
            self._wake.set()
            return status

    def _acknowledgement(self, state):
        if self._decision is None or self._storage_error or state == "verification_required":
            return None, None
        return self._decision.version, self._decision.enabled

    def _heartbeat(self):
        with self._network_lock:
            with self._lock:
                if self._stop.is_set():
                    return False
                state = self._status()["state"]
                token = self._device_token
                if not token or self._decision is None:
                    return False
                version, enabled = self._acknowledgement(state)
                desktop_open = self._desktop_open()
                presence = "locked" if state != "enabled" else "signed_in" if self._username else "login"
                payload = {
                    "installation_id": self.installation_id, "username": self._username,
                    "app_state": presence, "applied_version": version, "applied_enabled": enabled,
                    "desktop_open": desktop_open,
                }
            try:
                reply = self._request("/api/v1/heartbeat", payload, token)
                with self._lock:
                    if self._stop.is_set():
                        return False
                    state = self._apply(reply)["state"]
                    return self._acknowledgement(state) != (version, enabled)
            except CredentialRejected:
                with self._lock:
                    if self._stop.is_set():
                        return False
                    self._online = False
                    self._device_token = None
                    self._decision = None
                    self._status(save=True)
            except LicenseError:
                with self._lock:
                    self._online = False
            return False

    def _poll(self):
        while not self._stop.is_set():
            self._wake.clear()
            changed = self._heartbeat()
            self._first_check.set()
            if changed and not self._stop.is_set():
                self._heartbeat()
            self._wake.wait(POLL_SECONDS)

    def start(self, wait_for_check=True):
        if self._worker is None:
            self._worker = threading.Thread(target=self._poll, name="license-heartbeat", daemon=True)
            self._worker.start()
        if wait_for_check:
            self._first_check.wait(REQUEST_TIMEOUT + 1)

    def stop(self):
        with self._lock:
            if self._stop.is_set():
                return
            self._stop.set()
            token = self._device_token if self._decision is not None and self._windows is None else None
        self._wake.set()
        # Do not race an in-flight heartbeat or block shutdown on an unreachable portal.
        if token and self._network_lock.acquire(timeout=1.0):
            try:
                with suppress(LicenseError):
                    self._request("/api/v1/heartbeat", {
                        "installation_id": self.installation_id, "app_state": "login", "desktop_open": False,
                    }, token)
            finally:
                self._network_lock.release()

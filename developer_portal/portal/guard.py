"""Developer authentication. Operations that change files run under LocalFile's lock."""

import hmac
import json
import re
import secrets
from time import time

import pyotp
import segno
from pyotp.exceptions import OTPVerificationError

from .security import digest
from .storage import StorageError, replace_private


class AttemptLimit:
    """Reserve before password verification, including concurrent requests on other workers."""

    def __init__(self, state_path):
        self.path = state_path.with_name(state_path.name + ".attempts.json")

    def _read(self):
        try:
            return json.loads(self.path.read_bytes())
        except FileNotFoundError:
            return {}
        except ValueError:
            raise StorageError("Invalid sign-in attempt file.") from None

    def reserve(self, scope):
        buckets = self._read()
        now = int(time())
        events = [t for t in buckets.get(scope, []) if t > now - 300]
        wait = 0
        for count, seconds in ((5, 60), (12, 300)):
            if len(events) >= count:
                wait = max(wait, events[-count] + seconds - now)
        if wait:
            return wait
        buckets[scope] = events + [now]
        replace_private(self.path, json.dumps(buckets).encode())
        return 0

    def clear(self, scope):
        buckets = self._read()
        if buckets.pop(scope, None):
            replace_private(self.path, json.dumps(buckets).encode())


def account(username, credentials):
    identity = username + ":" + credentials["password_hash"]
    if "generation" in credentials:
        identity += ":" + credentials["generation"]
    return digest(identity)


def begin(credentials, token, username):
    secret = pyotp.random_base32()
    codes = [secrets.token_hex(8).upper() for _ in range(6)]
    credentials["pending"] = {
        "session": digest(token), "expires": int(time()) + 600,
        "secret": secret, "recovery": [digest(code) for code in codes],
    }
    # No external QR service. Only the authenticated browser receives the setup key.
    uri = pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="FM Solutions")
    qr = segno.make(uri, micro=False)
    path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(qr.matrix_iter())
                   for x, dark in enumerate(row) if dark)
    return {"key": secret, "codes": codes, "size": qr.symbol_size()[0], "path": path}


def verify(factor, code):
    value = code.strip().upper()
    if re.fullmatch(r"[0-9]{6}", value):
        try:
            step = pyotp.TOTP(factor["secret"]).verify_and_get_timecode(value, valid_window=1)
        except OTPVerificationError:
            return False
        if step <= factor["last"]:
            return False
        factor["last"] = step
        return True
    if re.fullmatch(r"[A-F0-9]{16}", value):
        candidate = digest(value)
        for saved in factor["recovery"]:
            if hmac.compare_digest(saved, candidate):
                factor["recovery"].remove(saved)
                return True
    return False


def enable(credentials, token, code):
    setup = credentials.get("pending")
    if not setup or setup["session"] != digest(token) or setup["expires"] <= time():
        return False
    factor = {"secret": setup["secret"], "last": -1, "recovery": setup["recovery"]}
    if not re.fullmatch(r"[0-9]{6}", code) or not verify(factor, code):
        return False
    del credentials["pending"]
    credentials["factor"] = factor
    credentials["generation"] = secrets.token_hex(16)
    return True

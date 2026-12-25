"""Password, device credential and access-decision helpers."""

import base64
import hashlib
import hmac
import json
import secrets
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

OFFLINE_SECONDS = 7 * 24 * 60 * 60
PASSWORD_ROUNDS = 600_000


def encode(value):
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def decode(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def signing_key(value):
    return Ed25519PrivateKey.from_private_bytes(decode(value))


def digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def password_hash(password):
    salt = secrets.token_hex(16)
    value = derive_password(password, salt)
    return "$".join((salt, value))


def derive_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PASSWORD_ROUNDS
    ).hex()


def check_password(password, encoded):
    # Make failed sign-ins for unknown usernames do the same password work.
    salt, value = encoded.split("$", 1) if encoded else ("0" * 32, "0" * 64)
    valid = hmac.compare_digest(derive_password(password, salt), value)
    return bool(encoded) and valid


def issue_decision(key, installation_id, enabled, version):
    now = int(time.time())
    payload = {
        "installation_id": str(installation_id),
        "enabled": enabled,
        "version": version,
        "issued_at": now,
        "expires_at": now + OFFLINE_SECONDS if enabled else None,
    }
    content = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return f"{encode(content)}.{encode(key.sign(content))}"

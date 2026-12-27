"""Owner-only preparation and offline recovery of the portal signing identity."""

import argparse
import getpass
import json
import os
import secrets
import stat
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import security

FILENAME = "FM-signing-key.fmkey"
HEADER = b"FM Solutions signing key backup v1\x00"
MAX_SIZE = 4096


class RecoveryError(ValueError):
    """A safe diagnostic that never includes uploaded bytes or credentials."""


def public_id(key):
    return security.encode(key.public_key().public_bytes_raw())


def recipient_padding():
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=HEADER)


def create_backup(key, *, recipient=None):
    """Use a fresh, high-entropy password independent of the developer account."""
    password = secrets.token_urlsafe(32)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password.encode("ascii")),
    )
    document = {
        "format": "fm-signing-key-v1",
        "public_key": public_id(key),
        "encrypted_key": pem.decode("ascii"),
    }
    if recipient is not None:
        if not isinstance(recipient, rsa.RSAPublicKey) or recipient.key_size != 3072:
            raise RecoveryError("An RSA-3072 public recipient key is required.")
        document["sealed_password"] = security.encode(recipient.encrypt(password.encode("ascii"), recipient_padding()))
    document["signature"] = security.encode(key.sign(HEADER + encode_backup(document)))
    return encode_backup(document), password


def encode_backup(document):
    return (json.dumps(document, sort_keys=True, indent=2) + "\n").encode("ascii")


def read_small_file(path):
    if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
        raise RecoveryError("Expected a regular backup or configuration file.")
    with path.open("rb") as stream:
        data = stream.read(MAX_SIZE + 1)
    if not data or len(data) > MAX_SIZE:
        raise RecoveryError("Unexpected file size.")
    return data


def verified_pem(data, expected_public_key):
    # Only the exact signed document is downloadable. Never pass through extra fields.
    try:
        if not 0 < len(data) <= MAX_SIZE:
            raise ValueError
        record = json.loads(data)
        required = {"format", "public_key", "encrypted_key", "signature"}
        if (not isinstance(record, dict) or set(record) - {"sealed_password"} != required
                or record["format"] != "fm-signing-key-v1" or record["public_key"] != expected_public_key
                or data != encode_backup(record)):
            raise ValueError
        pem = record["encrypted_key"].encode("ascii")
        if not (pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----\n")
                and pem.endswith(b"-----END ENCRYPTED PRIVATE KEY-----\n")):
            raise ValueError
        if "sealed_password" in record and len(security.decode(record["sealed_password"])) != 384:
            raise ValueError
        encoded = record.pop("signature")
        signature = security.decode(encoded)
        if security.encode(signature) != encoded:
            raise ValueError
        verifier = Ed25519PublicKey.from_public_bytes(security.decode(expected_public_key))
        verifier.verify(signature, HEADER + encode_backup(record))
        return pem
    except (ValueError, TypeError, AttributeError, RecursionError, InvalidSignature):
        raise RecoveryError("The backup is damaged or belongs to a different portal.") from None


def unlock(data, password, expected_public_key):
    pem = verified_pem(data, expected_public_key)
    try:
        key = serialization.load_pem_private_key(pem, password=password.encode("utf-8"))
        if not isinstance(key, Ed25519PrivateKey) or public_id(key) != expected_public_key:
            raise ValueError
        return key
    except (TypeError, ValueError, UnsupportedAlgorithm):
        raise RecoveryError("Incorrect recovery password or invalid encrypted key.") from None


def published_backup(directory, expected_public_key):
    """A dashboard request can only retrieve an existing, owner-prepared backup."""
    if directory is None:
        return None
    try:
        data = read_small_file(directory / FILENAME)
        verified_pem(data, expected_public_key)
        return data
    except (OSError, RecoveryError):
        return None


def write_new(path, content):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def prepare(private, password_path):
    if (private / FILENAME).exists():
        raise RecoveryError("A backup already exists. Use the existing file and its password.")
    if any(password_path.resolve().is_relative_to(root.resolve())
           for root in (private.parent, Path(__file__).resolve().parents[1] / "static")):
        raise RecoveryError("Save the password outside the portal data and static folders.")
    key = security.signing_key(json.loads(read_small_file(private / "server.json"))["signing_key"])
    data, password = create_backup(key)
    unlock(data, password, public_id(key))
    write_new(password_path, (password + "\n").encode("ascii"))
    write_new(private / FILENAME, data)


def prepare_for_recipient(private, key, recipient_path):
    """One-time delivery on a managed host. Only public settings go into the image."""
    if (private / FILENAME).exists() or not recipient_path.is_file():
        return
    settings = json.loads(read_small_file(recipient_path))
    if settings["public_key"] != public_id(key):
        raise RecoveryError("The recipient setup is for a different installation.")
    recipient = serialization.load_pem_public_key(settings["recipient"].encode("ascii"))
    data, password = create_backup(key, recipient=recipient)
    unlock(data, password, public_id(key))
    write_new(private / FILENAME, data)


def receive_password(data, expected_public_key, recipient_key):
    """Run on the owner's PC only. Authenticate the delivery before opening it."""
    verified_pem(data, expected_public_key)
    try:
        sealed = security.decode(json.loads(data)["sealed_password"])
        password = recipient_key.decrypt(sealed, recipient_padding()).decode("ascii")
    except (ValueError, KeyError, TypeError):
        raise RecoveryError("The file does not match this recovery recipient.") from None
    unlock(data, password, expected_public_key)
    return password


def restore(directory, origin, data, password, expected_public_key):
    from .app import configured_origin
    from .server import provision

    key = unlock(data, password, expected_public_key)
    origin = configured_origin(origin)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if directory.is_symlink() or any(directory.iterdir()):
        raise RecoveryError("Choose an empty data directory on the new host.")
    provision(directory, origin, recovered_key=key, recovery_backup=data)


def main():
    parser = argparse.ArgumentParser(prog="python -m portal.recovery")
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("prepare", help="Create the one-time encrypted download on a private volume")
    create.add_argument("--data", type=Path, required=True)
    create.add_argument("--password-file", type=Path, required=True)
    for action in ("verify", "restore"):
        command = commands.add_parser(action)
        command.add_argument("backup", type=Path)
        command.add_argument("--config", type=Path, required=True, help="Trusted original fm-license.json")
        if action == "restore":
            command.add_argument("--data", type=Path, required=True)
            command.add_argument("--origin", required=True)
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            prepare(args.data / "private", args.password_file)
            print("Backup prepared. Keep the password file separate from the encrypted download.")
            return
        trusted_key = json.loads(read_small_file(args.config))["public_key"]
        data = read_small_file(args.backup)
        verified_pem(data, trusted_key)
        password = getpass.getpass("Recovery password: ")
        if args.action == "verify":
            unlock(data, password, trusted_key)
            print("Backup matches the original desktop verification key.")
        else:
            restore(args.data, args.origin, data, password, trusted_key)
            print("Signing identity restored. Save the new private/developer-login.txt before signing in.")
            print("Restore the separate client backup from the dashboard.")
    except RecoveryError as error:
        parser.exit(1, f"{error}\n")
    except (KeyError, OSError, ValueError, TypeError, RuntimeError, EOFError, AttributeError):
        parser.exit(1, "Check the files, permissions and portal settings. Existing files cannot be overwritten.\n")


if __name__ == "__main__":
    main()

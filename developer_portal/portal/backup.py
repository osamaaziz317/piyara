"""Portable snapshots of client licenses. The destination owns its account and keys."""

import json
import re
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from . import security
from .store import Event, License, now


MAX_BYTES = 5 * 1024 * 1024
HASH = re.compile(r"[0-9a-f]{64}")
HEADER = b"FM Solutions client backup v1\x00"


class BackupError(ValueError):
    """Safe to display to the signed-in developer."""


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def unique_fields(pairs):
    values = dict(pairs)
    if len(pairs) != len(values):
        raise ValueError("Duplicate JSON field")
    return values


class ClientBackup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    format: Literal["fm-client-licenses-v1"]
    created_at: AwareDatetime
    portal_url: str
    public_key: str
    licenses: list[License]
    access_audit: list[Event]

    @model_validator(mode="after")
    def validate_clients(self):
        ids, codes, devices, credentials = set(), set(), set(), set()
        for row in self.licenses:
            device, credential = row["installation_id"], row["device_hash"]
            if (
                row["id"] in ids or row["deleted_at"] is not None
                or not row["label"].strip() or len(row["label"]) > 100
                or len(row["username"] or "") > 80
                or not HASH.fullmatch(row["activation_hash"]) or row["activation_hash"] in codes
                or (device is None) != (credential is None)
                or (device is not None and (
                    device in devices or credential in credentials or not HASH.fullmatch(credential)
                ))
            ):
                raise ValueError("Invalid license")
            ids.add(row["id"])
            codes.add(row["activation_hash"])
            devices.add(device)
            credentials.add(credential)
        if any(event["license_id"] not in ids or event["action"] == "deleted" for event in self.access_audit):
            raise ValueError("Invalid license history")
        return self

    @classmethod
    def capture(cls, state, origin, public_key):
        licenses = [row for row in state.licenses.values() if row["deleted_at"] is None]
        ids = {row["id"] for row in licenses}
        return cls(
            format="fm-client-licenses-v1", created_at=now(), portal_url=origin, public_key=public_key,
            licenses=licenses,
            access_audit=[event for event in state.access_audit if event["license_id"] in ids],
        )

    def export(self, key):
        data = self.model_dump(mode="json")
        # A distinct prefix keeps a signed backup separate from a desktop access decision.
        signature = security.encode(key.sign(HEADER + canonical(data)))
        content = canonical({"backup": data, "signature": signature})
        if len(content) > MAX_BYTES:
            raise BackupError("Backup exceeds the 5 MB transfer limit. No partial file was created.")
        return content

    @classmethod
    def load(cls, content):
        if len(content) > MAX_BYTES:
            raise BackupError("Choose a backup file of 5 MB or less.")
        try:
            envelope = json.loads(content.decode("utf-8"), object_pairs_hook=unique_fields)
            if not isinstance(envelope, dict) or set(envelope) != {"backup", "signature"}:
                raise ValueError("Unknown format")
            data = canonical(envelope["backup"])
            snapshot = cls.model_validate_json(data)
            # The operator chooses a trusted source. A new host has a different public key.
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}", snapshot.public_key):
                raise ValueError("Invalid public key")
            verifier = Ed25519PublicKey.from_public_bytes(security.decode(snapshot.public_key))
            signature = envelope["signature"]
            if not isinstance(signature, str) or len(signature) != 86:
                raise ValueError("Invalid signature")
            decoded = security.decode(signature)
            if security.encode(decoded) != signature:
                raise ValueError("Invalid signature encoding")
            verifier.verify(decoded, HEADER + data)
            return snapshot
        except (InvalidSignature, ValueError, OverflowError, RecursionError):
            raise BackupError("Invalid or damaged backup. Choose the original FM Solutions JSON file.") from None

    def restore_into(self, state):
        """Under the portal file lock, add missing IDs and never resurrect deleted clients."""
        additions = {row["id"]: row for row in self.licenses if row["id"] not in state.licenses}
        for field in ("installation_id", "device_hash", "activation_hash"):
            used = {row[field] for row in state.licenses.values() if row[field] is not None}
            if any(row[field] in used for row in additions.values()):
                raise BackupError("A device or code belongs to another license here. No clients were imported.")
        state.licenses.update(additions)
        state.access_audit.extend(event for event in self.access_audit if event["license_id"] in additions)
        return len(additions), len(self.licenses) - len(additions)

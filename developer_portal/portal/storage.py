"""Read and atomically replace a private Python dictionary, without executing it."""

import ast
import json
import os
import re
import tempfile
from pathlib import Path
from pprint import pformat

from filelock import FileLock

from .security import digest
from .store import PortalState

STATE_FILENAME = "portal_state.py"
LEGACY_FILENAME = "portal-state.txt"


class StorageError(Exception):
    """The caller must not report success if the state cannot be read or saved."""


def read_state(content, *, legacy=False):
    """Accept one literal assignment. Never import or execute the mutable data file."""
    try:
        if legacy:
            return PortalState.model_validate_json(content)
        statements = ast.parse(content.decode("utf-8")).body
        match statements:
            case [ast.Assign(targets=[ast.Name(id="PORTAL_STATE")], value=ast.Dict() as data)]:
                # Duplicate keys would silently discard records in a Python dictionary.
                for node in ast.walk(data):
                    if isinstance(node, ast.Dict):
                        keys = [k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                        if len(set(keys)) != len(node.keys):
                            raise ValueError("Invalid dictionary keys")
                values = ast.literal_eval(data)
            case _:
                raise ValueError("Expected a PORTAL_STATE dictionary")
        # Use the same strict UUID and timestamp decoding as the original JSON file.
        return PortalState.model_validate_json(json.dumps(values, allow_nan=False))
    except (SyntaxError, ValueError, TypeError, RecursionError, OverflowError):
        raise StorageError("Invalid portal state file.") from None


def encode_state(values):
    literal = pformat(values, sort_dicts=False, width=120, indent=2)
    return f"PORTAL_STATE = {literal}\n".encode("utf-8")


def apply_change(content, operation, *, legacy=False):
    state = PortalState.empty() if content is None else read_state(content, legacy=legacy)
    before = state.model_dump(mode="json")
    result = operation(state)
    after = state.model_dump(mode="json")
    return result, encode_state(after) if legacy or before != after else None


class LocalFile:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.legacy_path = None
        if self.path.name in (STATE_FILENAME, LEGACY_FILENAME):
            self.legacy_path = self.path.with_name(LEGACY_FILENAME)
            self.path = self.path.with_name(STATE_FILENAME)
        elif self.path.suffix.lower() == ".txt":
            self.legacy_path = self.path
            self.path = self.path.with_suffix(".py")

    def run(self, operation):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # Lock a stable sidecar. The data file itself is renamed on each write.
            with FileLock(str(self.path) + ".lock", timeout=8):
                legacy = False
                try:
                    content = self.path.read_bytes()
                except FileNotFoundError:
                    content = None
                    if self.legacy_path is not None:
                        try:
                            content = self.legacy_path.read_bytes()
                            legacy = True
                        except FileNotFoundError:
                            pass
                result, updated = apply_change(content, operation, legacy=legacy)
                if updated is not None:
                    replace_private(self.path, updated)
                return result
        except OSError:
            raise StorageError("Could not access the portal state file.") from None


def replace_private(path, content):
    stream = tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False
    )
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class DeveloperPassword:
    """Read and update the verifier under the same lock as portal sessions."""

    def __init__(self, state_path, initial_login, configured_hash):
        self.provisioned = initial_login is not None
        self.path = (initial_login.with_name("server.json") if self.provisioned
                     else state_path.with_name(state_path.name + ".password.json"))
        self.configured_hash = configured_hash
        self.source = digest(configured_hash)

    def read(self):
        try:
            data = json.loads(self.path.read_bytes())
            if not isinstance(data, dict) or not re.fullmatch(r"[0-9a-f]{32}\$[0-9a-f]{64}", data["password_hash"]):
                raise ValueError
            if self.provisioned:
                if not data.get("signing_key"):
                    raise ValueError
            elif data["source"] != self.source:
                # A deliberate external reset supersedes a browser change.
                data.update(source=self.source, password_hash=self.configured_hash)
                data.pop("pending", None)
            if "factor" in data and (not isinstance(data["factor"], dict)
                                     or not {"secret", "recovery", "last"} <= data["factor"].keys()
                                     or not data.get("generation")):
                raise ValueError
            return data
        except FileNotFoundError:
            if self.provisioned:
                raise StorageError("Missing portal credentials.") from None
            return {"source": self.source, "password_hash": self.configured_hash}
        except (ValueError, KeyError, TypeError):
            raise StorageError("Invalid portal credentials.") from None

    def save(self, data):
        replace_private(self.path, json.dumps(data).encode("utf-8"))

"""Atomic transactions over a UTF-8 JSON text file."""

import os
import tempfile
from pathlib import Path

from filelock import FileLock
from pydantic import ValidationError

from .store import PortalState


class StorageError(Exception):
    """The caller must not report success if the state cannot be read or saved."""


def apply_change(content, operation):
    if content is None:
        state = PortalState.empty()
    else:
        try:
            state = PortalState.model_validate_json(content)
        except ValidationError:
            # A damaged file must never be treated as a new installation.
            raise StorageError("Invalid portal state file.") from None

    before = state.model_dump_json(indent=2)
    result = operation(state)
    after = state.model_dump_json(indent=2)
    return result, None if before == after else (after + "\n").encode("utf-8")


class LocalFile:
    def __init__(self, path):
        self.path = Path(path).resolve()

    def run(self, operation):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # Lock a stable sidecar. The data file itself is renamed on each write.
            with FileLock(str(self.path) + ".lock", timeout=8):
                try:
                    content = self.path.read_bytes()
                except FileNotFoundError:
                    content = None
                result, updated = apply_change(content, operation)
                if updated is not None:
                    self._replace(updated)
                return result
        except OSError:
            raise StorageError("Could not access the portal state file.") from None

    def _replace(self, content):
        stream = tempfile.NamedTemporaryFile(
            dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp", delete=False
        )
        temporary = Path(stream.name)
        try:
            with stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

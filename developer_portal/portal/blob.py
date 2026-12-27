"""Keep the portal's Python dictionary in a connected private Vercel Blob store."""

import os
import random
import re
import time
from pathlib import PurePosixPath

import httpx

from .storage import LEGACY_FILENAME, STATE_FILENAME, StorageError, apply_change


class PrivateBlob:
    def __init__(self, name, oidc_token):
        self.name = name
        store_id = os.getenv("BLOB_STORE_ID", "").removeprefix("store_")
        token = oidc_token or os.getenv("VERCEL_OIDC_TOKEN")
        if not (store_id and token):
            token = os.getenv("BLOB_READ_WRITE_TOKEN") or os.getenv("VERCEL_BLOB_READ_WRITE_TOKEN")
            parts = token.split("_") if token else []
            if len(parts) < 5 or parts[:3] != ["vercel", "blob", "rw"]:
                raise StorageError("Connect a private Blob store.")
            store_id = parts[3]
        if not re.fullmatch(r"[a-zA-Z0-9]+", store_id):
            raise StorageError("Invalid Blob store ID.")
        self.store_id = store_id
        self.token = token

    def _read(self, client, name):
        # Bypass the CDN, including for the first GET after a login or redirect.
        url = f"https://{self.store_id.lower()}.private.blob.vercel-storage.com/{name}"
        response = client.get(url, params={"cache": "0"})
        if response.status_code == 404:
            return None, None
        etag = response.headers.get("etag")
        if response.status_code != 200 or not etag:
            raise StorageError("Could not read private state.")
        return response.content, etag

    def _write(self, client, content, etag):
        # Vercel Blob API v13, as used by @vercel/blob (put-helpers.ts).
        # The Python SDK does not support conditional PUTs.
        headers = {
            "x-api-version": "13",
            "x-vercel-blob-store-id": self.store_id,
            "x-vercel-blob-access": "private",
            "x-add-random-suffix": "0",
            "x-content-type": "text/plain; charset=utf-8",
            "x-content-length": str(len(content)),
            "x-allow-overwrite": "1" if etag else "0",
        }
        if etag:
            headers["x-if-match"] = etag
        response = client.put(
            "https://vercel.com/api/blob/", params={"pathname": self.name}, headers=headers, content=content
        )
        if response.status_code == 412:
            return False
        try:
            data = response.json()
        except ValueError:
            raise StorageError("Invalid Blob response.") from None
        if isinstance(data, dict):
            if response.is_success and data.get("pathname") == self.name:
                return True
            error = data.get("error")
            if isinstance(error, dict) and (
                error.get("code") == "precondition_failed"
                or (etag is None and "already exists" in str(error.get("message", "")).lower())
            ):
                return False
        raise StorageError("Could not save private state.")

    def run(self, operation):
        try:
            with httpx.Client(
                headers={"Authorization": "Bearer " + self.token},
                timeout=6, follow_redirects=False,
            ) as client:
                for attempt in range(5):
                    content, etag = self._read(client, self.name)
                    legacy = False
                    if content is None and PurePosixPath(self.name).name == STATE_FILENAME:
                        previous = PurePosixPath(self.name).with_name(LEGACY_FILENAME)
                        # Only the new file's ETag can authorize a write. Racing first
                        # migrations use create-if-absent and retry on a conflict.
                        content, _ = self._read(client, str(previous))
                        legacy = content is not None
                    result, updated = apply_change(content, operation, legacy=legacy)
                    if updated is None or self._write(client, updated, etag):
                        return result
                    # Replay only on a confirmed conflicting write, never after a timeout.
                    time.sleep(random.uniform(0.01, 0.03) * 2**attempt)
        except httpx.HTTPError:
            raise StorageError("Blob request failed.") from None
        raise StorageError("The state file is busy.")

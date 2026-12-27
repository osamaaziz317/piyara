"""Exercise the Vercel entry point with a private HTTP file, entirely offline."""

import os
import runpy
import secrets
import unittest
from functools import partial
from unittest.mock import patch

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from portal import config, security
from portal.blob import PrivateBlob
from portal.storage import StorageError, encode_state, read_state
from portal.store import PortalState


class BlobTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"BLOB_STORE_ID": "store_TestId", "VERCEL_ENV": "production"}))
        for name in ("BLOB_READ_WRITE_TOKEN", "VERCEL_BLOB_READ_WRITE_TOKEN", "VERCEL_OIDC_TOKEN",
                     "PORTAL_SIGNING_KEY", "PORTAL_ADMIN_PASSWORD_HASH"):
            os.environ.pop(name, None)
        self.enterContext(patch("portal.blob.time.sleep"))
        self.requests = []
        self.data = None
        self.legacy = None
        self.revision = 0
        self.on_request = self.respond
        transport = httpx.MockTransport(self.dispatch)
        self.enterContext(patch("portal.blob.httpx.Client", partial(httpx.Client, transport=transport)))

    def dispatch(self, request):
        self.requests.append(request)
        return self.on_request(request)

    def respond(self, request):
        etag = f'"revision-{self.revision}"'
        if request.method == "GET":
            self.assertEqual(request.url.host, "testid.private.blob.vercel-storage.com")
            self.assertEqual(request.url.params["cache"], "0")
            if request.url.path.endswith("/portal-state.txt"):
                if self.legacy is None:
                    return httpx.Response(404)
                return httpx.Response(200, content=self.legacy, headers={"etag": '"original"'})
            if self.data is None:
                return httpx.Response(404)
            return httpx.Response(200, content=self.data, headers={"etag": etag})

        self.assertEqual(request.method, "PUT")
        self.assertEqual(request.url.host, "vercel.com")
        self.assertEqual(request.url.path, "/api/blob/")
        self.assertEqual(request.headers["x-vercel-blob-store-id"], "TestId")
        self.assertEqual(request.headers["x-vercel-blob-access"], "private")
        self.assertEqual(request.headers["x-add-random-suffix"], "0")
        if self.data is None:
            self.assertEqual(request.headers["x-allow-overwrite"], "0")
            self.assertNotIn("x-if-match", request.headers)
        else:
            self.assertEqual(request.headers["x-allow-overwrite"], "1")
            self.assertEqual(request.headers["x-if-match"], etag)
        self.data = request.content
        self.revision += 1
        return httpx.Response(200, json={"pathname": request.url.params["pathname"]})

    def test_hosted_login_create_and_refresh_from_another_worker(self):
        password = secrets.token_urlsafe(20)
        key = Ed25519PrivateKey.generate()
        with patch.multiple(config, ADMIN_USERNAME="developer", ADMIN_PASSWORD_HASH=security.password_hash(password),
                            SIGNING_KEY=security.encode(key.private_bytes_raw())):
            first, second = [runpy.run_module("asgi")["app"] for _ in range(2)]
        origin = "https://piyara-t9to.vercel.app"
        with TestClient(first, base_url=origin, follow_redirects=False) as phone, \
                TestClient(second, base_url=origin) as another_worker:
            phone.headers.update({"Origin": origin, "x-vercel-oidc-token": "first-request"})
            phone.get("/login")
            login = phone.post("/login", data={
                "username": "developer", "password": password,
                "csrf_token": phone.cookies["__Host-fm_portal_csrf"],
            })
            self.assertEqual(login.status_code, 303)
            self.assertEqual(self.requests[-1].headers["authorization"], "Bearer first-request")
            self.assertEqual(self.requests[-1].url.params["pathname"], "portal_state.py")
            create = phone.post("/licenses", data={
                "label": "Trial", "csrf_token": phone.cookies["__Host-fm_portal_csrf"],
            })
            another_worker.cookies.update(phone.cookies)
            another_worker.headers["x-vercel-oidc-token"] = "rotated"
            page = another_worker.get(create.headers["location"])
            self.assertIn('id="activation-code"', page.text)
            self.assertEqual(self.requests[-1].headers["authorization"], "Bearer rotated")
            refreshed = phone.get("/")
            self.assertEqual(refreshed.status_code, 200)
            self.assertEqual(refreshed.text.count('class="client-label">Trial'), 1)
            self.assertEqual(self.revision, 3)

    def test_conflict_replays_change_against_newest_file(self):
        self.data = encode_state(PortalState.empty().model_dump(mode="json"))

        def conflict(request):
            if request.method == "PUT" and self.revision == 0:
                existing = PortalState.empty()
                existing.create_license("Other worker", "developer")
                self.data = encode_state(existing.model_dump(mode="json"))
                self.revision += 1
                return httpx.Response(412)
            return self.respond(request)

        self.on_request = conflict
        file = PrivateBlob("portal_state.py", "oidc")
        code = file.run(lambda state: state.create_license("Mine", "developer"))
        saved = read_state(self.data).model_dump(mode="json")
        rows = {row["label"]: row for row in saved["licenses"].values()}
        self.assertEqual(set(rows), {"Other worker", "Mine"})
        self.assertEqual(rows["Mine"]["activation_hash"], security.digest(code))
        self.assertEqual(len(saved["access_audit"]), 2)

    def test_concurrent_first_save_reloads_existing_file(self):
        def conflict(request):
            if request.method == "PUT" and self.data is None:
                existing = PortalState.empty()
                existing.create_session("developer", "other")
                self.data = encode_state(existing.model_dump(mode="json"))
                return httpx.Response(400, json={"error": {"message": "Blob already exists"}})
            return self.respond(request)

        self.on_request = conflict
        os.environ["BLOB_READ_WRITE_TOKEN"] = "vercel_blob_rw_TestId_example"
        PrivateBlob("portal_state.py", None).run(lambda state: state.create_session("developer", "other"))
        self.assertEqual(len(read_state(self.data).model_dump(mode="json")["sessions"]), 2)

    def test_failed_read_or_unknown_version_cannot_overwrite_file(self):
        for response in (httpx.Response(403), httpx.Response(500), httpx.Response(200, content=b"no etag"),
                         httpx.Response(200, content=b"invalid", headers={"etag": '"v1"'})):
            self.on_request = lambda request: response
            with self.assertRaises(StorageError):
                PrivateBlob("portal_state.py", "oidc").run(lambda state: state.create_session("dev", "account"))
        self.assertEqual([req.method for req in self.requests], ["GET"] * 4)

    def test_ambiguous_write_is_not_replayed(self):
        def timeout(request):
            if request.method == "PUT":
                raise httpx.ReadTimeout("No acknowledgement.")
            return self.respond(request)

        self.on_request = timeout
        with self.assertRaises(StorageError):
            PrivateBlob("portal_state.py", "oidc").run(lambda state: state.create_license("Trial", "dev"))
        self.assertEqual([req.method for req in self.requests], ["GET", "GET", "PUT"])

    def test_missing_credentials_never_fall_back_to_local_disk(self):
        with self.assertRaises(StorageError):
            PrivateBlob("portal_state.py", None)
        self.assertFalse(self.requests)

    def test_migrate_old_blob_without_replacing_the_original(self):
        old = PortalState.empty()
        old.create_license("Existing", "developer")
        self.legacy = old.model_dump_json().encode()
        file = PrivateBlob("preview/portal_state.py", "oidc")
        file.run(lambda state: state.create_license("New", "developer"))
        self.assertEqual(self.requests[1].url.path, "/preview/portal-state.txt")
        self.assertEqual(self.requests[2].url.params["pathname"], "preview/portal_state.py")
        self.assertTrue(self.data.startswith(b"PORTAL_STATE = {"))
        self.assertEqual([row["label"] for row in file.run(lambda state: state.license_rows())], ["Existing", "New"])
        self.assertEqual([r.method for r in self.requests], ["GET", "GET", "PUT", "GET"])

    def test_preview_uses_a_separate_path_and_origin(self):
        origin = "https://preview.example.test"
        os.environ.update(VERCEL_ENV="preview", VERCEL_URL="preview.example.test")
        with patch("portal.app.create_app") as create:
            runpy.run_module("asgi")
        create.assert_called_once_with(public_origin=origin, blob_name="preview/portal_state.py")

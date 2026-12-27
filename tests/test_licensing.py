"""Desktop license transitions without a running portal or shop database."""

import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from shop.licensing import (
    LEGACY_OFFLINE_SECONDS,
    OFFLINE_SECONDS,
    CredentialRejected,
    LicenseClient,
    LicenseError,
    read_license_config,
)


def encoded(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


class DesktopLicenseTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.state = Path(home.name) / "license-state"
        self.installation = str(uuid4())
        self.key = Ed25519PrivateKey.generate()
        self.now = 1780000000
        self.elapsed = 0
        self.calls = []
        self.failure = None
        self.locks = 0
        self.reply = self.decision()

    def decision(self, version=1, enabled=True, *, installation=None, issued_at=None, duration=OFFLINE_SECONDS):
        issued_at = self.now if issued_at is None else issued_at
        body = json.dumps({
            "installation_id": installation or self.installation,
            "enabled": enabled,
            "version": version,
            "issued_at": issued_at,
            "expires_at": issued_at + duration if enabled else None,
        }).encode("utf-8")
        return {"decision": encoded(body) + "." + encoded(self.key.sign(body))}

    def transport(self, path, payload, token=None):
        self.calls.append((path, payload, token))
        if self.failure:
            raise self.failure
        return self.reply

    def client(self, *, on_lock=None, public_key=None):
        return LicenseClient(
            "https://licenses.example.com", public_key or self.key.public_key().public_bytes_raw(),
            self.installation, self.state, clock=lambda: self.now, monotonic=lambda: self.elapsed,
            transport=self.transport, on_lock=on_lock,
        )

    def advance(self, seconds):
        self.now += seconds
        self.elapsed += seconds

    def selectable(self, *, signer=None, proof_origin=None):
        def request(path, body, token=None, *, origin=None):
            if path == "/api/v1/identity":
                self.assertEqual(set(body), {"challenge"})
                self.assertIsNone(token)
                self.assertIsNotNone(origin)
                message = (b"FM Solutions portal v1\0" + (proof_origin or origin).encode()
                           + b"\0" + body["challenge"].encode())
                return {"proof": encoded((signer or self.key).sign(message))}
            return self.transport(path, body, token)

        return LicenseClient(
            "https://licenses.example.com", self.key.public_key().public_bytes_raw(),
            self.installation, self.state, clock=lambda: self.now, monotonic=lambda: self.elapsed,
            transport=request, allow_portal_selection=True,
        )

    def test_selected_portal_and_pending_retry_survive_restart(self):
        url = "https://other.example.com"
        client = self.selectable()
        self.assertEqual(client.status()["portal_url"], "https://licenses.example.com")
        self.failure = LicenseError("Lost reply")
        with self.assertRaises(LicenseError):
            client.activate("code", portal_url=url + "/login")
        pending = self.selectable()
        self.assertEqual(pending.status()["portal_url"], url)
        self.failure = None
        self.assertEqual(pending.activate("code", portal_url=url + "/")["state"], "enabled")
        self.assertEqual(self.calls[0], self.calls[1])
        restarted = self.selectable()
        self.assertEqual(restarted.origin, url)
        self.assertEqual(restarted.status()["state"], "enabled")
        self.assertEqual(self.client().status()["state"], "activation_required")

    def test_untrusted_address_never_receives_code_or_device_data(self):
        client = self.selectable()
        for address in ("", "http://other.example.com", "https://user@other.example.com",
                        "https://other.example.com/a", "https://other.example.com/login?code=secret",
                        "https://other.example.com/#", "https://other.example.com:65536"):
            with self.subTest(address=address), self.assertRaises(LicenseError):
                client.activate("code", portal_url=address)
        for invalid in (self.selectable(signer=Ed25519PrivateKey.generate()),
                        self.selectable(proof_origin="https://wrong.example.com")):
            with self.assertRaises(LicenseError):
                invalid.activate("code", portal_url="https://other.example.com")
        self.assertFalse(self.calls)
        self.assertFalse(self.state.exists())

    def test_expired_grant_can_move_without_leaking_old_token_or_losing_binding_on_failure(self):
        first = self.selectable()
        first.activate("first", portal_url=first.origin)
        prior_token = self.calls[-1][1]["device_token"]
        url = "https://next.example.com"
        self.advance(OFFLINE_SECONDS)
        self.assertEqual(first.status()["state"], "verification_required")
        self.failure = LicenseError("Failed")
        with self.assertRaises(LicenseError):
            first.activate("next", portal_url=url)
        pending = self.selectable()
        self.assertEqual(pending.origin, first.origin)
        self.assertEqual(pending.status()["portal_url"], url)
        self.assertNotEqual(prior_token, self.calls[-1][1]["device_token"])
        self.reply, self.failure = self.decision(), None
        self.assertEqual(pending.activate("next", portal_url=url)["state"], "enabled")
        self.assertEqual(self.selectable().origin, url)

    def test_close_notifies_once_and_preserves_grant_until_next_launch(self):
        client = self.selectable()
        client.activate("code", portal_url=client.origin)
        token = self.calls[-1][1]["device_token"]
        client._heartbeat()
        self.assertTrue(self.calls[-1][1]["desktop_open"])
        client.stop()
        client.stop()
        self.assertEqual(len(self.calls), 3)
        self.assertFalse(self.calls[-1][1]["desktop_open"])
        self.assertEqual(self.calls[-1][2], token)
        restarted = self.selectable()
        self.assertEqual(restarted.status()["state"], "enabled")
        self.failure = LicenseError("Offline")
        restarted.stop()

    def test_desktop_api_requires_url_and_accepts_a_login_link(self):
        from app import PrototypeServer

        client = self.selectable()
        with PrototypeServer(0, False, client) as server:
            payload = {"op": "activateLicense", "code": "client-code"}
            self.assertEqual(server.request(payload, None)[1], 400)
            self.assertEqual(self.calls, [])
            payload["portalUrl"] = "https://Portal.Example.Test:443/login/"
            result, status, _ = server.request(payload, None)
            self.assertEqual(status, 200)
            self.assertEqual(result["value"]["state"], "enabled")
            self.assertEqual(client.origin, "https://portal.example.test")

    def test_activation_retry_keeps_device_credential_across_restarts(self):
        first = self.client()
        self.failure = LicenseError("Network unavailable")
        with self.assertRaises(LicenseError):
            first.activate(" first-code ")
        token = self.calls[0][1]["device_token"]
        restarted = self.client()
        self.failure = None
        self.assertEqual(restarted.activate("first-code")["state"], "enabled")
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertEqual(len(token), 43)
        restarted.set_username("owner")
        restarted._heartbeat()
        path, payload, token_sent = self.calls[-1]
        self.assertEqual((path, token_sent), ("/api/v1/heartbeat", token))
        self.assertEqual(payload["username"], "owner")
        self.assertEqual(payload["app_state"], "signed_in")
        self.assertEqual((payload["applied_version"], payload["applied_enabled"]), (1, True))

    def test_offline_allowance_expires_at_the_original_deadline_after_restart(self):
        first = self.client()
        deadline = first.activate("code")["expires_at"]
        self.assertEqual(deadline - self.now, 7 * 24 * 60 * 60)
        self.advance(OFFLINE_SECONDS // 2)
        restarted = self.client()
        self.failure = LicenseError("Network unavailable")
        restarted._heartbeat()
        self.assertEqual(restarted.status(), {"state": "enabled", "expires_at": deadline, "offline": True})
        self.advance(OFFLINE_SECONDS // 2 - 1)
        self.assertEqual(restarted.status()["state"], "enabled")
        self.advance(1)
        with restarted.access() as access:
            self.assertEqual(access["state"], "verification_required")

        self.failure = None
        self.reply = self.decision()
        restarted._heartbeat()
        self.assertEqual(restarted.status(), {
            "state": "enabled", "expires_at": self.now + OFFLINE_SECONDS, "offline": False,
        })

    def test_legacy_decision_keeps_its_deadline_after_restart(self):
        self.reply = self.decision(duration=LEGACY_OFFLINE_SECONDS)
        deadline = self.client().activate("code")["expires_at"]
        self.assertEqual(deadline - self.now, 24 * 60 * 60)

        self.advance(LEGACY_OFFLINE_SECONDS - 1)
        restarted = self.client()
        self.assertEqual(restarted.status(), {"state": "enabled", "expires_at": deadline, "offline": True})
        self.advance(1)
        self.assertEqual(restarted.status()["state"], "verification_required")

    def test_signed_decision_with_unsupported_duration_is_rejected(self):
        self.reply = self.decision(duration=OFFLINE_SECONDS + 1)
        with self.assertRaises(LicenseError):
            self.client().activate("code")

    def test_disabled_decision_survives_restart_and_replays(self):
        def on_lock():
            self.locks += 1
        first = self.client(on_lock=on_lock)
        first.activate("code")
        self.assertEqual(self.locks, 1)
        first.set_username("owner")
        self.reply = self.decision(2, False)
        self.assertTrue(first._heartbeat())
        self.assertEqual(first.status()["state"], "disabled")
        self.assertEqual(self.locks, 2)
        self.assertFalse(first._heartbeat())
        self.assertEqual(self.calls[-1][1]["app_state"], "locked")
        self.assertEqual(self.calls[-1][1]["applied_version"], 2)

        restarted = self.client(on_lock=on_lock)
        self.reply = self.decision(1, True)
        restarted._heartbeat()
        self.assertEqual(restarted.status()["state"], "disabled")
        self.reply = self.decision(2, True)
        restarted._heartbeat()
        self.assertEqual(restarted.status()["state"], "disabled")
        self.reply = self.decision(3, True)
        self.assertTrue(restarted._heartbeat())
        self.assertEqual(restarted.status()["state"], "enabled")
        self.assertEqual(self.locks, 2)

    def test_online_renewal_cannot_be_rolled_back_with_same_version(self):
        client = self.client()
        old_decision = self.decision()
        old_deadline = client.activate("code")["expires_at"]
        self.advance(120)
        self.reply = self.decision()
        self.assertFalse(client._heartbeat())
        self.reply = old_decision
        self.assertFalse(client._heartbeat())
        self.assertEqual(client.status()["expires_at"], old_deadline + 120)

    def test_signature_and_installation_are_required(self):
        client = self.client()
        self.reply = self.decision(installation=str(uuid4()))
        with self.assertRaises(LicenseError):
            client.activate("code")
        self.reply = self.decision()
        invalid = self.client(public_key=Ed25519PrivateKey.generate().public_key().public_bytes_raw())
        with self.assertRaises(LicenseError):
            invalid.activate("code")
        self.assertEqual(invalid.status()["state"], "activation_required")

    def test_revoked_credential_requires_activation_even_offline(self):
        first = self.client()
        first.activate("code")
        self.failure = CredentialRejected("Invalid credential")
        first._heartbeat()
        self.assertEqual(self.client().status()["state"], "activation_required")

    def test_clock_rollback_cannot_restart_cached_allowance(self):
        first = self.client()
        first.activate("code")
        self.advance(60)
        first.status()
        self.now -= 120
        self.assertEqual(self.client().status()["state"], "verification_required")
        self.elapsed += OFFLINE_SECONDS
        self.assertEqual(first.status()["state"], "verification_required")

    def test_corrected_clock_recovers_with_fresh_online_verification(self):
        first = self.client()
        first.activate("code")
        last_verified = self.now
        self.now += 2 * OFFLINE_SECONDS
        self.assertEqual(first.status()["state"], "verification_required")
        self.now = last_verified + 30
        self.reply = self.decision()
        first._heartbeat()
        self.assertEqual(first.status()["state"], "enabled")

    def test_stopped_worker_cannot_overwrite_a_restarted_client_cache(self):
        client = self.client()
        client.activate("code")
        entered = threading.Event()
        release = threading.Event()
        late_reply = self.decision(2, False)

        def slow_request(path, payload, token):
            entered.set()
            if not release.wait(5):
                raise LicenseError("Test request timed out")
            return late_reply

        client._request = slow_request
        client.start(wait_for_check=False)
        try:
            self.assertTrue(entered.wait(5))
            client.stop()
            restarted = self.client()
            self.reply = self.decision(3, True)
            restarted._heartbeat()
        finally:
            release.set()
            client._worker.join(5)
        self.assertFalse(client._worker.is_alive())
        self.assertEqual(self.client().status()["state"], "enabled")

    def test_config_validates_origin_and_public_key(self):
        self.state.write_text(json.dumps({
            "portal_url": "http://127.0.0.1:8210/",
            "public_key": encoded(self.key.public_key().public_bytes_raw()),
        }), encoding="utf-8")
        with self.assertRaises(LicenseError):
            read_license_config(self.state)
        settings = read_license_config(self.state, allow_insecure_loopback=True)
        self.assertEqual(settings["portal_url"], "http://127.0.0.1:8210")


if __name__ == "__main__":
    unittest.main()

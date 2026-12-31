"""Token revocation regression tests (tokenVersion claim + revocation endpoints)."""
import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import account_service, app_config, auth, billing_service, deps, main, totp
from backend.routes import auth_routes


def make_legacy_token(email: str) -> str:
    """Builds a pre-revocation-era token without the tv claim."""
    issued_at = time.time()
    payload = {
        "email": email.lower(),
        "iat": issued_at,
        "exp": issued_at + 3600,
        "nonce": "legacy-nonce",
    }
    encoded_payload = auth.encode_base64url(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )
    signature = hmac.new(
        auth.auth_token_signing_key(),
        encoded_payload.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{encoded_payload}.{auth.encode_base64url(signature)}"


class TokenRevocationTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(
                app_config,
                "TRANSACTIONS_FILE",
                self.data_dir / "credit_transactions.json",
            ),
            patch.object(app_config, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(app_config, "OUTPUTS_DIR", self.data_dir / "outputs"),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()
        main.login_failure_limiter._entries.clear()
        self.client = TestClient(main.app)

        self.admin = self.add_user(
            user_id="revocation-admin",
            email="revocation-admin@example.com",
            role="admin",
        )
        self.member = self.add_user(
            user_id="revocation-member",
            email="revocation-member@example.com",
        )

    def tearDown(self):
        main.login_failure_limiter._entries.clear()
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def add_user(self, *, user_id: str, email: str, role: str = "user") -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name="Revocation User",
            email=email,
            passwordHash=main.hash_password("CorrectPassword123"),
            role=role,
            creditBalance=10,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})
        return user

    def headers_for(self, token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    def login(self, email: str) -> str:
        response = self.client.post(
            "/auth/login",
            json={"email": email, "password": "CorrectPassword123"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["token"]

    def test_new_tokens_carry_version_and_legacy_tokens_stay_valid(self):
        legacy_token = make_legacy_token(self.member.email)
        legacy_response = self.client.get(
            "/auth/me", headers=self.headers_for(legacy_token)
        )
        self.assertEqual(legacy_response.status_code, 200, legacy_response.text)

        versioned_token = main.create_auth_token(self.member.email, 7)
        parsed = auth.parse_auth_token_payload(versioned_token)
        self.assertEqual(parsed["email"], self.member.email)
        self.assertEqual(parsed["tv"], 7)

    def test_admin_revocation_invalidates_existing_sessions(self):
        stale_token = self.login(self.member.email)
        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(stale_token)).status_code,
            200,
        )

        revocation = self.client.post(
            f"/admin/users/{self.member.id}/revoke-sessions",
            headers=self.headers_for(main.create_auth_token(self.admin.email)),
        )
        self.assertEqual(revocation.status_code, 200, revocation.text)
        self.assertEqual(revocation.json()["tokenVersion"], 1)

        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(stale_token)).status_code,
            401,
        )

        fresh_token = self.login(self.member.email)
        self.assertEqual(auth.parse_auth_token_payload(fresh_token)["tv"], 1)
        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(fresh_token)).status_code,
            200,
        )

        second_revocation = self.client.post(
            f"/admin/users/{self.member.id}/revoke-sessions",
            headers=self.headers_for(main.create_auth_token(self.admin.email)),
        )
        self.assertEqual(second_revocation.json()["tokenVersion"], 2)
        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(fresh_token)).status_code,
            401,
        )

    def test_admin_revocation_requires_admin_and_existing_user(self):
        member_token = self.login(self.member.email)
        forbidden = self.client.post(
            f"/admin/users/{self.member.id}/revoke-sessions",
            headers=self.headers_for(member_token),
        )
        self.assertEqual(forbidden.status_code, 403)

        missing = self.client.post(
            "/admin/users/ghost-user/revoke-sessions",
            headers=self.headers_for(main.create_auth_token(self.admin.email)),
        )
        self.assertEqual(missing.status_code, 404)

    def test_self_revocation_rotates_token_for_calling_device(self):
        stale_token = self.login(self.member.email)

        rotated = self.client.post(
            "/auth/revoke-sessions", headers=self.headers_for(stale_token)
        )
        self.assertEqual(rotated.status_code, 200, rotated.text)
        fresh_token = rotated.json()["token"]

        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(stale_token)).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(fresh_token)).status_code,
            200,
        )

    def test_delayed_preference_write_cannot_replace_new_device_settings_after_revocation(self):
        path = "/auth/me/settings"
        old = self.headers_for(self.login(self.member.email))
        device = self.headers_for(self.login(self.member.email))
        entered, release = threading.Event(), threading.Event()
        save = account_service.save_settings

        def delay_first(*args, **kwargs):
            if not entered.is_set():
                entered.set()
                if not release.wait(8):
                    raise TimeoutError("Second device did not save")
            return save(*args, **kwargs)

        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(account_service, "save_settings", delay_first):
            pending = pool.submit(self.client.patch, path, headers=old, json={"directorDefaults": {"duration": 5}})
            try:
                self.assertTrue(entered.wait(4))
                rotated = self.client.post("/auth/revoke-sessions", headers=device)
                self.assertEqual(rotated.status_code, 200)
                latest = self.headers_for(rotated.json()["token"])
                saved = self.client.patch(path, headers=latest, json={"directorDefaults": {"duration": 12}})
                self.assertEqual(saved.status_code, 200)
            finally:
                release.set()
            result = pending.result(5)
        state = self.client.get(path, headers=latest)
        self.assertEqual((result.status_code, state.json()["directorDefaults"]["duration"]), (401, 12))

    def test_delayed_notification_writes_cannot_clear_messages_after_revocation(self):
        store = app_config.get_state_store()
        billing_service.revoke_user_sessions(self.member.id)
        for item, kind in [("one", "task_failed"), ("two", "task_failed"), ("banner", "admin_banner")]:
            store.create_notification({
                "id": item, "eventKey": item, "type": kind, "recipientUserId": self.member.id,
                "title": "重要消息", "message": "请核对新任务状态",
            })
        main.app.dependency_overrides[deps.get_current_user] = lambda: self.member
        self.addCleanup(main.app.dependency_overrides.pop, deps.get_current_user)
        for route in ["one/read", "read-all", "banner/banner/dismiss"]:
            with self.subTest(route=route):
                self.assertEqual(self.client.post("/notifications/" + route).status_code, 401)
        self.assertIsNotNone(store.get_pending_banner(self.member.id))
        unread = store.list_notifications(recipient_user_id=self.member.id, limit=10)
        self.assertEqual({n["id"] for n in unread if not n.get("readAt") and n["id"] in ("one", "two")}, {"one", "two"})

    def test_in_flight_requests_cannot_rotate_a_revoked_session(self):
        # The dependency completed on this device before another device
        # revoked all sessions. Resume each handler using that same snapshot.
        folder = self.data_dir / "avatars"
        folder.mkdir()
        avatar = folder / f"{self.member.id}.png"
        avatar.write_bytes(b"before")
        version = billing_service.revoke_user_sessions(self.member.id).tokenVersion
        main.app.dependency_overrides[deps.get_current_user] = lambda: self.member
        self.addCleanup(main.app.dependency_overrides.pop, deps.get_current_user)
        with patch.object(app_config, "AVATARS_DIR", folder):
            for method, path, params in [
                ("PATCH", "/auth/me", {"json": {"name": "Changed after logout"}}),
                ("PATCH", "/auth/me", {"json": {"currentPassword": "CorrectPassword123", "newPassword": "NewPassword456"}}),
                ("POST", "/auth/me/avatar", {"files": {"avatar": ("new.png", b"\x89PNG\r\n\x1a\nimage", "image/png")}}),
                ("POST", "/auth/me/mfa/setup", {}),
                ("POST", "/auth/revoke-sessions", {}),
            ]:
                with self.subTest(path=path, method=method):
                    response = self.client.request(method, path, **params)
                    self.assertIn(response.status_code, (401, 409))
                    self.assertNotIn("token", response.json())
        store = app_config.get_state_store()
        current = store.get_user(user_id=self.member.id)
        self.assertEqual((current["name"], current["passwordHash"], current["tokenVersion"]),
                         (self.member.name, self.member.passwordHash, version))
        self.assertIsNone(store.get_user_totp(self.member.id))
        self.assertEqual(avatar.read_bytes(), b"before")
        self.assertEqual(list(folder.iterdir()), [avatar])

    def enable_mfa(self):
        headers = self.headers_for(main.create_auth_token(self.member.email))
        setup = self.client.post("/auth/me/mfa/setup", headers=headers).json()
        code, _ = totp.compute_totp(setup["secret"])
        enabled = self.client.post("/auth/me/mfa/enable", headers=headers, json={"code": code})
        self.assertEqual(enabled.status_code, 200)
        return setup, self.headers_for(enabled.json()["token"])

    def test_parallel_mfa_logins_consume_one_verification_only_once(self):
        setup, _ = self.enable_mfa()
        store = app_config.get_state_store()
        future_time = time.time() + 2 * totp.TOTP_PERIOD
        next_code, _ = totp.compute_totp(setup["secret"], for_time=future_time)
        for using_recovery in (True, False):
            with self.subTest(using_recovery=using_recovery):
                rendezvous = threading.Barrier(2)

                def verify(*args, **kwargs):
                    # Both requests have finished reading the same snapshot.
                    rendezvous.wait(timeout=10)
                    return totp.verify_totp_code(*args, for_time=future_time, **kwargs)

                def submit():
                    client = TestClient(main.app)
                    try:
                        return client.post("/auth/login", json={
                            "email": self.member.email, "password": "CorrectPassword123",
                            "totpCode": setup["recoveryCodes"][0] if using_recovery else next_code,
                        })
                    finally:
                        client.close()

                with patch.object(auth_routes, "verify_totp_code", side_effect=verify), ThreadPoolExecutor(2) as pool:
                    futures = [pool.submit(submit) for _ in range(2)]
                    results = [future.result(timeout=20) for future in futures]
                self.assertEqual(sorted(response.status_code for response in results), [200, 401])
                self.assertEqual(sum("token" in response.json() for response in results), 1)
        self.assertEqual(store.get_user(user_id=self.member.id)["loginCount"], 2)
        self.assertEqual(len(store.get_user_totp(self.member.id)["recoveryHashes"]), 7)

    def test_enabling_a_superseded_mfa_setup_does_not_activate_the_new_one(self):
        headers = self.headers_for(main.create_auth_token(self.member.email))
        original = self.client.post("/auth/me/mfa/setup", headers=headers).json()
        code, _ = totp.compute_totp(original["secret"])

        def verify(*args, **kwargs):
            second = self.client.post("/auth/me/mfa/setup", headers=headers)
            self.assertEqual(second.status_code, 200)
            return totp.verify_totp_code(*args, **kwargs)

        with patch.object(auth_routes, "verify_totp_code", side_effect=verify):
            response = self.client.post("/auth/me/mfa/enable", headers=headers, json={"code": code})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(app_config.get_state_store().has_user_totp(self.member.id))
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 200)

    def test_mfa_change_rolls_back_if_session_rotation_fails(self):
        setup, headers = self.enable_mfa()
        store = app_config.get_state_store()
        with patch.object(store, "update_user_metadata", side_effect=RuntimeError("injected write failure")):
            with self.assertRaisesRegex(RuntimeError, "injected write failure"):
                self.client.post("/auth/me/mfa/disable", headers=headers, json={
                    "password": "CorrectPassword123", "code": setup["recoveryCodes"][0],
                })
        self.assertTrue(store.has_user_totp(self.member.id))
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 200)

    def test_password_change_signs_out_every_other_device(self):
        other_device = self.login(self.member.email)
        this_device = self.login(self.member.email)

        changed = self.client.patch(
            "/auth/me",
            headers=self.headers_for(this_device),
            json={"currentPassword": "CorrectPassword123", "newPassword": "NewPassword456"},
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        fresh_token = changed.json()["token"]

        for stale in (other_device, this_device):
            self.assertEqual(
                self.client.get("/auth/me", headers=self.headers_for(stale)).status_code, 401,
            )
        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(fresh_token)).status_code, 200,
        )

    def test_name_change_keeps_other_sessions(self):
        other_device = self.login(self.member.email)
        this_device = self.login(self.member.email)

        renamed = self.client.patch(
            "/auth/me", headers=self.headers_for(this_device), json={"name": "Renamed User"},
        )
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(other_device)).status_code, 200,
        )

    def test_refresh_keeps_current_token_version(self):
        self.client.post(
            f"/admin/users/{self.member.id}/revoke-sessions",
            headers=self.headers_for(main.create_auth_token(self.admin.email)),
        )
        token = self.login(self.member.email)
        refreshed = self.client.post("/auth/refresh", headers=self.headers_for(token))
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        refreshed_token = refreshed.json()["token"]
        self.assertEqual(auth.parse_auth_token_payload(refreshed_token)["tv"], 1)
        self.assertEqual(
            self.client.get("/auth/me", headers=self.headers_for(refreshed_token)).status_code,
            200,
        )

    def test_session_refresh_tracks_activity_without_a_new_login(self):
        token = self.login(self.member.email)
        store = app_config.get_state_store()
        login_at = store.get_user(user_id=self.member.id)["lastLoginAt"]
        self.assertEqual(store.list_login_events(self.member.id)[0]["createdAt"], login_at)
        headers = self.headers_for(token)
        with patch("backend.deps.time.time", return_value=login_at + 120):
            status = self.client.get("/notifications", headers=headers)
            self.assertEqual(status.status_code, 200, status.text)
            self.assertIsNone(store.get_user(user_id=self.member.id)["lastActiveAt"])
            refreshed = self.client.post("/auth/refresh", headers=headers)
            self.assertEqual(refreshed.status_code, 200, refreshed.text)
        user = refreshed.json()["user"]
        self.assertEqual((user["lastLoginAt"], user["loginCount"], user["lastActiveAt"]),
                         (login_at, 1, login_at + 120))
        self.assertEqual(len(store.list_login_events(self.member.id)), 1)


if __name__ == "__main__":
    unittest.main()

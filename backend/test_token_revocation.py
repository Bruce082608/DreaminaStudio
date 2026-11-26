"""Token revocation regression tests (tokenVersion claim + revocation endpoints)."""
import hashlib
import hmac
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app_config, auth, main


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
        app_config.AUTH_SECRET.encode("utf-8"),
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

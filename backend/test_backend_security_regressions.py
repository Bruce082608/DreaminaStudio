import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from fastapi.testclient import TestClient

from backend import main


class BackendSecurityRegressionTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.outputs_dir = self.data_dir / "outputs"
        self.outputs_dir.mkdir(parents=True)
        self.original_limiter_window = main.login_failure_limiter.window_seconds
        self.original_limiter_attempts = main.login_failure_limiter.max_attempts
        self.original_registration_window = main.registration_limiter.window_seconds
        self.original_registration_attempts = main.registration_limiter.max_attempts

        self.patches = [
            patch.object(main, "DATA_DIR", self.data_dir),
            patch.object(main, "DATABASE_URL", ""),
            patch.object(main, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(
                main,
                "TRANSACTIONS_FILE",
                self.data_dir / "credit_transactions.json",
            ),
            patch.object(main, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(main, "OUTPUTS_DIR", self.outputs_dir),
            patch.object(main, "_state_store_cache", None),
            patch.object(main, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()

        main.login_failure_limiter._entries.clear()
        main.registration_limiter._entries.clear()
        self.client = TestClient(main.app)

    def tearDown(self):
        main.login_failure_limiter._entries.clear()
        main.login_failure_limiter.window_seconds = self.original_limiter_window
        main.login_failure_limiter.max_attempts = self.original_limiter_attempts
        main.registration_limiter._entries.clear()
        main.registration_limiter.window_seconds = self.original_registration_window
        main.registration_limiter.max_attempts = self.original_registration_attempts
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def auth_headers(email: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {main.create_auth_token(email)}"}

    def add_user(
        self,
        *,
        user_id: str,
        email: str,
        role: str = "user",
        balance: int = 15,
        password: str = "CorrectPassword123",
    ) -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name="Regression User",
            email=email,
            passwordHash=main.hash_password(password),
            role=role,
            creditBalance=balance,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})
        return user

    def test_disabled_self_service_recharge_requires_single_admin_approval(self):
        user = self.add_user(
            user_id="user-recharge",
            email="recharge@example.com",
            balance=15,
        )
        admin = self.add_user(
            user_id="admin-recharge",
            email="admin@example.com",
            role="admin",
            balance=0,
        )

        with (
            patch.object(main, "IS_PRODUCTION", True),
            patch.object(main, "ENABLE_SELF_SERVICE_RECHARGE", False),
        ):
            submitted = self.client.post(
                "/billing/recharge",
                json={"packageId": "starter_100"},
                headers=self.auth_headers(user.email),
            )

            self.assertEqual(submitted.status_code, 200, submitted.text)
            submission = submitted.json()
            request_record = submission["request"]
            self.assertEqual(request_record["status"], "pending")
            self.assertEqual(request_record["priceCny"], 10)
            self.assertEqual(submission["billing"]["balance"], 15)
            self.assertEqual(
                {
                    item["id"]: (item["credits"], item["priceCny"])
                    for item in submission["billing"]["packages"]
                },
                {
                    "first_trial_50": (50, 5),
                    "starter_100": (100, 10),
                    "creator_500": (500, 46),
                    "studio_1000": (1000, 88),
                    "team_3000": (3000, 258),
                },
            )
            self.assertEqual(
                main.get_state_store().get_user(user_id=user.id)["creditBalance"],
                15,
            )
            self.assertEqual(main.load_credit_transactions(), [])

            decision_url = (
                f"/admin/recharge-requests/{request_record['id']}/decision"
            )
            approved = self.client.post(
                decision_url,
                json={"approved": True, "adminNote": "payment verified"},
                headers=self.auth_headers(admin.email),
            )
            repeated = self.client.post(
                decision_url,
                json={"approved": True, "adminNote": "duplicate callback"},
                headers=self.auth_headers(admin.email),
            )
            recharge_records = self.client.get(
                "/admin/credit-transactions",
                params={"transaction_type": "recharge"},
                headers=self.auth_headers(admin.email),
            )
            recharge_requests = self.client.get(
                "/admin/recharge-requests",
                headers=self.auth_headers(admin.email),
            )

        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(approved.json()["status"], "approved")
        self.assertEqual(repeated.json(), approved.json())
        self.assertEqual(recharge_records.status_code, 200, recharge_records.text)
        self.assertEqual(recharge_requests.status_code, 200, recharge_requests.text)
        self.assertEqual(len(recharge_records.json()), 1)
        self.assertEqual(recharge_records.json()[0]["userEmail"], user.email)
        self.assertEqual(len(recharge_requests.json()), 1)
        self.assertEqual(recharge_requests.json()[0]["status"], "approved")

        stored_user = main.get_state_store().get_user(user_id=user.id)
        recharge_transactions = [
            transaction
            for transaction in main.load_credit_transactions()
            if transaction.type == "recharge"
        ]
        self.assertEqual(stored_user["creditBalance"], 115)
        self.assertEqual(stored_user["rechargeCount"], 1)
        self.assertEqual(stored_user["lifetimeRechargeCny"], 10)
        self.assertEqual(len(recharge_transactions), 1)
        self.assertEqual(recharge_transactions[0].amount, 100)
        self.assertEqual(
            recharge_transactions[0].runId,
            f"recharge:{approved.json()['id']}",
        )

    def test_admin_self_grant_is_self_only_audited_and_idempotent(self):
        admin = self.add_user(
            user_id="admin-self-grant",
            email="admin-grant@example.com",
            role="admin",
            balance=10,
        )
        user = self.add_user(
            user_id="user-cannot-grant",
            email="user-grant@example.com",
            balance=15,
        )
        payload = {
            "amount": 250,
            "reason": "运营测试补充",
            "idempotencyKey": "grant-test-001",
        }

        denied = self.client.post(
            "/admin/billing/self-grant",
            json=payload,
            headers=self.auth_headers(user.email),
        )
        granted = self.client.post(
            "/admin/billing/self-grant",
            json=payload,
            headers=self.auth_headers(admin.email),
        )
        repeated = self.client.post(
            "/admin/billing/self-grant",
            json=payload,
            headers=self.auth_headers(admin.email),
        )
        second_grant = self.client.post(
            "/admin/billing/self-grant",
            json={**payload, "amount": 5, "idempotencyKey": "grant-test-002"},
            headers=self.auth_headers(admin.email),
        )
        records = self.client.get(
            "/admin/credit-transactions",
            params={"transaction_type": "admin_grant"},
            headers=self.auth_headers(admin.email),
        )
        records_denied = self.client.get(
            "/admin/credit-transactions",
            headers=self.auth_headers(user.email),
        )

        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(second_grant.status_code, 200, second_grant.text)
        self.assertEqual(records.status_code, 200, records.text)
        self.assertEqual(records_denied.status_code, 403, records_denied.text)
        self.assertEqual(granted.json()["billing"]["balance"], 260)
        self.assertEqual(repeated.json()["billing"]["balance"], 260)
        self.assertEqual(second_grant.json()["billing"]["balance"], 265)
        self.assertEqual(granted.json()["transaction"]["type"], "admin_grant")
        self.assertEqual(len(records.json()), 2)
        self.assertEqual(
            main.get_state_store().get_user(user_id=user.id)["creditBalance"],
            15,
        )
        stored_admin = main.get_state_store().get_user(user_id=admin.id)
        self.assertEqual(stored_admin["creditBalance"], 265)
        self.assertEqual(stored_admin["rechargeCount"], 0)
        self.assertEqual(stored_admin["lifetimeRechargeCny"], 0)

    def test_public_email_registration_creates_one_user_and_bonus(self):
        payload = {
            "name": "New Creator",
            "email": "  NEW-CREATOR@example.com ",
            "password": "CorrectPassword123",
        }

        with patch.object(main, "ALLOW_PUBLIC_REGISTRATION", True):
            registered = self.client.post("/auth/register", json=payload)
            duplicate = self.client.post("/auth/register", json=payload)

        self.assertEqual(registered.status_code, 200, registered.text)
        self.assertEqual(duplicate.status_code, 400, duplicate.text)
        body = registered.json()
        self.assertTrue(body["token"])
        self.assertEqual(body["user"]["email"], "new-creator@example.com")
        self.assertEqual(body["user"]["creditBalance"], main.FIRST_REGISTER_BONUS_CREDITS)

        stored_user = main.get_state_store().get_user(email="new-creator@example.com")
        self.assertIsNotNone(stored_user)
        self.assertEqual(stored_user["creditBalance"], main.FIRST_REGISTER_BONUS_CREDITS)
        registration_transactions = [
            transaction
            for transaction in main.load_credit_transactions()
            if transaction.runId == f"registration:{stored_user['id']}"
        ]
        self.assertEqual(len(registration_transactions), 1)
        self.assertEqual(
            registration_transactions[0].amount,
            main.FIRST_REGISTER_BONUS_CREDITS,
        )

        current_user = self.client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {body['token']}"},
        )
        self.assertEqual(current_user.status_code, 200, current_user.text)
        self.assertEqual(current_user.json()["email"], "new-creator@example.com")

    def test_public_email_registration_can_be_disabled(self):
        with patch.object(main, "ALLOW_PUBLIC_REGISTRATION", False):
            response = self.client.post(
                "/auth/register",
                json={
                    "name": "Blocked Creator",
                    "email": "blocked@example.com",
                    "password": "CorrectPassword123",
                },
            )

        self.assertEqual(response.status_code, 403, response.text)
        with self.assertRaises(main.RecordNotFoundError):
            main.get_state_store().get_user(email="blocked@example.com")

    def test_output_url_accepts_valid_signature_and_rejects_expired_or_tampered(self):
        output_file = self.outputs_dir / "nested" / "final.mp4"
        output_file.parent.mkdir(parents=True)
        output_file.write_bytes(b"test-video-bytes")

        signed_url = main.sign_output_url("/api/outputs/nested/final.mp4")
        self.assertIsNotNone(signed_url)
        client_url = signed_url.replace("/api/outputs/", "/outputs/", 1)

        valid = self.client.get(client_url)
        self.assertEqual(valid.status_code, 200, valid.text)
        self.assertEqual(valid.content, b"test-video-bytes")

        parsed = urlsplit(client_url)
        query = parse_qs(parsed.query)
        tampered_query = urlencode(
            {
                "expires": query["expires"][0],
                "signature": "0" * 64,
            }
        )
        tampered_url = urlunsplit(parsed._replace(query=tampered_query))
        tampered = self.client.get(tampered_url)
        self.assertEqual(tampered.status_code, 403, tampered.text)

        tampered_path = self.client.get(
            client_url.replace("nested/final.mp4", "nested/other.mp4", 1)
        )
        self.assertEqual(tampered_path.status_code, 403, tampered_path.text)

        expired_at = int(time.time()) - 1
        expired_signature = main.sign_download_path(
            "nested/final.mp4",
            expired_at,
            main.AUTH_SECRET,
        )
        expired = self.client.get(
            "/outputs/nested/final.mp4",
            params={"expires": expired_at, "signature": expired_signature},
        )
        self.assertEqual(expired.status_code, 403, expired.text)

    def test_forged_x_forwarded_for_does_not_bypass_login_rate_limit(self):
        user = self.add_user(
            user_id="user-rate-limit",
            email="rate-limit@example.com",
        )

        with (
            patch.object(main, "TRUST_PROXY_HEADERS", False),
            patch.object(main, "LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 2),
            patch.object(main, "LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900),
        ):
            for forged_ip in ("198.51.100.10", "203.0.113.20"):
                failed = self.client.post(
                    "/auth/login",
                    json={"email": user.email, "password": "wrong-password"},
                    headers={"X-Forwarded-For": forged_ip},
                )
                self.assertEqual(failed.status_code, 401, failed.text)

            blocked = self.client.post(
                "/auth/login",
                json={"email": user.email, "password": "CorrectPassword123"},
                headers={"X-Forwarded-For": "192.0.2.30"},
            )

        self.assertEqual(blocked.status_code, 429, blocked.text)


if __name__ == "__main__":
    unittest.main()

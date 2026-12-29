"""Regression tests for admin agent status/config endpoints.

These endpoints 500'd in production after the monolith split because
agent_service referenced cli_public_status and other names that were never
imported into the module. Every admin screen loads them, so they must render.
"""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import ANY, AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import agent_service, app_config, main
from backend.jimeng_account_pool import JimengAccountInUse, JimengAccountPoolError, JimengLoginAlreadyRunning
from backend.state_store import RecordNotFoundError


class AdminAgentEndpointsTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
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
        main.uploaded_references.clear()
        self.client = TestClient(main.app)
        self.super_admin = self.add_user(
            user_id="agent-status-super-admin",
            email="agent-status-super-admin@example.com",
            role="super_admin",
        )
        self.admin = self.add_user(
            user_id="agent-status-admin",
            email="agent-status-admin@example.com",
            role="admin",
        )
        self.member = self.add_user(
            user_id="agent-status-member",
            email="agent-status-member@example.com",
        )

    def tearDown(self):
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def add_user(self, *, user_id: str, email: str, role: str = "user") -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name="Agent Status User",
            email=email,
            passwordHash=main.hash_password("CorrectPassword123"),
            role=role,
            creditBalance=10,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})
        return user

    def headers_for(self, email: str) -> dict:
        return {"Authorization": f"Bearer {main.create_auth_token(email)}"}

    def test_agent_status_renders_for_admin(self):
        response = self.client.get(
            "/admin/agent/status", headers=self.headers_for(self.admin.email)
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("config", body)
        self.assertIn("generationScheduler", body)
        self.assertIn("jimengCliAvailable", body["config"])

    def test_agent_config_renders_for_admin(self):
        response = self.client.get(
            "/admin/agent/config", headers=self.headers_for(self.admin.email)
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("jimengModel", response.json())

    def test_agent_endpoints_require_admin(self):
        for path in ("/admin/agent/status", "/admin/agent/config"):
            response = self.client.get(
                path, headers=self.headers_for(self.member.email)
            )
            self.assertEqual(response.status_code, 403, path)

    def test_official_login_endpoint_starts_device_flow_with_admin_actor(self):
        start = AsyncMock(return_value={})
        with patch.object(agent_service.jimeng_account_pool, "start_official_login", start):
            response = self.client.post(
                "/admin/jimeng/accounts/pool-account-1/official-login",
                headers=self.headers_for(self.super_admin.email),
            )

        self.assertEqual(response.status_code, 202, response.text)
        start.assert_awaited_once_with("pool-account-1", actor=self.super_admin.email)
        body = response.json()
        self.assertIn("summary", body)
        self.assertIn("officialReady", body["summary"])

    def test_official_login_restart_endpoint_forces_fresh_authorization(self):
        start = AsyncMock(return_value={})
        with patch.object(agent_service.jimeng_account_pool, "start_official_login", start):
            response = self.client.post(
                "/admin/jimeng/accounts/pool-account-1/official-login/restart",
                headers=self.headers_for(self.super_admin.email),
            )

        self.assertEqual(response.status_code, 202, response.text)
        start.assert_awaited_once_with(
            "pool-account-1", actor=self.super_admin.email, restart=True
        )

    def test_official_login_endpoint_maps_pool_errors_to_http_statuses(self):
        cases = [
            (RecordNotFoundError("账号不存在"), 404),
            (JimengLoginAlreadyRunning("授权已在进行中"), 409),
            (JimengAccountPoolError("未找到官方 dreamina CLI"), 400),
        ]
        for error, expected_status in cases:
            with patch.object(
                agent_service.jimeng_account_pool,
                "start_official_login",
                AsyncMock(side_effect=error),
            ):
                response = self.client.post(
                    "/admin/jimeng/accounts/pool-account-1/official-login",
                    headers=self.headers_for(self.super_admin.email),
                )
            self.assertEqual(response.status_code, expected_status, response.text)

    def test_delete_account_endpoint_maps_errors_and_requires_super_admin(self):
        cases = [
            (RecordNotFoundError("账号不存在"), 404),
            (JimengAccountInUse("请先停用该账号"), 409),
            (JimengAccountPoolError("该账号来自服务器环境变量"), 400),
        ]
        for error, expected_status in cases:
            with patch.object(agent_service, "delete_jimeng_account", AsyncMock(side_effect=error)):
                response = self.client.delete(
                    "/admin/jimeng/accounts/pool-account-1",
                    headers=self.headers_for(self.super_admin.email),
                )
            self.assertEqual(response.status_code, expected_status, response.text)

        with patch.object(agent_service, "delete_jimeng_account", AsyncMock()) as delete:
            response = self.client.delete(
                "/admin/jimeng/accounts/pool-account-1",
                headers=self.headers_for(self.super_admin.email),
            )
        self.assertEqual(response.status_code, 200, response.text)
        delete.assert_awaited_once_with("pool-account-1", actor=self.super_admin.email, authorize=ANY)
        self.assertTrue(callable(delete.await_args.kwargs["authorize"]))
        self.assertIn("accounts", response.json())

        for forbidden_email in (self.member.email, self.admin.email):
            with patch.object(agent_service, "delete_jimeng_account", AsyncMock()) as delete:
                response = self.client.delete(
                    "/admin/jimeng/accounts/pool-account-1",
                    headers=self.headers_for(forbidden_email),
                )
            self.assertEqual(response.status_code, 403)
            delete.assert_not_awaited()

    def test_official_login_endpoints_require_super_admin(self):
        for path in (
            "/admin/jimeng/accounts/pool-account-1/official-login",
            "/admin/jimeng/accounts/pool-account-1/official-login/restart",
        ):
            for forbidden_email in (self.member.email, self.admin.email):
                response = self.client.post(path, headers=self.headers_for(forbidden_email))
                self.assertEqual(response.status_code, 403, f"{path} should reject {forbidden_email}")
        pool_get = self.client.get(
            "/admin/jimeng/accounts",
            headers=self.headers_for(self.admin.email),
        )
        self.assertEqual(pool_get.status_code, 403, pool_get.text)

    def test_readiness_reports_official_cli_capabilities(self):
        response = self.client.get("/health/ready")
        capabilities = response.json()["capabilities"]
        self.assertIn("officialCliReadyAccounts", capabilities)
        self.assertIn("officialCliAvailable", capabilities)
        self.assertIsInstance(capabilities["officialCliReadyAccounts"], int)

    def test_submission_gate_blocks_official_tasks_until_an_account_is_authorized(self):
        status_available = {
            "available": True,
            "officialCliAvailable": True,
            "officialCredentialsConfigured": False,
        }
        with (
            patch.object(agent_service, "cli_public_status", return_value=status_available),
            patch.object(
                agent_service.jimeng_account_pool,
                "has_account_for_task",
                return_value=False,
            ),
        ):
            with self.assertRaises(HTTPException) as no_account:
                agent_service.assert_account_pool_supports_task_type("text2image")
            # Legacy-compatible video tasks are never blocked by this gate.
            agent_service.assert_account_pool_supports_task_type("text2video")

        self.assertEqual(no_account.exception.status_code, 503)
        self.assertIn("官方 CLI 授权", no_account.exception.detail)

        with patch.object(
            agent_service,
            "cli_public_status",
            return_value={**status_available, "officialCliAvailable": False},
        ):
            with self.assertRaises(HTTPException) as no_binary:
                agent_service.assert_account_pool_supports_task_type("text2image")
        self.assertEqual(no_binary.exception.status_code, 503)
        self.assertIn("未安装官方 dreamina CLI", no_binary.exception.detail)

        with (
            patch.object(agent_service, "cli_public_status", return_value=status_available),
            patch.object(
                agent_service.jimeng_account_pool,
                "has_account_for_task",
                return_value=True,
            ),
        ):
            agent_service.assert_account_pool_supports_task_type("text2image")


if __name__ == "__main__":
    unittest.main()

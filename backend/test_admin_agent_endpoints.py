"""Regression tests for admin agent status/config endpoints.

These endpoints 500'd in production after the monolith split because
agent_service referenced cli_public_status and other names that were never
imported into the module. Every admin screen loads them, so they must render.
"""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app_config, main


class AdminAgentEndpointsTest(unittest.TestCase):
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
        main.uploaded_references.clear()
        self.client = TestClient(main.app)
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


if __name__ == "__main__":
    unittest.main()

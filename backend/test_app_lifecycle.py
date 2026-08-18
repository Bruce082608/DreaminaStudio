"""Regression test: the FastAPI startup/shutdown lifecycle must wire the
correct service modules. This failed once when startup_event referenced
agent_service.ensure_default_admin (which lives in billing_service)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app_config, main


class AppLifecycleTest(unittest.TestCase):
    def test_startup_and_shutdown_complete_with_all_services(self):
        with tempfile.TemporaryDirectory() as temp_name:
            data_dir = Path(temp_name)
            patches = [
                patch.object(app_config, "DATA_DIR", data_dir),
                patch.object(app_config, "DATABASE_URL", ""),
                patch.object(app_config, "USERS_FILE", data_dir / "users.json"),
                patch.object(app_config, "TRANSACTIONS_FILE", data_dir / "credit_transactions.json"),
                patch.object(app_config, "UPLOADS_DIR", data_dir / "uploads"),
                patch.object(app_config, "OUTPUTS_DIR", data_dir / "outputs"),
                patch.object(app_config, "_state_store_cache", None),
                patch.object(app_config, "_migrated_store_paths", set()),
            ]
            for item in patches:
                item.start()
            try:
                with TestClient(main.app) as client:
                    response = client.get("/health")
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["status"], "alive")
            finally:
                for item in reversed(patches):
                    item.stop()
                app_config._state_store_cache = None
                app_config._migrated_store_paths.clear()


if __name__ == "__main__":
    unittest.main()

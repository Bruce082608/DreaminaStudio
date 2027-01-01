import hashlib
import os
import unittest
from datetime import date, datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app_config, main
from backend.routes import briefing_routes
from backend.test_studio_agent import IsolatedDataMixin


ENDPOINT = "/ops/briefing"
TOKEN = "t" * 43
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
REPORT_DAY = "2026-12-12"
DIGEST = hashlib.sha256(TOKEN.encode()).hexdigest()


class DailyBriefingTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.addCleanup(self.stop_isolated_data)
        for active_patch in (
            patch.dict(os.environ, {briefing_routes.DIGEST_ENV: DIGEST}),
            patch.object(briefing_routes, "reporting_today", return_value=date(2026, 12, 13)),
        ):
            active_patch.start()
            self.addCleanup(active_patch.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.user = self.add_user("brief-user", "private-user@example.test")
        self.admin = self.add_user("brief-admin", "private-admin@example.test", role="admin")

    def post_credit(self, ident, timestamp, price, kind="recharge"):
        app_config.get_state_store().append_credit_transaction({
            "id": ident, "userId": self.user.id, "userEmail": self.user.email,
            "type": kind, "amount": 100, "balanceAfter": 100, "priceCny": price,
            "createdAt": datetime.fromisoformat(timestamp).timestamp(),
        })

    def create_run(self, ident, timestamp, status, error=None, scenes=None, retry_root=None):
        import json

        when = datetime.fromisoformat(timestamp).timestamp()
        with app_config.get_state_store().transaction() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (id, user_id, user_email, status, stage, created_at, updated_at, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ident, self.user.id, self.user.email, status, status, when, when,
                 json.dumps({"userEmail": self.user.email, "prompt": "secret prompt",
                             "error": error, "scenes": scenes or [],
                             "autoRetryRootId": retry_root})),
            )

    def get_report(self, day=None):
        response = self.client.get(ENDPOINT, params={"date": day} if day else {}, headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        return response.json()

    def test_disabled_or_invalid_config_is_closed_before_db_access(self):
        for config in ("", "bad-digest"):
            with self.subTest(config=config), patch.dict(os.environ, {briefing_routes.DIGEST_ENV: config}):
                with patch.object(briefing_routes, "get_state_store") as store:
                    self.assertEqual(self.client.get(ENDPOINT, headers=HEADERS).status_code, 404)
                    store.assert_not_called()

    def test_only_a_valid_header_grants_briefing_access(self):
        admin_session = main.create_auth_token(self.admin.email)
        for headers in ({}, {"Authorization": "Bearer " + "x" * 43},
                        {"Authorization": f"Bearer {admin_session}"}):
            with self.subTest(headers_present=bool(headers)):
                response = self.client.get(ENDPOINT, headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(self.client.get(ENDPOINT, params={"token": TOKEN}).status_code, 401)
        self.assertEqual(self.client.get("/admin/operating-analysis", headers=HEADERS).status_code, 401)
        self.assertEqual(self.client.post(ENDPOINT, headers=HEADERS).status_code, 405)

    def test_completed_day_bounds_and_empty_report(self):
        for day in ("2026-12-14", "2026-12-13", "2026-11-11", "not-a-day"):
            with self.subTest(day=day):
                self.assertEqual(self.client.get(ENDPOINT, params={"date": day}, headers=HEADERS).status_code, 422)
        report = self.get_report()
        self.assertEqual(report["date"], REPORT_DAY)
        self.assertEqual(report["windowStart"], "2026-12-12T00:00:00+08:00")
        self.assertEqual(report["windowEndExclusive"], "2026-12-13T00:00:00+08:00")
        self.assertEqual(report["generation"]["submitted"], 0)
        self.assertEqual(report["billing"]["ledgerNetFen"], 0)
        self.assertIsNone(report["billing"]["paymentSettlementNetFen"])

    def test_accounting_matches_existing_dashboard_and_has_no_payment_guesstimates(self):
        self.post_credit("too-early", "2026-12-11T15:59:59+00:00", 100)
        self.post_credit("starts", "2026-12-11T16:00:00+00:00", 12.34)
        self.post_credit("last", "2026-12-12T15:59:59+00:00", 0.03)
        self.post_credit("unpriced", "2026-12-12T15:59:59+00:00", None)
        self.post_credit("outside", "2026-12-12T16:00:00+00:00", 400)
        self.post_credit("grant", "2026-12-11T16:00:00+00:00", 30, "admin_grant")
        self.post_credit("credit-refund", "2026-12-11T16:00:00+00:00", 23, "refund")
        admin_headers = {"Authorization": f"Bearer {main.create_auth_token(self.admin.email)}"}
        url = "/admin/operating-analysis"
        for suffix, amount in (("live", "1.30"), ("void", "9.99")):
            result = self.client.post(url + "/expenses", json={
                "id": f"expense-{suffix}", "expenseDate": REPORT_DAY, "amountCny": amount,
                "category": "hosting", "title": "private expense note",
            }, headers=admin_headers)
            self.assertEqual(result.status_code, 201, result.text)
        revoked = self.client.delete(url + "/expenses/expense-void?version=1", headers=admin_headers)
        self.assertEqual(revoked.status_code, 204, revoked.text)
        dashboard = self.client.get(url, params={"date": REPORT_DAY}, headers=admin_headers)
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        day = dashboard.json()["day"]
        billing = self.get_report()["billing"]
        self.assertEqual(billing, {
            "currency": "CNY", "postedRechargeFen": day["incomeFen"],
            "postedRechargeCount": 3, "unpricedRechargeCount": 1,
            "recordedExpenseFen": day["expenseFen"], "ledgerNetFen": day["netFen"],
            "paymentSettlementNetFen": None,
        })
        self.assertEqual(billing["postedRechargeFen"], 1237)
        self.assertEqual(billing["recordedExpenseFen"], 130)
        self.assertNotIn("private expense note", str(self.get_report()))

    def test_generation_counts_current_queue_and_sanitizes_failure_reasons(self):
        self.create_run("secret-before", "2026-12-11T15:59:59+00:00", "queued")
        self.create_run("secret-good", "2026-12-11T16:00:00+00:00", "completed")
        self.create_run("secret-queued", "2026-12-12T15:59:59+00:00", "queued")
        self.create_run("secret-after", "2026-12-12T16:00:00+00:00", "generating")
        self.create_run("secret-fail", "2026-12-12T15:59:59+00:00", "failed",
                        "本地显卡显存不足: provider-id-private")
        self.create_run("secret-scene", "2026-12-12T15:59:59+00:00", "failed",
                        scenes=[{"status": "failed", "error": "本地显卡显存不足: other-secret"}])
        self.create_run("secret-unknown", "2026-12-12T15:59:59+00:00", "failed", "secret-opaque")
        self.create_run("secret-status", "2026-12-12T15:59:59+00:00", "status-private")
        report = self.get_report(REPORT_DAY)
        generation = report["generation"]
        self.assertEqual(generation["submitted"], 6)
        self.assertEqual(generation["activeNow"], {"queued": 2, "generating": 1, "reconciling": 0})
        self.assertEqual(generation["submittedStatusAsOf"]["completed"], 1)
        self.assertEqual(generation["submittedStatusAsOf"]["failed"], 3)
        self.assertEqual(generation["submittedStatusAsOf"]["other"], 1)
        self.assertEqual(generation["topFailureCategories"], [
            {"category": "local_oom", "count": 2}, {"category": "unknown", "count": 1},
        ])
        for private_value in (self.user.email, "secret-", "secret prompt", "provider-id-private", "status-private"):
            self.assertNotIn(private_value, str(report))

    def test_current_error_catalog_classifies_nested_video_edit_error(self):
        import json

        self.create_run("private-video-edit", "2026-12-12T08:00:00+08:00", "failed",
                        json.dumps({"message": "success", "data": {
                            "error_message": "VideoEditParametersRequired: request_id=private-video-edit",
                        }}))
        generation = self.get_report()["generation"]
        self.assertEqual(generation["topFailureCategories"], [
            {"category": "video_edit_parameters", "count": 1},
        ])
        self.assertNotIn("private-video-edit", str(generation))

    def test_retry_chain_counts_retained_runs_not_unresolved_requests(self):
        root = "private-retry-root"
        for i in range(3):
            self.create_run(f"private-attempt-{i}", f"2026-12-12T08:00:0{i}+08:00",
                            "failed", "本地显卡显存不足: synthetic-error", retry_root=root)
        self.create_run("private-attempt-3", "2026-12-12T08:00:03+08:00",
                        "completed", retry_root=root)
        generation = self.get_report()["generation"]
        self.assertEqual(generation["countUnit"], "retained_agent_run")
        self.assertEqual(generation["submitted"], 4)
        self.assertEqual(generation["submittedStatusAsOf"]["failed"], 3)
        self.assertEqual(generation["submittedStatusAsOf"]["completed"], 1)
        self.assertEqual(generation["activeNow"], {"queued": 0, "generating": 0, "reconciling": 0})
        self.assertEqual(generation["topFailureCategories"], [{"category": "local_oom", "count": 3}])
        self.assertNotIn(root, str(generation))
        self.assertNotIn("private-attempt-", str(generation))


if __name__ == "__main__":
    unittest.main()

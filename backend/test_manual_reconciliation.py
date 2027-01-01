"""Payment reconciliation via the FastAPI endpoints and a temporary SQLite db."""
import asyncio
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient

from backend import agent_service, main, manual_reconciliation, run_retries
from backend.jimeng_cli import JimengCliSubmissionUncertain
from backend.test_account_pool_resilience import AccountPoolTestCase


class ManualReconciliationTest(AccountPoolTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.reviewer = self.user.model_copy(update={
            "id": "reviewer-9", "email": "qa-reviewer@example.test", "role": "super_admin",
        })
        self.admin = self.user.model_copy(update={
            "id": "normal-admin", "email": "qa-admin@example.test", "role": "admin",
        })
        main.save_users({user.email: user for user in (self.reviewer, self.admin)})
        self.client = AsyncClient(
            transport=ASGITransport(app=main.app, raise_app_exceptions=False), base_url="http://testserver",
        )
        self.addAsyncCleanup(self.client.aclose)
        task, self.shot, self.run = await self.vip_task()
        await main.handle_generation_failure(
            task, self.acct_a, JimengCliSubmissionUncertain("上游响应丢失"), False,
        )
        self.path = f"/admin/agent/runs/{self.run.id}/confirm-undelivered"
        self.payload = {
            "confirmedUndelivered": True, "expectedUpdatedAt": self.run.updatedAt,
            "expectedAccountId": self.acct_a.id,
            "expectedCreditCost": self.run.creditCost, "reason": "上游确认未交付，核对编号 QA-819",
        }

    def auth(self, user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    async def confirm(self, user=None, **changes):
        return await self.client.post(
            self.path, headers=self.auth(user or self.reviewer), json={**self.payload, **changes},
        )

    def assert_still_held(self):
        self.assertEqual(len(self.store.list_credit_transactions(run_id=self.run.id)), 1)
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 1000 - self.run.creditCost)
        self.assertFalse(self.store.get_agent_run(self.run.id)["creditRefundedAt"])

    async def test_administrator_can_review_the_revision_displayed_in_the_task_list(self):
        async def task_row():
            response = await self.client.get(
                "/admin/agent/runs?status=failed", headers=self.auth(self.reviewer),
            )
            self.assertEqual(response.status_code, 200, response.text)
            return next(row for row in response.json() if row["id"] == self.run.id)

        before = await task_row()
        self.assertEqual(before["stage"], "manual_reconciliation")
        self.assertTrue(before["creditChargedAt"])
        self.assertFalse(before["creditRefundedAt"])
        response = await self.confirm(
            expectedUpdatedAt=before["updatedAt"], expectedCreditCost=before["creditCost"],
            expectedAccountId=before["scenes"][0]["accountId"],
        )
        self.assertEqual(response.status_code, 200, response.text)
        after = await task_row()
        self.assertEqual(after["stage"], "manual_refunded")
        self.assertEqual(after["creditRefund"], before["creditCost"])
        self.assertNotIn(self.payload["reason"], str(after))

    async def test_manual_refund_keeps_the_private_provider_binding_out_of_responses(self):
        self.shot.providerCredentialId = "opaque-storage-only"
        agent_service.persist_runtime_state(self.run)
        response = await self.confirm()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("opaque-storage-only", response.text)
        self.assertEqual(self.store.get_shot(self.shot.id).get("providerCredentialId"), "opaque-storage-only")

    async def test_unreviewed_shot_account_cannot_be_manually_refunded(self):
        shot = self.store.get_shot(self.shot.id)
        self.assertEqual(self.store.get_agent_run(self.run.id)["scenes"][0]["accountId"], self.acct_a.id)
        self.store.upsert_shot({**shot, "accountId": "other-account"}, default_run_id=self.run.id)
        self.assertEqual((await self.confirm()).status_code, 409)
        self.assert_still_held()

    async def test_missing_or_replaced_account_invalidates_the_original_review(self):
        shot = self.store.get_shot(self.shot.id)
        run = self.store.get_agent_run(self.run.id)
        for account in (None, "different-account"):
            with self.subTest(account=account):
                self.store.upsert_shot({**shot, "accountId": account}, default_run_id=self.run.id)
                self.store.upsert_agent_run({**run, "scenes": [{**run["scenes"][0], "accountId": account}]})
                self.assertEqual((await self.confirm()).status_code, 409)
                self.assert_still_held()

    async def test_unsettled_charge_cannot_be_deleted_singly_or_in_history(self):
        headers = self.auth(self.user)
        response = await self.client.post(
            "/agent/history/delete", headers=headers, json={"groupKey": "folder:unfiled", "runIds": [self.run.id]},
        )
        self.assertEqual(response.status_code, 409, response.text)
        response = await self.client.delete(f"/agent/runs/{self.run.id}", headers=headers)
        self.assertEqual(response.status_code, 409, response.text)
        self.assert_still_held()

    async def test_requires_super_admin_explicit_confirmation_and_the_reviewed_version(self):
        self.assertEqual((await self.confirm(self.user)).status_code, 403)
        self.assertEqual((await self.confirm(self.admin)).status_code, 403)
        for change in [
            {"confirmedUndelivered": False}, {"confirmedUndelivered": 1}, {"confirmedUndelivered": "true"},
            {"reason": "  "}, {"reason": "a" * 201}, {"amount": 9999}, {"expectedAccountId": "  "},
        ]:
            with self.subTest(change=change):
                self.assertEqual((await self.confirm(**change)).status_code, 422)
        self.assertEqual((await self.confirm(expectedUpdatedAt=self.run.updatedAt - 10)).status_code, 409)
        self.assertEqual((await self.confirm(expectedCreditCost=1)).status_code, 409)
        self.assertEqual((await self.confirm(expectedAccountId="not-reviewed")).status_code, 409)
        self.assert_still_held()

    async def test_active_delivered_or_identified_tasks_cannot_be_manually_refunded(self):
        original = self.store.get_agent_run(self.run.id)
        for change in [
            {"status": "generating"}, {"status": "completed"}, {"stage": "failed"},
            {"finalVideoUrl": "/api/outputs/final.mp4"},
            {"creditCost": self.run.creditCost + 1}, {"creditRefund": 1},
        ]:
            with self.subTest(change=change):
                self.store.upsert_agent_run({**original, **change})
                response = await self.confirm(expectedCreditCost=change.get("creditCost", self.run.creditCost))
                self.assertEqual(response.status_code, 409, response.text)
        self.store.upsert_agent_run(original)
        shot = self.store.get_shot(self.shot.id)
        for change in [
            {"status": "completed"}, {"videoUrl": "/api/outputs/a.mp4"}, {"externalTaskId": "paid"},
            {"externalSubmissionUncertain": False},
        ]:
            with self.subTest(change=change):
                self.store.upsert_shot({**shot, **change}, default_run_id=self.run.id)
                self.assertEqual((await self.confirm()).status_code, 409)
        self.assert_still_held()

    async def test_session_revoked_between_authentication_and_write_blocks_refund(self):
        confirm = manual_reconciliation.confirm_undelivered

        def revoke_before_write(run_id, payload, admin):
            updated = admin.model_copy(update={"tokenVersion": admin.tokenVersion + 1})
            main.save_users({updated.email: updated})
            return confirm(run_id, payload, admin)

        with patch.object(manual_reconciliation, "confirm_undelivered", revoke_before_write):
            self.assertEqual((await self.confirm()).status_code, 403)
        self.assert_still_held()

    async def test_concurrent_review_refunds_one_original_debit_and_keeps_audit_private(self):
        with self.store.transaction() as connection:
            self.store.set_agent_run_retry(self.run.id, self.run.id, True, self.run.creditCost, connection=connection)
        with patch.object(self.scheduler, "submit_many", AsyncMock()) as submissions:
            replies = await asyncio.gather(*(self.confirm() for _ in range(8)))
            self.assertEqual([r.status_code for r in replies], [200] * 8, replies[0].text)
            self.assertEqual(len({r.json()["creditRefundedAt"] for r in replies}), 1)
            self.assertEqual(replies[0].json()["creditRefund"], self.run.creditCost)
            self.assertFalse(self.store.get_agent_run_retry(self.run.id)["enabled"])
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            await run_retries.dispatch_ready_retries()
            replay = await self.confirm()
            self.assertEqual(replay.status_code, 200)
            self.assertEqual((await self.confirm(expectedAccountId="wrong-account")).status_code, 409)
            owner = self.auth(self.user)
            path = f"/agent/runs/{self.run.id}"
            self.assertEqual((await self.client.patch(f"{path}/auto-retry", headers=owner, json={"enabled": True})).status_code, 409)
            original = await self.client.post(
                "/agent/runs", headers={**owner, "Idempotency-Key": self.run.idempotencyKey},
                json={"creationMode": "single", "idea": self.run.idea, "duration": self.run.duration,
                      "style": self.run.style, "ratio": self.run.ratio, "jimengModel": self.run.jimengModel},
            )
            self.assertEqual(original.status_code, 200)
            self.assertEqual(original.json()["id"], self.run.id)
            self.assertEqual(original.json()["stage"], "manual_refunded")
            submissions.assert_not_awaited()
        transactions = self.store.list_credit_transactions(run_id=self.run.id)
        self.assertCountEqual([tx["type"] for tx in transactions], ["debit", "refund"])
        refund = next(tx for tx in transactions if tx["type"] == "refund")
        self.assertEqual(refund["amount"], self.run.creditCost)
        self.assertEqual(refund["manualReview"]["operatorId"], self.reviewer.id)
        self.assertEqual(refund["manualReview"]["accountId"], self.acct_a.id)
        self.assertEqual(refund["manualReview"]["reason"], self.payload["reason"])
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 1000)
        detail = await self.client.get(path, headers=owner)
        self.assertEqual(detail.json()["stage"], "manual_refunded")
        self.assertEqual(detail.json()["status"], "failed")
        for response in [detail, await self.client.get("/billing/transactions", headers=owner)]:
            self.assertEqual(response.status_code, 200)
            for hidden in (self.payload["reason"], self.reviewer.email, self.reviewer.id, "manualReview"):
                self.assertNotIn(hidden, response.text)

    async def test_storage_failure_rolls_back_balance_run_shot_and_audit(self):
        with patch.object(self.store, "upsert_shot", side_effect=RuntimeError("simulated storage failure")):
            self.assertEqual((await self.confirm()).status_code, 500)
        self.assert_still_held()
        self.assertEqual(self.store.get_agent_run(self.run.id)["stage"], "manual_reconciliation")
        self.assertTrue(self.store.get_shot(self.shot.id)["externalSubmissionUncertain"])
        self.assertEqual((await self.confirm()).status_code, 200)

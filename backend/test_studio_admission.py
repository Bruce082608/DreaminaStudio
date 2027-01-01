"""Controlled races at the SQLite debit boundary for trials and ordinary runs."""

import sqlite3
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main, studio_actions, video_service
from backend.test_studio_actions import StudioActionTestBase, shot


class StudioAdmissionTest(StudioActionTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_actions()
        self.addCleanup(self.stop_actions)
        self.user = self.add_user("trial-editor", "trial-editor@example.com", balance=500)
        self.store = main.get_state_store()
        self.conversation = "trial-editor-conversation"
        self.store.create_studio_conversation(conversation_id=self.conversation, user_id=self.user.id, title="试拍")

    def propose(self):
        return studio_actions.propose_plan(self.user, self.conversation, "试拍", "", [shot()])

    async def take(self, plan):
        return await studio_actions.generate_take(
            plan["actionId"], 0, "video", plan["remainingCredits"], "trial-atomic", self.user,
            expected_updated_at=plan["updatedAt"],
        )

    def assert_no_debit(self):
        self.assertEqual(self.balance(self.user), 500)
        self.assertEqual(self.store.list_credit_transactions(user_id=self.user.id), [])
        self.assertEqual(self.store.list_agent_runs(user_id=self.user.id), [])
        self.assertEqual(self.scheduler.tasks, [])

    async def test_failed_proposal_insert_does_not_close_the_previous_trial(self):
        plan = self.propose()
        trial = await self.take(plan)
        with patch.object(studio_actions, "_new_action_id", return_value=plan["actionId"]):
            with self.assertRaises(sqlite3.IntegrityError):
                self.propose()
        stored = self.store.get_studio_action(plan["actionId"])
        self.assertEqual(stored["status"], "pending")
        self.assertEqual(stored["updatedAt"], trial["updatedAt"])
        replacement = self.propose()
        stored = self.store.get_studio_action(plan["actionId"])
        self.assertEqual(stored["status"], "superseded")
        self.assertEqual(stored["payload"]["replacedBy"], replacement["actionId"])
        self.assertEqual(stored["payload"]["shots"][0]["takes"][0]["runId"], self.scheduler.tasks[0].run_id)

    async def test_trial_is_already_attached_when_the_debit_becomes_visible(self):
        plan = self.propose()
        submit = self.scheduler.submit_many

        async def observe_after_commit(*args, **kwargs):
            result = await submit(*args, **kwargs)
            self.assertEqual(self.balance(self.user), 500 - plan["remainingCredits"])
            stored = self.store.get_studio_action(plan["actionId"])["payload"]["shots"][0]
            self.assertEqual([t["runId"] for t in stored.get("takes", [])], [self.scheduler.tasks[0].run_id])
            return result

        with patch.object(self.scheduler, "submit_many", side_effect=observe_after_commit):
            await self.take(plan)
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        replay = await self.take(plan)
        self.assertEqual([t["id"] for t in replay["shots"][0]["takes"]], [self.scheduler.tasks[0].run_id])
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_superseded_trial_rolls_back_the_debit_and_does_not_overwrite_replacement(self):
        plan = self.propose()
        original = video_service.run_blocking
        replacement = {}

        async def supersede(name, *args, **kwargs):
            if name == "generation_commit":
                replacement.update(self.propose())
            return await original(name, *args, **kwargs)

        with patch.object(video_service, "run_blocking", supersede), self.assertRaises(HTTPException) as conflict:
            await self.take(plan)
        self.assertEqual(conflict.exception.status_code, 409)
        saved = self.store.get_studio_action(plan["actionId"])
        self.assertEqual(saved["payload"]["replacedBy"], replacement["actionId"])
        self.assert_no_debit()

    async def test_cleanup_racing_admission_cannot_restore_a_scrubbed_prompt(self):
        plan = self.propose()
        original = video_service.run_blocking

        async def delete(name, *args, **kwargs):
            if name == "generation_commit":
                self.store.delete_studio_conversation(conversation_id=self.conversation, user_id=self.user.id)
            return await original(name, *args, **kwargs)

        with patch.object(video_service, "run_blocking", delete), self.assertRaises(HTTPException) as conflict:
            await self.take(plan)
        self.assertEqual(conflict.exception.status_code, 409)
        saved = self.store.get_studio_action(plan["actionId"])["payload"]
        self.assertTrue(saved["historyScrubbed"])
        self.assertNotIn(plan["shots"][0]["prompt"], str(saved))
        self.assert_no_debit()

    async def test_cleanup_scrubs_legacy_trial_prompts_without_losing_the_run_link(self):
        plan = self.propose()
        trial = await self.take(plan)
        payload = self.store.get_studio_action(plan["actionId"])["payload"]
        payload["shots"][0]["takes"][0]["prompt"] = "旧试拍中保留的提示词"
        self.store.update_studio_action(plan["actionId"], payload=payload)
        self.store.delete_studio_conversation(conversation_id=self.conversation, user_id=self.user.id)
        saved = self.store.get_studio_action(plan["actionId"])["payload"]
        self.assertNotIn("旧试拍中保留的提示词", str(saved))
        self.assertEqual(saved["shots"][0]["takes"][0]["runId"], trial["shots"][0]["takes"][0]["id"])

    async def test_account_changes_during_admission_block_paid_http_submissions(self):
        for change in ("revoked", "disabled"):
            with self.subTest(change=change):
                self.store.upsert_user(self.user.model_dump())
                submit = self.scheduler.submit_many

                async def change_before_charge(*args, **kwargs):
                    if change == "revoked":
                        self.store.update_user_metadata(self.user.id, increments=["tokenVersion"])
                    else:
                        self.store.upsert_user({**self.user.model_dump(), "status": "disabled"})
                    return await submit(*args, **kwargs)

                with patch.object(self.scheduler, "submit_many", side_effect=change_before_charge):
                    client = TestClient(main.app)
                    self.addCleanup(client.close)
                    response = client.post("/agent/runs", json=studio_actions.build_shot_payload(shot()).model_dump(),
                                           headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"})
                self.assertEqual(response.status_code, 401, response.text)
                self.assert_no_debit()

    async def test_dangling_reference_in_later_shot_rejects_entire_approval(self):
        self.add_reference("late", self.user)
        plan = studio_actions.propose_plan(self.user, self.conversation, "核对素材", "", [
            shot(),
            shot(task_type="multimodal2video", model="seedance2.0fast", image_ids=["late"], prompt="@图1 推近"),
        ])
        # A restored database is missing the upload, but the stale in-memory
        # entry and its file have not been swept from this process yet.
        self.assertTrue(self.store.delete_uploaded_reference("late"))
        with self.assertRaises(HTTPException) as stale:
            await studio_actions.approve(
                plan["actionId"], self.user, expected_credits=plan["remainingCredits"],
                expected_updated_at=plan["updatedAt"],
            )
        self.assertEqual(stale.exception.status_code, 409)
        self.assertEqual(self.store.get_studio_action(plan["actionId"])["status"], "pending")
        self.assert_no_debit()

    async def test_role_downgrade_during_trial_cannot_keep_the_admin_submission_bypass(self):
        self.user = main.UserRecord(**self.store.update_user_role(self.user.id, "admin"))
        plan = self.propose()
        submit = self.scheduler.submit_many

        async def downgrade_before_debit(*args, **kwargs):
            self.store.update_user_role(self.user.id, "user")
            return await submit(*args, **kwargs)

        with patch.object(self.scheduler, "submit_many", side_effect=downgrade_before_debit):
            with self.assertRaises(HTTPException) as changed:
                await self.take(plan)
        self.assertEqual(changed.exception.status_code, 403)
        self.assert_no_debit()

    async def test_stale_director_approval_cannot_inherit_the_new_session(self):
        plan = self.propose()
        self.store.update_user_metadata(self.user.id, increments=["tokenVersion"])
        with self.assertRaises(HTTPException) as revoked:
            await studio_actions.approve(plan["actionId"], self.user, expected_credits=plan["remainingCredits"])
        self.assertEqual(revoked.exception.status_code, 401)
        self.assertEqual(self.store.get_studio_action(plan["actionId"])["status"], "pending")
        self.assert_no_debit()

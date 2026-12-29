"""Focused regressions for the director's editable storyboard and fast follow-up."""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend import agent_service, main, studio_actions, studio_media_review
from backend.test_studio_actions import StudioActionTestBase, shot


class EditableDirectorPlanTest(StudioActionTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_actions()
        self.user = self.add_user("director-editor", "director-editor@example.com", balance=500)

    async def asyncTearDown(self):
        self.stop_actions()

    def action(self, action_id):
        return main.get_state_store().get_studio_action(action_id)

    def proposal(self, *shots, **options):
        return studio_actions.propose_plan(self.user, "director-edit-test", "分镜编辑测试", "", list(shots), **options)

    async def test_stale_edits_and_same_price_approvals_cannot_replace_another_tabs_plan(self):
        plan = self.proposal(shot())
        action_id = plan["actionId"]
        stamp = plan["updatedAt"]
        revised = await studio_actions.edit_plan_shot(
            action_id, 0, self.user, studio_actions.ShotEdit(prompt="清晨的纸船", expectedUpdatedAt=stamp),
        )
        self.assertGreater(revised["updatedAt"], stamp)
        self.assertEqual(plan["remainingCredits"], revised["remainingCredits"])
        with self.assertRaises(HTTPException) as stale:
            await studio_actions.edit_plan_shot(
                action_id, 0, self.user, studio_actions.ShotEdit(prompt="过时的编辑", expectedUpdatedAt=stamp),
            )
        self.assertEqual(stale.exception.status_code, 409)
        with self.assertRaises(HTTPException) as approval:
            await studio_actions.approve(action_id, self.user, expected_credits=plan["remainingCredits"], expected_updated_at=stamp)
        self.assertEqual(approval.exception.status_code, 409)
        self.assertFalse(main.get_state_store().update_studio_action(
            action_id, status="running", expected_updated_at=stamp,
        ))
        self.assertEqual(self.action(action_id)["status"], "pending")
        self.assertEqual(self.balance(self.user), 500)
        approved = await studio_actions.approve(action_id, self.user, expected_credits=revised["remainingCredits"],
                                                expected_updated_at=revised["updatedAt"])
        self.assertEqual(approved["shots"][0]["prompt"], "清晨的纸船")
        self.assertEqual(self.balance(self.user), 500 - revised["remainingCredits"])

    async def test_reference_phase_shows_total_and_preserves_previously_saved_shot_order_on_edit(self):
        plan = self.proposal(
            shot(task_type="image2video", image_ids=["asset:cafe"], composition="桌面俯拍", cut="切到杯口"),
            shot(title="杯口特写"),
            reference_images=[studio_actions.ReferenceImageInput(key="cafe", title="咖啡馆", prompt="清晨的咖啡馆")],
        )
        self.assertNotIn("error", plan)
        self.assertEqual(plan["phase"], "references")
        self.assertEqual(plan["projectCredits"], plan["videoCredits"] + plan["remainingCredits"])
        self.assertEqual(plan["videoDuration"], 10)
        self.assertTrue(plan["videoShots"][0]["references"][0]["pending"])
        self.assertEqual(plan["videoShots"][0]["references"][0]["name"], "咖啡馆")
        action_id = plan["actionId"]
        video_indexes = [item["index"] for item in plan["videoShots"]]
        saved_order = list(reversed(video_indexes))
        payload = self.action(action_id)["payload"]
        payload["videoOrder"] = saved_order
        main.get_state_store().update_studio_action(action_id, payload=payload)

        edited = await studio_actions.edit_plan_shot(
            action_id, video_indexes[0], self.user, studio_actions.ShotEdit(title="新标题", prompt="桌面上的热咖啡"),
        )
        self.assertEqual([item["index"] for item in edited["videoShots"]], saved_order)
        self.assertEqual(edited["videoShots"][1]["title"], "新标题")
        self.assertEqual(edited["videoShots"][1]["cut"], "切到杯口")
        self.assertEqual(self.action(action_id)["payload"]["shots"][video_indexes[0]]["title"], "新标题")
        self.assertEqual(self.balance(self.user), 500)

    async def test_ten_frame_shots_can_prepare_two_images_each(self):
        frames = [studio_actions.ReferenceImageInput(
            key=f"frame-{index}", title=f"咖啡画面 {index}", prompt="晨光中的咖啡杯",
        ) for index in range(20)]
        shots = [shot(
            task_type="frames2video", model="seedance2.0_vip",
            image_ids=[f"asset:{frame.key}" for frame in frames[index:index + 2]],
        ) for index in range(0, len(frames), 2)]
        plan = self.proposal(*shots, reference_images=frames)
        self.assertNotIn("error", plan, plan)
        self.assertEqual((plan["referenceCount"], plan["videoShotCount"]), (20, 10))
        self.assertEqual(len({ref["id"] for shot in plan["videoShots"] for ref in shot["references"]}), 20)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_director_revision_preserves_style_and_resolves_only_scene_mentions(self):
        image = self.add_reference("ref-style-character", self.user)
        style = "虚拟现实写实风格，@主角 的三维渲染。"
        plan = self.proposal(shot(task_type="multimodal2video", image_ids=[image.id], image_roles=["主角"],
                                  prompt="画风：{{画风预设}}\n@主角 走入庭院"), style=style)
        action_id = plan["actionId"]
        for changed in ("CG 写实风格", "画风：{{画风预设}}\n画风：次世代 3D 游戏 CG。"):
            with self.assertRaises(HTTPException):
                await studio_actions.edit_plan_shot(action_id, 0, self.user, studio_actions.ShotEdit(prompt=changed),
                                                    director_style=style)
        revised = await studio_actions.edit_plan_shot(
            action_id, 0, self.user, studio_actions.ShotEdit(prompt="画风：{{画风预设}}\n@主角 推开木门"),
            director_style=style,
        )
        approved = await studio_actions.approve(action_id, self.user, expected_credits=revised["remainingCredits"])
        run = main.agent_runs[approved["shots"][0]["run"]["id"]]
        self.assertEqual(run.scenes[0].prompt, f"画风：{style}\n主角@image_file_1 推开木门")

    async def test_video_candidates_are_idempotent_and_adopted_on_the_same_card(self):
        plan = self.proposal(shot())
        action_id = plan["actionId"]
        price = studio_actions.quote_take(action_id, 0, "video", self.user)["credits"]
        first = await studio_actions.generate_take(action_id, 0, "video", price, "preview-one", self.user)
        run_id = first["shots"][0]["takes"][0]["id"]
        again = await studio_actions.generate_take(action_id, 0, "video", price, "preview-one", self.user)
        self.assertEqual(len(again["shots"][0]["takes"]), 1)
        self.assertEqual(self.balance(self.user), 500 - price)
        self.finish_run(run_id)
        second = await studio_actions.generate_take(action_id, 0, "video", price, "preview-two", self.user)
        second_id = second["shots"][0]["takes"][-1]["id"]
        self.finish_run(second_id)
        chosen = await studio_actions.select_take(action_id, 0, second_id, self.user)
        self.assertEqual(chosen["status"], "completed")
        self.assertEqual(chosen["shots"][0]["preferredRunId"], second_id)
        chosen = await studio_actions.select_take(action_id, 0, run_id, self.user)
        self.assertEqual(chosen["shots"][0]["preferredRunId"], run_id)
        self.assertEqual(self.balance(self.user), 500 - 2 * price)

    async def test_trial_cancelled_before_admission_never_charges_a_dismissed_plan(self):
        plan = self.proposal(shot())
        action_id = plan["actionId"]
        submit = self.scheduler.submit_many

        async def dismiss_before_charge(*args, **kwargs):
            studio_actions.dismiss(action_id, self.user)
            return await submit(*args, **kwargs)

        with patch.object(self.scheduler, "submit_many", side_effect=dismiss_before_charge):
            with self.assertRaises(HTTPException) as conflict:
                await studio_actions.generate_take(
                    action_id, 0, "video", plan["remainingCredits"], "trial-dismiss", self.user,
                    expected_updated_at=plan["updatedAt"],
                )
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertEqual(self.action(action_id)["status"], "dismissed")
        self.assertEqual(self.balance(self.user), 500)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_trial_stays_attached_when_client_disconnects_just_after_charge(self):
        plan = self.proposal(shot())
        action_id = plan["actionId"]
        submit = self.scheduler.submit_many
        charged, resume = asyncio.Event(), asyncio.Event()

        async def pause_after_charge(*args, **kwargs):
            result = await submit(*args, **kwargs)
            charged.set()
            await resume.wait()
            return result

        async def generate():
            return await studio_actions.generate_take(
                action_id, 0, "video", plan["remainingCredits"], "trial-disconnect", self.user,
                expected_updated_at=plan["updatedAt"],
            )

        with patch.object(self.scheduler, "submit_many", side_effect=pause_after_charge):
            client = asyncio.create_task(generate())
            try:
                await asyncio.wait_for(charged.wait(), timeout=5)
                client.cancel()
            finally:
                resume.set()
            with self.assertRaises(asyncio.CancelledError):
                await client
        run_id = self.scheduler.tasks[0].run_id
        stored = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual([take["runId"] for take in stored.get("takes", [])], [run_id])
        replay = await generate()
        self.assertEqual(replay["shots"][0]["takes"][0]["id"], run_id)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.user), 500 - plan["remainingCredits"])

    async def test_a_failed_shot_retries_after_refund_even_with_an_active_sibling(self):
        plan = self.proposal(shot(), shot(title="收尾"))
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.user, expected_credits=plan["remainingCredits"])
        failed, active = (item["run"]["id"] for item in approved["shots"])
        main.agent_runs[failed].error = "post-tns check did not pass"
        self.finish_run(failed, "failed")
        await studio_actions.dispatch_plan(action_id)
        self.assertEqual(self.action(action_id)["payload"]["shots"][0]["runId"], failed)
        agent_service.maybe_refund_failed_run(main.agent_runs[failed])
        await studio_actions.dispatch_plan(action_id)
        first, second = self.action(action_id)["payload"]["shots"]
        self.assertNotEqual(first["runId"], failed)
        self.assertEqual(first["autoRetries"], 1)
        self.assertEqual(first["request"]["idea"], plan["shots"][0]["prompt"])
        self.assertEqual(second["runId"], active)
        self.assertEqual(self.balance(self.user), 500 - plan["remainingCredits"])

    async def test_old_plan_drops_an_unsubmitted_retry_above_the_new_cap(self):
        plan = self.proposal(shot())
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.user, expected_credits=plan["remainingCredits"])
        run_id = approved["shots"][0]["run"]["id"]
        main.agent_runs[run_id].error = "生成超时"
        self.finish_run(run_id, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[run_id])

        payload = self.action(action_id)["payload"]
        old_shot = payload["shots"][0]
        old_shot.update(autoRetries=31, attempt=31, outcome="failed", error="生成超时", settledRunId=run_id)
        studio_actions._stage_original_retry(old_shot)
        main.get_state_store().update_studio_action(action_id, payload=payload)

        await studio_actions.dispatch_plan(action_id)
        action = self.action(action_id)
        view = studio_actions.action_view(action, self.user)
        self.assertEqual(view["status"], "partial")
        self.assertEqual(view["shots"][0]["run"]["id"], run_id)
        self.assertEqual(view["shots"][0]["autoRetriesLeft"], 0)
        self.assertFalse(view["shots"][0]["retryPrepared"])
        self.assertEqual(action["payload"]["shots"][0]["autoRetries"], 31)
        self.assertEqual(self.balance(self.user), 500)

    async def test_visual_retake_respects_paid_limit_and_can_be_manually_overridden(self):
        plan = self.proposal(shot())
        action_id = plan["actionId"]
        price = plan["remainingCredits"]
        verdict = studio_media_review.Verdict(status="rejected", reason="2 秒附近出现明显多余手臂")

        async def wait_until(predicate):
            while not predicate():
                await asyncio.sleep(0.02)

        with patch.object(studio_media_review, "inspect_run", new=AsyncMock(return_value=verdict)) as review:
            approved = await studio_actions.approve(action_id, self.user, expected_credits=price, review_retries=1)
            first = approved["shots"][0]["run"]["id"]
            self.finish_run(first)
            await studio_actions.dispatch_plan(action_id)
            await asyncio.wait_for(wait_until(
                lambda: self.action(action_id)["payload"]["shots"][0]["runId"] not in {None, first}
            ), timeout=5)
            second = self.action(action_id)["payload"]["shots"][0]["runId"]
            self.finish_run(second)
            await studio_actions.dispatch_plan(action_id)
            await asyncio.wait_for(wait_until(lambda: self.action(action_id)["status"] == "partial"), timeout=5)
            self.assertEqual(review.await_count, 2)
        self.assertEqual(self.balance(self.user), 500 - 2 * price)
        view = studio_actions.action_view(self.action(action_id), self.user)
        self.assertEqual(view["shots"][0]["state"], "review_rejected")
        self.assertEqual(view["shots"][0]["qualityRetakes"], 1)
        chosen = await studio_actions.select_take(action_id, 0, second, self.user)
        self.assertEqual(chosen["status"], "completed")
        self.assertEqual(chosen["shots"][0]["preferredRunId"], second)

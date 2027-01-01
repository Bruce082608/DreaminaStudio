"""Managed work, real SQLite dispatch and local media. No external generation or inference."""
import asyncio
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from backend import agent_service, app_config, main, studio_actions, studio_agent, studio_quality
from backend.test_studio_agent import ScriptedModel, chat_body, stream_events, user_message
from backend.test_studio_director_autonomy import TINY_PNG
from backend import test_studio_delivery as delivery
from backend.test_studio_actions import shot
from backend.test_studio_followup import FollowUpTestBase, ScriptedFunctionModel


def verdict(index=1, failed=False, *, film=False):
    return {"status": "rejected" if failed else "passed", "score": 65 if failed else 96,
            "scope": "film" if film else "shot", "shot": index, "second": 2.1,
            "reason": "杯子穿模" if failed else "画面合格", "category": "integrity" if failed else "none",
            "verified": failed}


class ManagedProductionTest(FollowUpTestBase, unittest.IsolatedAsyncioTestCase):
    set_video = delivery.StudioDeliveryTest.set_video

    async def asyncSetUp(self):
        self.start_followup()
        self.store = main.get_state_store()
        self.store.set_studio_conversation_options(conversation_id=self.conversation_id, user_id=self.alice.id,
                                                    execution_mode="auto", reasoning_effort="high")
        self.vision = patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", True)
        self.vision.start()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver", headers={"Authorization": "Bearer " + main.create_auth_token(self.alice.email)})

    async def asyncTearDown(self):
        await self.client.aclose()
        self.vision.stop()
        self.stop_followup()

    def proposal(self, count=2):
        return dict(title="清晨", summary="两镜咖啡广告", direction={"cast": "红衣店员", "setting": "木桌在左"},
            shots=[shot(title=f"镜头{i+1}", prompt=f"店员走到木桌，第{i+1}个动作", acceptance=f"咖啡杯移动到位置{i+1}").model_dump()
                   for i in range(count)])

    async def managed(self, count=2, **options):
        args = self.proposal(count)
        view = studio_actions.propose_plan(self.alice, self.conversation_id, args["title"], args["summary"],
            [studio_actions.PlanShotInput(**item) for item in args["shots"]], brief="生成咖啡广告",
            auto_execute=True, managed_production=True, direction=studio_quality.Direction(**args["direction"]), **options)
        self.assertNotIn("error", view, view)
        return await studio_actions.approve(view["actionId"], self.alice, expected_credits=view["totalCredits"], automatic=True)

    def complete(self, rid):
        self.finish_run(rid)
        path = app_config.OUTPUTS_DIR / rid / "clip.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(("test-clip-" + rid).encode())
        self.set_video(rid, agent_service.local_path_to_output_url(path))
        return path

    async def settle(self, aid):
        await studio_actions.dispatch_plan(aid)
        async def idle():
            while any(key[0] == aid for key in studio_actions._review_tasks) or studio_actions.plan_is_busy(aid):
                await asyncio.sleep(.01)
        await asyncio.wait_for(idle(), 8)
        return self.action(aid)["payload"]

    async def test_local_agent_repeated_submissions_create_independent_plans(self):
        data = {**self.proposal(1), "brief": "生成一条咖啡馆视频", "requestId": str(uuid4())}
        endpoint = "/studio-agent/managed-plans"
        data["brief"] = "就照刚才那个想法来吧？好，开始！"
        response = await self.client.post(endpoint, json=data)
        self.assertEqual(response.status_code, 200, response.text)
        view = response.json()
        self.assertTrue(view.get("autoExecuted"), view)
        self.assertEqual(view["directorBook"]["cast"], "红衣店员")
        self.assertEqual(view["managedQuality"]["threshold"], 90)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.complete(view["shots"][0]["run"]["id"])
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict())):
            payload = await self.settle(view["actionId"])
        self.assertEqual(payload["events"][0]["type"], studio_actions.EVENT_ALL_SUCCEEDED)
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["画面已通过。"])), 1)
        self.assertTrue(self.action(view["actionId"])["payload"]["delivered"])
        repeated = await self.client.post(endpoint, json=data)
        self.assertNotEqual(repeated.json()["actionId"], view["actionId"])
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def send(self, text, steps):
        body = {**chat_body(self.conversation_id, [user_message(text, str(uuid4()))]),
                "executionMode": "auto", "qualityPolicy": "director-v1"}
        with patch.object(studio_agent, "build_model", lambda: ScriptedModel(steps).model()):
            response = await self.client.post("/studio-agent/chat", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        events = stream_events(response.text)
        self.assertFalse([e for e in events if e["type"] in {"error", "tool-output-error"}], events)
        return [e["output"] for e in events if e["type"] == "tool-output-available"]

    async def test_model_reply_is_not_rewritten_into_an_order(self):
        results = await self.send("制作一条咖啡馆视频", ["好的，我打算先设计一下。"])
        self.assertEqual(results, [])
        self.assertFalse(self.scheduler.tasks)

    async def test_explicit_draft_never_becomes_a_paid_production(self):
        await self.send("先不生成，只给我方案", ["这是你的方案。"])
        self.assertFalse(self.scheduler.tasks)

    async def test_repeated_storyboard_is_allowed_without_magic_words(self):
        args = self.proposal(1)
        args["shots"] *= 2
        response = await self.client.post("/studio-agent/managed-plans", json={
            **args, "brief": "制作咖啡馆宣传视频", "requestId": str(uuid4()),
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["autoExecuted"])
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_director_decides_camera_and_reviews_standalone_video(self):
        results = await self.send("生成一条咖啡视频", [
            ("ask_clarification", {"question": "需要什么运镜？", "options": [{"label": "推镜"}, {"label": "拉镜"}]}),
            "请选一个。",
        ])
        self.assertEqual(results[0]["question"], "需要什么运镜？")
        results = await self.send("推镜", [
            ("create_single_run", {"task_type": "text2video", "prompt": "咖啡杯蒸汽特写", "duration": 5,
                                   "model": "seedance2.0fast"}), "已开拍。",
        ])
        self.assertTrue(results[0]["autoExecuted"])
        plan = self.store.list_studio_actions(conversation_id=self.conversation_id)[0]
        self.assertTrue(plan["payload"]["review"]["enabled"])
        self.complete(plan["payload"]["shots"][0]["runId"])
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict(failed=True))):
            state = await self.settle(plan["id"])
        self.assertEqual(state["shots"][0]["qualityRetakes"], 1)
        self.assertEqual(state["shots"][0]["autoRetries"], 0)

    async def test_generated_reference_is_bound_before_managed_review(self):
        view = studio_actions.propose_plan(self.alice, self.conversation_id, "茶馆", "奉茶", [
            shot(task_type="image2video", image_ids=["asset:tea"]),
        ], auto_execute=True, managed_production=True, reference_images=[
            studio_actions.ReferenceImageInput(key="tea", title="茶杯", prompt="青釉茶杯"),
        ])
        aid = view["actionId"]
        await studio_actions.approve(aid, self.alice, phase="references", expected_credits=view["totalCredits"])
        before = self.action(aid)["payload"]["shots"][0]
        run = main.agent_runs[before["runId"]]
        path = app_config.OUTPUTS_DIR / run.id / "tea.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TINY_PNG)
        run.finalVideoUrl = agent_service.local_path_to_output_url(path)
        self.finish_run(run.id)
        state = await self.settle(aid)
        self.assertEqual(state["phase"], "video")
        video = state["shots"][1]
        self.assertEqual(video["request"]["imageIds"], [before["generatedReferenceId"]])
        self.complete(video["runId"])
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict())) as inspect:
            await self.settle(aid)
        self.assertEqual(inspect.await_args.args[-1], 1)

    async def test_whole_cut_rejects_only_bad_shot_and_rechecks_after_retake(self):
        view = await self.managed()
        aid = view["actionId"]
        first, second = [s["run"]["id"] for s in view["shots"]]
        self.complete(first)
        self.complete(second)
        inspect = AsyncMock(return_value=verdict())
        film = AsyncMock(side_effect=[verdict(2, True, film=True), verdict(film=True)])
        with patch.object(studio_quality, "review_shot", inspect), patch.object(studio_quality, "review_film", film):
            state = await self.settle(aid)
            a, b = state["shots"]
            self.assertEqual(a["runId"], first)
            self.assertNotEqual(b["runId"], second)
            self.assertEqual(b["qualityRetakes"], 1)
            self.assertEqual(b["autoRetries"], 0)
            self.assertEqual(b["history"][-1]["quality"]["scope"], "film")
            self.assertEqual(b["request"]["idea"], b["history"][-1]["prompt"])
            self.assertFalse(state["events"])
            self.complete(b["runId"])
            updated = await self.settle(aid)
            self.assertEqual(updated["filmReview"]["status"], "passed")
            self.assertEqual([e["type"] for e in updated["events"]], ["all_succeeded"])
            self.assertEqual(await self.run_director(ScriptedFunctionModel(["已验收。"])), 1)
            self.assertTrue(self.action(aid)["payload"]["delivered"])
        self.assertEqual(inspect.await_count, 3)
        self.assertEqual(film.await_count, 2)
        self.assertEqual(len(self.scheduler.tasks), 3)

    async def test_review_outage_survives_reload_without_new_debit(self):
        view = await self.managed(count=1)
        aid = view["actionId"]
        self.complete(view["shots"][0]["run"]["id"])
        with patch.object(studio_quality, "review_shot", AsyncMock(side_effect=TimeoutError())) as inspect:
            await self.settle(aid)
            state = await self.settle(aid)
            self.assertFalse(state["events"])
            self.assertEqual(state["shots"][0]["quality"]["status"], "unavailable")
            self.assertEqual(inspect.await_count, 1)
        state["shots"][0]["quality"]["retryAt"] = 0
        self.store.update_studio_action(aid, payload=state)
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict())):
            self.assertEqual((await self.settle(aid))["events"][0]["type"], "all_succeeded")
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_review_that_never_works_ends_and_delivers_as_unreviewed(self):
        view = await self.managed()
        aid = view["actionId"]
        for item in view["shots"]:
            self.complete(item["run"]["id"])
        film = AsyncMock()
        with patch.object(studio_quality, "review_shot", AsyncMock(side_effect=AttributeError("broken"))) as inspect, \
                patch.object(studio_quality, "review_film", film):
            for _ in range(studio_actions.MAX_REVIEW_FAILURES):
                state = await self.settle(aid)
                for item in state["shots"]:
                    if (item.get("quality") or {}).get("retryAt"):
                        item["quality"]["retryAt"] = 1
                self.store.update_studio_action(aid, payload=state)
            state = await self.settle(aid)
            self.assertEqual(inspect.await_count, 2 * studio_actions.MAX_REVIEW_FAILURES)
            self.assertEqual([s["outcome"] for s in state["shots"]], ["succeeded"] * 2)
            self.assertEqual([s["quality"]["status"] for s in state["shots"]], ["unavailable"] * 2)
            self.assertEqual(state["filmReview"]["status"], "unavailable")
            self.assertEqual([e["type"] for e in state["events"]], ["all_succeeded"])
            notice = studio_actions.describe_events(self.action(aid), state["events"])
            self.assertIn("画面验收通过 0 镜", notice)
            self.assertIn("2 镜未能完成画面审阅", notice)
            self.assertEqual(await self.run_director(ScriptedFunctionModel(["已交付。"])), 1)
        film.assert_not_called()
        self.assertTrue(self.action(aid)["payload"]["delivered"])
        self.assertEqual(self.action(aid)["status"], "completed")
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_plan_already_stuck_before_the_fix_ends_without_a_late_paid_verdict(self):
        view = await self.managed()
        aid = view["actionId"]
        for item in view["shots"]:
            self.complete(item["run"]["id"])
        with patch.object(studio_quality, "review_shot", AsyncMock(side_effect=AttributeError("broken"))):
            state = await self.settle(aid)
        for item in state["shots"]:
            item["quality"].update(checks=6, retryAt=1)
        self.store.update_studio_action(aid, payload=state)
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict(failed=True))) as inspect, \
                patch.object(studio_quality, "review_film", AsyncMock(return_value=verdict(2, True, film=True))) as film:
            state = await self.settle(aid)
        inspect.assert_not_called()
        film.assert_not_called()
        self.assertEqual([e["type"] for e in state["events"]], ["all_succeeded"])
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_budgeted_plan_still_reviews_but_does_not_charge_an_extra_take(self):
        view = await self.managed(count=1, delivery_only=True)
        self.complete(view["shots"][0]["run"]["id"])
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict(failed=True))):
            state = await self.settle(view["actionId"])
        self.assertEqual(state["shots"][0]["outcome"], "review_rejected")
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertFalse(state["events"])

    async def test_stop_during_review_fences_paid_retake(self):
        view = await self.managed(count=1)
        aid = view["actionId"]
        self.complete(view["shots"][0]["run"]["id"])
        async def inspect(*args):
            await studio_actions.stop_conversation_retries(self.conversation_id, self.alice)
            return verdict(failed=True)
        with patch.object(studio_quality, "review_shot", side_effect=inspect):
            state = await self.settle(aid)
        self.assertFalse(state["autopilot"]["enabled"])
        self.assertFalse(state["events"])
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_content_replacement_while_reviewing_does_not_charge_for_a_stale_defect(self):
        view = await self.managed(count=1)
        aid = view["actionId"]
        path = self.complete(view["shots"][0]["run"]["id"])
        async def replace_clip(*args):
            path.write_bytes(b"new bytes")
            return verdict(failed=True)
        with patch.object(studio_quality, "review_shot", side_effect=replace_clip):
            state = await self.settle(aid)
        self.assertFalse(state["events"])
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict())) as check:
            state = await self.settle(aid)
        self.assertEqual(check.await_count, 1)
        self.assertEqual(state["events"][0]["type"], "all_succeeded")
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_refunded_failure_of_quality_take_keeps_original_failure_retry_rules(self):
        view = await self.managed(count=1)
        aid = view["actionId"]
        self.complete(view["shots"][0]["run"]["id"])
        with patch.object(studio_quality, "review_shot", AsyncMock(return_value=verdict(failed=True))):
            state = await self.settle(aid)
        take = state["shots"][0]
        self.fail_run(take["runId"])
        agent_service.maybe_refund_failed_run(main.agent_runs[take["runId"]])
        retry = (await self.settle(aid))["shots"][0]
        self.assertEqual((retry["autoRetries"], retry["qualityRetakes"]), (1, 1))
        self.assertEqual(retry["request"], take["request"])
        self.assertEqual(len(self.scheduler.tasks), 3)

    async def test_switch_to_confirm_while_reviewing_preserves_original(self):
        view = await self.managed(count=1)
        aid = view["actionId"]
        self.complete(view["shots"][0]["run"]["id"])
        async def review(*args):
            self.store.set_studio_conversation_options(conversation_id=self.conversation_id, user_id=self.alice.id,
                                                       execution_mode="confirm", reasoning_effort="high")
            return verdict(failed=True)
        with patch.object(studio_quality, "review_shot", side_effect=review):
            state = await self.settle(aid)
        self.assertEqual(state["shots"][0]["outcome"], "review_rejected")
        self.assertEqual(len(self.scheduler.tasks), 1)


class VisualEvidenceTest(unittest.IsolatedAsyncioTestCase):
    def test_keyframe_checks_include_originals_without_changing_the_generation_order(self):
        reference = {"generatedReferenceId": "key", "request": {"imageIds": ["hero", "scene"]}}
        target = {"request": {"imageIds": ["key", "scene"]}}
        evidence = studio_quality.review_inputs({"shots": [reference, target]}, target)
        self.assertEqual(evidence["reviewSources"], ["hero"])
        self.assertEqual(target, {"request": {"imageIds": ["key", "scene"]}})

    def test_quality_defaults_use_available_native_tiers_and_respect_requested_resolution(self):
        choose = studio_quality.native_resolution
        self.assertEqual(choose(("720p", "1080p", "480p"), "拍摄旅行短片"), "1080p")
        self.assertEqual(choose(("720p", "1080p"), "只用 720p 生成"), "720p")
        self.assertEqual(choose(("2k", "4k"), "设计场景"), "4k")
        self.assertEqual(choose((), "使用模型默认"), "")

    def test_unsubstantiated_or_mislocated_failure_is_not_a_paid_rejection(self):
        scores = studio_quality.Scores(**{k: 75 for k in studio_quality.Scores.model_fields})
        report = studio_quality.Report(status="rejected", scores=scores, category="motion", reason="", second=3, shot=1)
        for changes in [{}, {"reason": "穿模", "second": 99}, {"reason": "穿模", "shot": 2}]:
            with self.assertRaises(ValueError):
                studio_quality._outcome(report.model_copy(update=changes), 1, 5)

    async def test_the_reviewer_reads_a_model_report(self):
        # Runs the real call path: it once used an API missing from production's Python 3.10.
        report = studio_quality.Report(status="passed", category="none", reason="", second=0, shot=1,
            scores=studio_quality.Scores(**{k: 96 for k in studio_quality.Scores.model_fields}))
        config = SimpleNamespace(enabled=True, api_key="k", base_url="http://test", model="m")
        with patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", True), \
                patch.object(studio_quality, "effective_studio_agent_config", return_value=config), \
                patch.object(studio_quality.inspiration_deepseek, "complete", AsyncMock(return_value=report.model_dump_json())):
            self.assertEqual(await studio_quality._judge(SimpleNamespace(), False, {}, [("片段", b"data")]), report)

    async def test_gateway_review_never_falls_back_to_another_provider(self):
        with patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", True), \
                patch.object(studio_quality.studio_gateway, "available_settings", side_effect=ValueError("closed")), \
                patch.object(studio_quality.inspiration_deepseek, "complete", AsyncMock()) as normal:
            with self.assertRaises(ValueError):
                await studio_quality._judge(SimpleNamespace(), True, {}, [("片段", b"data")])
            normal.assert_not_called()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    async def test_real_frames_recheck_the_timestamp_before_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rid" / "clip.mp4"
            path.parent.mkdir()
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=128x96:r=12:d=5",
                            "-c:v", "mpeg4", str(path)], check=True, timeout=10)
            run = SimpleNamespace(id="rid", finalVideoUrl="test", scenes=[])
            ratings = {k: 98 for k in studio_quality.Scores.model_fields}
            result = studio_quality.Report(status="rejected", reason="2 秒时画面主体变形", category="integrity",
                                           scores=studio_quality.Scores(**ratings), shot=1, second=2.0)
            with patch.object(app_config, "OUTPUTS_DIR", Path(tmp)), patch.object(studio_quality, "output_url_to_local_path", return_value=path), \
                    patch.object(studio_quality, "_judge", AsyncMock(return_value=result)) as inspect:
                outcome = await studio_quality.review_shot(SimpleNamespace(id="u"), False, {},
                    {"title": "测试", "request": {"idea": "连续运动"}}, run, 1)
                self.assertTrue(outcome["verified"])
                self.assertEqual(outcome["frames"], 10)
                self.assertEqual(inspect.await_count, 2)
                self.assertLessEqual(len(inspect.await_args_list[0].args[-1]), 12)
                self.assertTrue(any("2.00秒" in label for label, _ in inspect.await_args.args[-1]))

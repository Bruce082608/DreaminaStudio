"""Paid conversion scope via /studio-agent/chat, synthetic outputs and isolated SQLite."""
import unittest
from unittest.mock import patch

from backend import agent_service, follow_up_service, main, novel_provider, studio_actions, video_service
from backend import test_director_paid_intent as chat
from backend import test_studio_actions as fixture
from backend import test_studio_director_autonomy as autonomy
from backend.dreamina_capabilities import NOVEL_DRAFT_MODEL
from backend.routes import studio_agent_routes


class DirectorConversionScopeTest(fixture.StudioActionTestBase, unittest.TestCase):
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    tearDown = fixture.ActionApiTest.tearDown
    send = chat.DirectorPaidIntentTest.send
    assert_charges = chat.DirectorPaidIntentTest.assert_charges
    turn = 0
    conversation = "conv-conversion"

    def setUp(self):
        fixture.ActionApiTest.setUp(self)
        self.store = main.get_state_store()
        for check in ("assert_provider_ready", "assert_model_available"):
            active = patch.object(follow_up_service, check)
            active.start()
            self.addCleanup(active.stop)

    def video(self, name, *, owner=None, draft=False, status="completed"):
        extra = {"model": NOVEL_DRAFT_MODEL, "resolution": "480p"} if draft else {}
        run = autonomy.DirectorAutonomyWorkflowTest._create_stored_video_run(
            self, name, owner or self.alice, status=status, **extra,
        )
        if draft:
            self.store.ensure_jimeng_account({
                "id": "fake", "displayName": "Fake", "homeDir": str(self.data_dir), "tokenPoolFile": "unused",
                "novelLoginState": "logged_in",
            })
            shot = main.shots_db[run.scenes[0].id]
            shot.accountId = "novel:fake"
            shot.externalTaskId = novel_provider.encode_task_ref("900001", f"ds/{name}/sample")
            agent_service.persist_runtime_state(run)
        return run

    def convert(self, text, run, *, kind="upscale", resolution="1080p", mode="fast", quote_only=False):
        tool = {"run_id": run.id, "kind": kind, "quote_only": quote_only}
        if kind == "upscale":
            tool.update(resolution=resolution, mode=mode)
        output, = self.send(text, ("create_run_follow_up", tool))
        return output

    def assert_unpaid(self, reply):
        self.assertTrue(reply.get("requiresConfirmation"), reply)
        self.assertIn("未扣费", reply["error"])
        self.assert_charges(0)
        self.assertEqual(self.balance(self.alice), 500)

    def assert_paid(self, reply, expected):
        self.assertTrue(reply.get("autoExecuted"), reply)
        self.assertEqual(reply["sourceRunId"], expected.id)
        self.assert_charges(1)
        child = self.store.get_agent_run(self.scheduler.tasks[0].run_id)
        self.assertEqual(child["sourceRunId"], expected.id)
        self.assertEqual(self.balance(self.alice), 500 - child["creditCost"])
        return child

    def test_latest_uses_owner_submission_order_even_if_old_run_was_edited(self):
        old = self.video("agent-old")
        latest = self.video("agent-latest")
        self.video("agent-other", owner=self.bob)
        autonomy.DirectorAutonomyWorkflowTest._create_stored_image_run(self, "agent-image", self.alice)
        old.updatedAt = latest.createdAt + 0.0001
        agent_service.persist_runtime_state(old)
        main.agent_runs.pop(latest.id)
        text = "请把最新视频超分到1080p，快速模式"
        self.assert_unpaid(self.convert(text, old, quote_only=True))
        self.assert_paid(self.convert(text, latest), latest)

    def test_unfinished_or_failed_latest_does_not_select_an_older_video(self):
        old = self.video("agent-old")
        for status in ("generating", "failed"):
            self.video("agent-" + status, status=status)
            self.assert_unpaid(self.convert("把最新一条视频超分到1080P", old, quote_only=True))

    def test_model_cannot_choose_a_higher_price_than_the_requested_target_or_mode(self):
        source = self.video("agent-source")
        for text, resolution, mode in (
            ("请直接超分到1080P", "4k", "fast"),
            ("把这条视频超分到2K，使用标准版", "2k", "cinema"),
            ("请超分到4K", "4k", "cinema"),
            ("请直接超分到2K或4K", "4k", "fast"),
            ("请直接超分到8K", "4k", "fast"),
            ("请超分到4K，不要影院版", "4k", "cinema"),
        ):
            with self.subTest(text=text):
                self.assert_unpaid(self.convert(text, source, resolution=resolution, mode=mode, quote_only=True))
        missing = self.convert("请直接超分", source, resolution="4k", mode="cinema", quote_only=True)
        self.assert_unpaid(missing)
        self.assertEqual(missing["resolution"], "4k")
        child = self.assert_paid(self.convert(
            "请把这条720p视频超分到２Ｋ，标准版", source, resolution="2k", mode="standard",
        ), source)
        self.assertEqual((child["resolution"], child["upscaleMode"]), ("2k", "standard"))

    def test_multiple_sources_require_a_target_and_an_exact_id_can_pick_the_older_one(self):
        older = self.video("agent-real-1")
        newer = self.video("agent-real-12")
        self.assert_unpaid(self.convert("请超分到4k，影院版", older, resolution="4k", mode="cinema", quote_only=True))
        self.assert_unpaid(self.convert("请把 agent-real-12 超分到1080p", older, quote_only=True))
        child = self.assert_paid(self.convert(
            f"请把 {older.id} 超分到4K，影院版", older, resolution="4k", mode="cinema",
        ), older)
        self.assertEqual(child["upscaleMode"], "cinema")
        self.assertNotEqual(child["sourceRunId"], newer.id)

    def test_other_account_cannot_be_selected_even_by_exact_id(self):
        other = self.video("agent-bob", owner=self.bob)
        denied = self.convert(f"请把 {other.id} 超分到1080p", other)
        self.assertIn("error", denied)
        self.assert_charges(0)
        self.assertEqual(self.balance(self.bob), 500)

    def test_excluded_source_or_version_is_not_permission(self):
        self.video("agent-earlier")
        target = self.video("agent-current")
        self.assert_unpaid(self.convert("别选最新那条，请超分到1080p", target, quote_only=True))
        self.assert_unpaid(self.convert("不要用 agent-current，请超分到1080p", target, quote_only=True))
        self.assert_unpaid(self.convert("请把最新视频超分到1080p，非影院版", target, mode="cinema", quote_only=True))

    def test_implicit_source_must_match_this_conversation_selected_take(self):
        selected = self.video("agent-selected")
        attempt = self.video("agent-original")
        other = self.video("agent-foreign")
        for run, cid in ((selected, self.conversation), (other, "conv-other")):
            aid = "act-" + run.id
            self.store.create_studio_conversation(conversation_id=cid, user_id=self.alice.id, title="样例")
            self.store.create_studio_action(
                action_id=aid, user_id=self.alice.id, conversation_id=cid,
                kind=studio_actions.KIND_PLAN, status=studio_actions.STATUS_COMPLETED,
                payload={"shots": [{"index": 0, "runId": attempt.id, "preferredRunId": run.id}]},
            )
            run.idempotencyKey = f"studio-plan:{aid}:0"
            agent_service.persist_runtime_state(run)
        self.assert_unpaid(self.convert("请把这条视频超分到1080p", other, quote_only=True))
        self.assert_unpaid(self.convert("请把这条视频超分到1080p", attempt, quote_only=True))
        self.assert_paid(self.convert("请把这条视频超分到1080p", selected), selected)

    def test_latest_sample_does_not_charge_for_an_older_final_node(self):
        old = self.video("agent-sample-a", draft=True)
        latest = self.video("agent-sample-b", draft=True)
        self.video("agent-ordinary")
        self.assert_unpaid(self.convert("请把最新样片转正片", old, kind="finalize", quote_only=True))
        self.assert_unpaid(self.convert("请把最新样片转正片，要4k", latest, kind="finalize", quote_only=True))
        child = self.assert_paid(self.convert("请把最新样片转正片", latest, kind="finalize"), latest)
        self.assertEqual((child["taskType"], child["resolution"]), ("video_finalize", "1080p"))

    def test_latest_video_does_not_mean_an_earlier_convertible_sample(self):
        old = self.video("agent-old-sample", draft=True)
        self.video("agent-latest-video")
        self.assert_unpaid(self.convert("请把最新视频转正片", old, kind="finalize", quote_only=True))

    def test_scene_description_is_not_authorization_for_cinema_pricing(self):
        source = self.video("agent-scene")
        text = "把影院门口那条视频超分到1080p"
        self.assert_unpaid(self.convert(text, source, mode="cinema", quote_only=True))
        self.assert_paid(self.convert(text, source), source)

    def test_new_result_during_reply_can_be_used_immediately(self):
        self.video("agent-before")
        stream = chat.ScriptedModel.stream

        async def delayed(model, *args, **kwargs):
            if not model.seen_messages:
                self.video("agent-after")
            async for event in stream(model, *args, **kwargs):
                yield event

        with patch.object(chat.ScriptedModel, "stream", delayed):
            output, = self.send("请把最新视频超分到1080p", (
                "create_run_follow_up", {"run_id": "agent-after", "kind": "upscale", "resolution": "1080p"},
            ))
        self.assertEqual(output["sourceRunId"], "agent-after")
        self.assert_charges(1)

    def test_video_created_during_model_response_cannot_be_silently_selected(self):
        old = self.video("agent-existing")
        quote = follow_up_service.quote_follow_up

        def during_quote(*args, **kwargs):
            if "agent-later" not in main.agent_runs:
                self.video("agent-later")
            return quote(*args, **kwargs)

        with patch.object(follow_up_service, "quote_follow_up", side_effect=during_quote):
            self.assert_paid(self.convert("请把最新视频超分到1080p", old), old)

    def remove_during_reply(self, target):
        stream = chat.ScriptedModel.stream

        async def delayed(model, *args, **kwargs):
            if not model.seen_messages:
                video_service.delete_run(target.id, self.alice, own_only=True)
            async for event in stream(model, *args, **kwargs):
                yield event

        return patch.object(chat.ScriptedModel, "stream", delayed)

    def test_removed_latest_video_does_not_retarget_an_older_video(self):
        old = self.video("agent-older")
        latest = self.video("agent-latest")
        text = "请把最新视频超分到1080p"
        with self.remove_during_reply(latest):
            self.assert_unpaid(self.convert(text, old, quote_only=True))
        # A new request observes the updated history.
        self.assert_paid(self.convert(text, old), old)

    def test_removed_latest_sample_does_not_retarget_an_older_sample(self):
        old = self.video("agent-older", draft=True)
        latest = self.video("agent-latest", draft=True)
        self.video("agent-not-sample")
        with self.remove_during_reply(latest):
            self.assert_unpaid(self.convert("请把最新样片转正片", old, kind="finalize", quote_only=True))

    def test_ambiguous_video_cannot_become_implicit_by_deleting_another(self):
        old = self.video("agent-older")
        latest = self.video("agent-latest")
        with self.remove_during_reply(old):
            self.assert_unpaid(self.convert("请超分到1080p", latest, quote_only=True))

    def selected_video_plan(self):
        original = self.video("agent-original")
        replacement = self.video("agent-replacement")
        self.store.create_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id, title="选择")
        payload = {"shots": [{"index": 0, "runId": original.id, "preferredRunId": original.id}]}
        self.store.create_studio_action(
            action_id="act-scope", user_id=self.alice.id, conversation_id=self.conversation,
            kind=studio_actions.KIND_PLAN, status=studio_actions.STATUS_COMPLETED, payload=payload,
        )

        def replace():
            payload["shots"][0]["preferredRunId"] = replacement.id
            self.assertTrue(self.store.update_studio_action("act-scope", payload=payload))

        return original, replacement, replace

    def test_can_use_selection_made_during_history_loading(self):
        _, newer, replace = self.selected_video_plan()
        load = studio_agent_routes.load_history

        def delayed(*args):
            replace()
            return load(*args)

        with patch.object(studio_agent_routes, "load_history", delayed):
            self.assert_paid(self.convert("请把这条视频超分到1080p", newer), newer)

    def test_explicit_run_remains_selected_when_plan_preference_changes(self):
        original, newer, replace = self.selected_video_plan()
        submit = follow_up_service.create_follow_up_run

        async def delayed(*args, **kwargs):
            replace()
            return await submit(*args, **kwargs)

        text = "请把这条视频超分到1080p"
        with patch.object(follow_up_service, "create_follow_up_run", delayed):
            output = self.convert(text, original)
        self.assert_paid(output, original)
        self.assertNotEqual(output["sourceRunId"], newer.id)

    def test_conversation_switch_to_confirm_during_quote_prevents_charging(self):
        source = self.video("agent-before-switch")
        quote = follow_up_service.quote_follow_up

        def switch(*args, **kwargs):
            self.store.set_studio_conversation_options(
                conversation_id=self.conversation, user_id=self.alice.id,
                reasoning_effort="high", execution_mode="confirm",
            )
            return quote(*args, **kwargs)

        with patch.object(follow_up_service, "quote_follow_up", side_effect=switch):
            self.assert_unpaid(self.convert("请把最新视频超分到1080p", source))

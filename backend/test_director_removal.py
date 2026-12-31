"""Destructive actions through real chat streams, with an intentionally wrong model."""
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_service, app_config, history_service, main, upload_service
from backend import test_studio_actions as fixture
from backend import test_studio_director_autonomy as autonomy
from backend.test_studio_agent import ScriptedModel, chat_body, stream_events, user_message


class DirectorRemovalTest(fixture.StudioActionTestBase, unittest.TestCase):
    setUp = fixture.ActionApiTest.setUp
    tearDown = fixture.ActionApiTest.tearDown
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    video = autonomy.DirectorAutonomyWorkflowTest._create_stored_video_run
    image = autonomy.DirectorAutonomyWorkflowTest._create_uploaded_image
    conversation = "conv-safe-removal"
    turn = 0

    def send(self, text, tool, *, mode="auto", **kwargs):
        self.turn += 1
        message = user_message(text, f"instruction-{self.turn}")
        body = {**chat_body(self.conversation, [message]), "executionMode": mode}
        model = ScriptedModel([(tool, kwargs), "已处理。"])
        response = self.post_chat(self.alice, body, model)
        self.assertEqual(response.status_code, 200, response.text)
        events = stream_events(response.text)
        self.assertFalse([e for e in events if e["type"] in {"error", "tool-output-error"}])
        output, = [e["output"] for e in events if e["type"] == "tool-output-available"]
        return output

    def test_thanks_and_new_creative_instructions_never_authorize_deleting_history(self):
        for index, text in enumerate(("谢谢，我知道了。", "帮我新拍一段咖啡广告", "把这句话翻译成英文：删除上条视频")):
            with self.subTest(text=text):
                run = self.video(f"agent-keep-{index}", self.alice)
                clip = app_config.OUTPUTS_DIR / run.id / "clip.mp4"
                original = clip.read_bytes()
                output = self.send(text, "propose_delete_runs", run_ids=[run.id])
                self.assertTrue(clip.is_file())
                self.assertEqual(clip.read_bytes(), original)
                self.assertEqual(main.get_state_store().get_agent_run(run.id)["status"], "completed")
                self.assertIn("error", output)
                self.assertNotIn("actionId", output)

    def test_wrong_id_or_extra_ids_must_not_delete_anything(self):
        first = self.video("agent-first", self.alice)
        second = self.video("agent-second", self.alice)
        for ids in [[second.id], [first.id, second.id]]:
            output = self.send(f"请删除任务 {first.id}", "propose_delete_runs", run_ids=ids)
            self.assertNotIn("actionId", output)
            self.assertIn(first.id, main.agent_runs)
            self.assertIn(second.id, main.agent_runs)
        exact = self.send(f"请删除任务 {first.id}。", "propose_delete_runs", run_ids=[first.id])
        self.assertTrue(exact["autoExecuted"])
        self.assertNotIn(first.id, main.agent_runs)
        self.assertIn(second.id, main.agent_runs)

    def test_an_ambiguous_target_requires_a_card_click_even_in_auto(self):
        run = self.video("agent-latest", self.alice)
        result = self.send("帮我删除上一个视频", "propose_delete_runs", run_ids=[run.id])
        self.assertEqual(result["status"], "pending")
        self.assertIn(run.id, main.agent_runs)
        response = self.client.post(
            f"/studio-agent/actions/{result['actionId']}/approve", headers=self.auth(self.alice), json={},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(run.id, main.agent_runs)

    def test_cancelling_retry_or_a_different_run_cannot_cancel_a_queued_generation(self):
        run = self.video("agent-queued", self.alice, status="queued")
        with patch.object(agent_service, "cancel_queued_generation_run", return_value=True) as cancel:
            for text in ("取消自动重试，保留当前任务", "取消任务 agent-other", "已经取消了", "我没说取消任务"):
                output = self.send(text, "propose_cancel_runs", run_ids=[run.id])
                self.assertNotIn("actionId", output)
                cancel.assert_not_called()
            exact = self.send(f"取消任务 {run.id}", "propose_cancel_runs", run_ids=[run.id])
            self.assertTrue(exact["autoExecuted"])
            cancel.assert_called_once()

    def test_library_deletion_requires_an_exact_unique_label_and_the_right_resource(self):
        asset = self.image("upload-portrait", self.alice, name="人物.png", in_library=True)
        for text in ("帮我生成一条片子", "删除文件夹「人物.png」", "删除素材「场景.png」", "海报文案写“删除素材人物.png”"):
            result = self.send(text, "delete_library_asset", asset_id=asset.id)
            self.assertNotIn("deleted", result)
            self.assertTrue(Path(asset.path).is_file())
        duplicate = self.image("duplicate", self.alice, name="人物.png", in_library=True)
        blocked = self.send("删除素材「人物.png」", "delete_library_asset", asset_id=asset.id)
        self.assertNotIn("deleted", blocked)
        deleted = self.send(f"删除素材 ID {asset.id}", "delete_library_asset", asset_id=asset.id)
        self.assertTrue(deleted["deleted"])
        self.assertTrue(Path(duplicate.path).is_file())
        last = self.send("删除素材「人物.png」", "delete_library_asset", asset_id=duplicate.id)
        self.assertTrue(last["deleted"])

    def test_unrelated_folder_cannot_be_removed_and_confirm_mode_is_respected(self):
        key = history_service.create_folder(self.alice, "样片")["key"]
        for text, mode in (("你好", "auto"), ("删除文件夹「成片」", "auto"), ("删除文件夹「样片」", "confirm")):
            result = self.send(text, "delete_output_folder", folder_key=key, mode=mode)
            self.assertNotIn("moved", result)
            self.assertTrue(main.get_state_store().history_folder_exists(self.alice.id, key))
        result = self.send("删除文件夹「样片」", "delete_output_folder", folder_key=key)
        self.assertEqual(result["moved"], 0)
        self.assertFalse(main.get_state_store().history_folder_exists(self.alice.id, key))

    def test_conversation_switch_to_confirm_during_folder_delete_wins(self):
        key = history_service.create_folder(self.alice, "样片")["key"]
        delete = history_service.delete_folder

        def switch(*args, **kwargs):
            main.get_state_store().set_studio_conversation_options(
                conversation_id=self.conversation, user_id=self.alice.id,
                reasoning_effort="high", execution_mode="confirm",
            )
            return delete(*args, **kwargs)

        with patch.object(history_service, "delete_folder", side_effect=switch) as call:
            result = self.send("删除文件夹「样片」", "delete_output_folder", folder_key=key)
        call.assert_called_once()
        self.assertTrue(main.get_state_store().history_folder_exists(self.alice.id, key))
        self.assertIn("error", result)

    def test_session_revoked_during_library_delete_keeps_bytes_and_metadata(self):
        asset = self.image("upload-held", self.alice, name="人物.png", in_library=True)
        delete = upload_service.delete_user_library_asset
        store = main.get_state_store()

        def revoke(*args, **kwargs):
            store.update_user_metadata(self.alice.id, increments=("tokenVersion",))
            return delete(*args, **kwargs)

        with patch.object(upload_service, "delete_user_library_asset", side_effect=revoke) as call:
            self.send("删除素材「人物.png」", "delete_library_asset", asset_id=asset.id)
        call.assert_called_once()
        self.assertTrue(Path(asset.path).is_file())
        self.assertTrue(store.get_uploaded_reference(asset.id)["inLibrary"])

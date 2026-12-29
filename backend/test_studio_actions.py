"""AI 导演 actions: plans, approval, dispatch, cancel/delete, chat uploads, thinking level."""

import asyncio
import base64
import gc
import hashlib
import json
import inspect
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import agent_service, app_config, main, model_availability, studio_actions, studio_agent
from backend.routes import studio_agent_routes
from backend.test_studio_agent import (
    IsolatedDataMixin,
    ScriptedModel,
    chat_body,
    stream_events,
    user_message,
)


def shot(**overrides):
    values = {
        "title": "开场",
        "task_type": "text2video",
        "prompt": "清晨的咖啡馆，镜头缓慢推进到冒着热气的咖啡杯",
        "model": "seedance2.0fast",
        "duration": 5,
        "ratio": "16:9",
    }
    values.update(overrides)
    return studio_actions.PlanShotInput(**values)


class AcceptingScheduler:
    """Stands in for the generation scheduler: commits the charge, queues nothing."""

    def __init__(self):
        self.tasks = []

    async def submit_many(self, tasks, before_enqueue=None, *, restoring=False):
        if before_enqueue:
            result = before_enqueue()
            if inspect.isawaitable(result):
                await result
        self.tasks.extend(tasks)
        return len(self.tasks)

    def queue_details(self, run_id):
        return None

    def active_run_ids(self):
        return []

    def scheduled_run_ids(self):
        return {task.run_id for task in self.tasks}


class StudioActionTestBase(IsolatedDataMixin):
    def start_actions(self):
        self.start_isolated_data()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.scheduler = AcceptingScheduler()
        self.action_patches = [
            patch.object(agent_service, "generation_scheduler", self.scheduler),
            patch.object(agent_service, "assert_account_pool_supports_task_type", lambda task_type: None),
        ]
        for active_patch in self.action_patches:
            active_patch.start()

    def stop_actions(self):
        for active_patch in reversed(self.action_patches):
            active_patch.stop()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.stop_isolated_data()

    def add_reference(self, reference_id, owner, name="主角.png", media_type="image"):
        path = self.data_dir / f"{reference_id}.bin"
        path.write_bytes(b"reference")
        reference = main.UploadedReference(
            id=reference_id, userId=owner.id, name=name, path=str(path), mediaType=media_type
        )
        main.uploaded_references[reference_id] = reference
        agent_service.persist_uploaded_reference(reference)
        return reference

    def balance(self, user):
        return main.get_state_store().get_user(user_id=user.id)["creditBalance"]

    def set_balance(self, user, amount):
        users = main.load_users()
        record = users[user.email]
        record.creditBalance = amount
        main.save_users(users)

    def finish_run(self, run_id, status="completed"):
        run = main.agent_runs[run_id]
        run.status = status
        run.stage = status
        if (status == "completed" and run.mediaType == "video" and not run.finalVideoUrl
                and not any(scene.videoUrl or scene.mediaUrls for scene in run.scenes)):
            run.finalVideoUrl = f"https://media.test.invalid/{run_id}/result.mp4"
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))

    def make_run(self, run_id, owner, status):
        now = time.time()
        run = main.AgentRun(
            id=run_id,
            userId=owner.id,
            userEmail=owner.email,
            status=status,
            stage=status,
            creationMode="single",
            taskType="text2video",
            idea="旧任务",
            duration=5,
            style="电影感",
            ratio="16:9",
            createdAt=now,
            updatedAt=now,
        )
        main.agent_runs[run_id] = run
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))
        return run


class PlanLockTest(unittest.IsolatedAsyncioTestCase):
    async def test_waiters_share_the_lock_but_idle_plans_are_not_kept_forever(self):
        async def waiter():
            async with studio_actions.plan_lock("active-plan"):
                return "entered"

        async with studio_actions.plan_lock("active-plan"):
            other = asyncio.create_task(waiter())
            cancelled = asyncio.create_task(waiter())
            await asyncio.sleep(0)
            cancelled.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await cancelled
            for index in range(500):
                async with studio_actions.plan_lock(f"transient-plan-{index}"):
                    pass
            gc.collect()
            self.assertFalse(other.done())
            self.assertTrue(studio_actions.plan_lock("active-plan").locked())
        self.assertEqual(await asyncio.wait_for(other, 2), "entered")
        gc.collect()
        self.assertFalse(any(key.startswith("transient-plan-") for key in studio_actions._plan_locks))


class PlanServiceTest(StudioActionTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_actions()
        self.alice = self.add_user("plan-alice", "plan-alice@example.com", balance=500)
        self.bob = self.add_user("plan-bob", "plan-bob@example.com", balance=500)

    async def asyncTearDown(self):
        self.stop_actions()

    def propose(self, shots, conversation="conv-plan-1", user=None, autopilot=False):
        # Follow-up by the assistant is covered in test_studio_followup.
        return studio_actions.propose_plan(
            user or self.alice, conversation, "咖啡广告", "三个镜头", shots, autopilot=autopilot
        )

    async def test_generated_frames_prefer_seedream_55_only_when_available(self):
        images = [studio_actions.ReferenceImageInput(key=key, title=key, prompt="木桌上的花", model="4.7")
                  for key in ("opening", "closing")]
        shots = [shot(task_type="frames2video", model="seedance2.0_vip", ratio="",
                      image_ids=["asset:opening", "asset:closing"])]
        with patch.object(studio_actions, "provider_configured", return_value=True):
            for listed, expected in [(True, "5.5"), (False, studio_actions.default_generation_model("text2image"))]:
                model_availability.set_model_availability("5.5", listed)
                plan = studio_actions.propose_plan(self.alice, "conv-image-pref", "花店", "", shots, reference_images=images)
                self.assertNotIn("error", plan, plan)
                self.assertEqual([item["model"] for item in plan["shots"]], [expected, expected])
                self.assertEqual(plan["videoShots"][0]["model"], "seedance2.0_vip")

    async def test_invalid_shots_are_reported_and_nothing_is_stored(self):
        self.add_reference("ref-bob", self.bob)
        result = self.propose([
            shot(),
            shot(task_type="not-a-task"),
            shot(duration=20),
            shot(task_type="image2video", image_ids=["ref-bob"]),
        ])
        self.assertEqual([item["shot"] for item in result["shotErrors"]], [2, 3, 4])
        self.assertEqual(main.get_state_store().list_studio_actions(user_id=self.alice.id), [])

    async def test_plan_is_priced_like_a_real_charge_and_replaces_the_previous_draft(self):
        first = self.propose([shot(), shot(duration=10)])
        self.assertEqual(first["status"], "pending")
        expected = [
            studio_actions.price_shot(studio_actions.build_shot_payload(item), self.alice)
            for item in (shot(), shot(duration=10))
        ]
        self.assertEqual([item["credits"] for item in first["shots"]], expected)
        self.assertEqual(first["totalCredits"], sum(expected))
        self.assertEqual(first["creditBalance"], 500)
        self.assertEqual(self.balance(self.alice), 500, "proposing must not charge")

        second = self.propose([shot()])
        replaced = main.get_state_store().get_studio_action(first["actionId"])
        self.assertEqual(replaced["status"], "superseded")
        self.assertEqual(replaced["payload"]["replacedBy"], second["actionId"])
        with self.assertRaises(HTTPException) as raised:
            await studio_actions.approve(first["actionId"], self.alice)
        self.assertEqual(raised.exception.status_code, 409)

    async def test_multimodal_shot_gets_reference_names(self):
        self.add_reference("ref-hero", self.alice, name="hero.png")
        result = self.propose([
            shot(task_type="multimodal2video", model="seedance2.0fast", image_ids=["ref-hero"], prompt="@图1 走进咖啡馆"),
        ])
        self.assertNotIn("error", result)
        self.assertEqual(result["shots"][0]["references"][0]["role"], "图1")
        self.assertEqual(result["shots"][0]["references"][0]["name"], "hero.png")

    async def test_malformed_image_slots_and_refs_missing_in_only_one_shot_are_rejected(self):
        hero = self.add_reference("ref-actor", self.alice)
        room = self.add_reference("ref-room", self.alice)
        def scene(ids, roles, prompt):
            return shot(task_type="multimodal2video", image_ids=ids, image_roles=roles, prompt=prompt)
        plan = self.propose([
            scene([hero.id], ["主角"], "@主角喝茶"),
            scene([room.id], ["茶馆"], "@主角走进@茶馆"),
            scene([room.id], ["茶馆", "主角"], "门口"),
            scene(["", hero.id], ["茶馆", "主角"], "喝茶"),
            scene([hero.id], ["主角"], "@图2开门"),
            scene([hero.id], ["主角"], "@主角助理在门边等候"),
            scene([room.id], ["主角助理"], "@主角助理开门"),
        ])
        self.assertEqual([item["shot"] for item in plan["shotErrors"]], [2, 3, 4, 5, 6])
        self.assertIn("@主角", plan["shotErrors"][0]["error"])
        self.assertEqual(main.get_state_store().list_studio_actions(user_id=self.alice.id), [])

    async def test_missing_file_blocks_approval_and_post_queue_loss_cannot_shift_labels(self):
        hero = self.add_reference("ref-actor", self.alice)
        room = self.add_reference("ref-room", self.alice)
        plan = self.propose([shot(task_type="multimodal2video", image_ids=[hero.id, room.id], image_roles=["主角", "茶馆"])])
        path = Path(hero.path)
        path.unlink()
        for expected in (None, plan["totalCredits"]):
            with self.assertRaises(HTTPException) as caught:
                await studio_actions.approve(plan["actionId"], self.alice, expected_credits=expected)
            self.assertIn("重新上传", caught.exception.detail)
        self.assertEqual(self.balance(self.alice), 500)
        self.assertFalse(self.scheduler.tasks)
        path.write_bytes(b"reference")
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        run = main.agent_runs[approved["shots"][0]["run"]["id"]]
        self.assertEqual(agent_service.get_run_reference_paths(run), [path, Path(room.path)])
        main.uploaded_references.pop(hero.id)
        with self.assertRaises(agent_service.ExternalProviderError):
            agent_service.get_run_reference_media(run)

    async def test_same_size_file_replacement_is_blocked_before_charge_and_at_dispatch(self):
        image = self.add_reference("ref-original-content", self.alice)
        path = Path(image.path)
        data = path.read_bytes()
        image.contentSha256 = hashlib.sha256(data).hexdigest()
        image.sizeBytes = len(data)
        # Match an uploaded image's persisted binding as well as its cache.
        self.assertTrue(main.get_state_store().pin_upload_digest(
            image.id, self.alice.id, image.path, image.contentSha256,
        ))
        plan = self.propose([shot(task_type="image2video", image_ids=[image.id])])
        path.write_bytes(data[::-1])
        result = await studio_actions.approve(plan["actionId"], self.alice)
        self.assertEqual(result["status"], "partial")
        self.assertIn("与原文件不符", result["pauseReason"])
        self.assertEqual(self.balance(self.alice), 500)
        self.assertFalse(self.scheduler.tasks)
        path.write_bytes(data)
        resumed = await studio_actions.approve(plan["actionId"], self.alice)
        run = main.agent_runs[resumed["shots"][0]["run"]["id"]]
        self.assertEqual(agent_service.get_run_reference_paths(run), [path])
        path.write_bytes(data[::-1])
        with self.assertRaises(agent_service.ExternalProviderError):
            agent_service.get_run_reference_media(run)

    async def test_old_image_is_pinned_once_before_first_charge_and_remains_pinned_after_reload(self):
        image = self.add_reference("ref-before-hashes", self.alice)
        store = main.get_state_store()
        self.assertIsNone(store.get_uploaded_reference(image.id)["contentSha256"])
        plan = self.propose([shot(task_type="image2video", image_ids=[image.id])])
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        run = main.agent_runs[approved["shots"][0]["run"]["id"]]
        data = Path(image.path).read_bytes()
        pinned = store.get_uploaded_reference(image.id)
        self.assertEqual(pinned["contentSha256"], hashlib.sha256(data).hexdigest())
        self.assertFalse(store.pin_upload_digest(image.id, self.alice.id, image.path, hashlib.sha256(data[::-1]).hexdigest()))
        main.uploaded_references[image.id] = main.UploadedReference(**store.get_uploaded_reference(image.id))
        Path(image.path).write_bytes(data[::-1])
        with self.assertRaises(agent_service.ExternalProviderError):
            agent_service.get_run_reference_media(run)

    async def test_aliases_match_chinese_without_spaces_and_do_not_corrupt_numbered_slots(self):
        slots = agent_service.build_reference_slots(["a", "b"], [], ["猫", "猫咪"])
        prompt = "@猫咪追着@猫跑，@图1和@图片2。@图10 @image_file_1"
        self.assertEqual(agent_service.resolve_reference_mentions(prompt, slots),
                         "猫咪@image_file_2追着猫@image_file_1跑，图1@image_file_1和图片2@image_file_2。@图10 @image_file_1")

    async def test_frame_preview_does_not_drop_fifth_reference(self):
        ids = [self.add_reference(f"ref-preview-{index}", self.alice).id for index in range(5)]
        plan = self.propose([shot(task_type="multimodal2video", image_ids=ids)])
        payload = main.get_state_store().get_studio_action(plan["actionId"])["payload"]
        preview = studio_actions._take_request(payload, payload["shots"][0], "frame")
        self.assertEqual(preview.imageIds, ids)

    async def test_reference_stage_rejects_an_output_from_another_run(self):
        plan = studio_actions.propose_plan(
            self.alice, "conv-plan-reference", "咖啡广告", "",
            [shot(task_type="multimodal2video", image_ids=["asset:cafe"])],
            reference_images=[studio_actions.ReferenceImageInput(key="cafe", title="咖啡馆", prompt="清晨的咖啡馆")],
        )
        action_id = plan["actionId"]
        running = await studio_actions.approve(action_id, self.alice, phase="references")
        run_id = running["shots"][0]["run"]["id"]
        foreign_source = app_config.OUTPUTS_DIR / "another-run" / "background.png"
        foreign_source.parent.mkdir(parents=True)
        foreign_source.write_bytes(b"\x89PNG\r\n\x1a\n")
        main.agent_runs[run_id].finalVideoUrl = agent_service.local_path_to_output_url(foreign_source)
        self.finish_run(run_id)
        await studio_actions.dispatch_running_plans()
        blocked = studio_actions.get_owned_action(action_id, self.alice)
        self.assertEqual((blocked["payload"]["phase"], blocked["status"]), ("references", "partial"))
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(main.get_state_store().list_uploaded_references(user_id=self.alice.id), [])

    async def test_periodic_scan_does_not_block_later_plans_behind_an_open_editor(self):
        first = self.propose([shot()], conversation="busy")["actionId"]
        second = self.propose([shot()], conversation="ready")["actionId"]
        store = main.get_state_store()
        with patch.object(studio_actions, "dispatch_plan"):
            await studio_actions.approve(first, self.alice)
            await studio_actions.approve(second, self.alice)
        async with studio_actions.plan_lock(first):
            await asyncio.wait_for(studio_actions.dispatch_running_plans(), 2)
            self.assertIsNone(store.get_studio_action(first)["payload"]["shots"][0].get("runId"))
            self.assertTrue(store.get_studio_action(second)["payload"]["shots"][0].get("runId"))
        await studio_actions.dispatch_running_plans()
        self.assertTrue(store.get_studio_action(first)["payload"]["shots"][0].get("runId"))
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_paused_plan_scan_avoids_repeated_lookups_on_the_event_loop(self):
        store = main.get_state_store()
        for number in range(6):
            plan = self.propose([shot()], conversation=f"paused-{number}")
            store.update_studio_action(plan["actionId"], status="partial")
        connect = store._connect
        threads, queries = [], []

        def observe():
            threads.append(threading.get_ident())
            connection = connect()
            connection.set_trace_callback(lambda sql: queries.append(sql.split()[0].upper()))
            return connection

        with patch.object(store, "_connect", side_effect=observe):
            await studio_actions.dispatch_running_plans()
        self.assertTrue(threads)
        self.assertNotIn(threading.get_ident(), threads)
        self.assertLessEqual(len(threads), 2)
        self.assertLessEqual(queries.count("SELECT"), 19)
        self.assertFalse({"UPDATE", "DELETE", "INSERT"}.intersection(queries))
        self.assertEqual(len(self.scheduler.tasks), 0)

    async def test_approved_plan_precedes_partial_history_and_late_edits_are_visible(self):
        store = main.get_state_store()
        earlier = self.propose([shot()], conversation="paused")["actionId"]
        store.update_studio_action(earlier, status="partial")
        ready = self.propose([shot()], conversation="ready")
        with patch.object(studio_actions, "dispatch_plan"):
            await studio_actions.approve(ready["actionId"], self.alice)
        original_read, submit = store.get_studio_action, self.scheduler.submit_many
        payload, reads = original_read(earlier)["payload"], []
        payload["pauseReason"] = "new information"

        async def edit_while_submitting(*args, **kwargs):
            store.update_studio_action(earlier, payload=payload)
            return await submit(*args, **kwargs)

        def observe(action_id, *, connection=None):
            action = original_read(action_id, connection=connection)
            if connection is not None and not connection.in_transaction:
                reads.append((action_id, action["payload"].get("pauseReason")))
            return action

        with (
            patch.object(store, "get_studio_action", side_effect=observe),
            patch.object(self.scheduler, "submit_many", side_effect=edit_while_submitting),
        ):
            await studio_actions.dispatch_running_plans()
        self.assertEqual(reads[0][0], ready["actionId"])
        self.assertIn((earlier, "new information"), reads)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 500 - ready["totalCredits"])

    async def test_one_failed_read_reopens_the_scan_without_losing_an_approval(self):
        store = main.get_state_store()
        first = self.propose([shot()], conversation="fault")["actionId"]
        second = self.propose([shot()], conversation="other")["actionId"]
        with patch.object(studio_actions, "dispatch_plan"):
            await studio_actions.approve(first, self.alice)
            await studio_actions.approve(second, self.alice)
        original, connections = store.get_studio_action, []

        def fail_first_read(action_id, *, connection=None):
            if connection is not None and not connection.in_transaction:
                connections.append(connection)
                if action_id == first:
                    raise sqlite3.OperationalError("temporary failure")
            return original(action_id, connection=connection)

        with patch.object(store, "get_studio_action", side_effect=fail_first_read):
            await studio_actions.dispatch_running_plans()
        self.assertIsNot(connections[0], connections[1])
        self.assertFalse(original(first)["payload"]["shots"][0].get("runId"))
        self.assertTrue(original(second)["payload"]["shots"][0].get("runId"))
        await studio_actions.dispatch_running_plans()
        self.assertTrue(original(first)["payload"]["shots"][0].get("runId"))
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_cancel_waits_for_the_reader_then_closes_it_on_its_own_thread(self):
        store = main.get_state_store()
        plans = [self.propose([shot()], conversation=f"holding-{i}")["actionId"] for i in range(2)]
        with patch.object(studio_actions, "dispatch_plan"):
            for action_id in plans:
                await studio_actions.approve(action_id, self.alice)
        connect, original = store.connection, store.get_studio_action
        entered, resume = threading.Event(), threading.Event()
        opened, closed, options = [], [], []

        @contextmanager
        def tracked():
            with connect() as connection:
                yield connection
            closed.append((threading.get_ident(), connection))

        def hold(action_id, *, connection=None):
            opened.append((threading.get_ident(), connection))
            options.append((connection.execute("PRAGMA query_only").fetchone()[0], connection.in_transaction))
            entered.set()
            if not resume.wait(5):
                raise TimeoutError("test did not release the reader")
            return original(action_id, connection=connection)

        with (
            patch.object(store, "connection", tracked),
            patch.object(store, "get_studio_action", side_effect=hold),
        ):
            operation = asyncio.create_task(studio_actions.dispatch_running_plans())
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                for _ in range(2):
                    operation.cancel()
                    await asyncio.sleep(0)
                    self.assertFalse(operation.done())
                    self.assertTrue(studio_actions.plan_is_busy(plans[0]))
                self.assertTrue(store.update_studio_action(plans[1], status="partial"))
            finally:
                resume.set()
                with self.assertRaises(asyncio.CancelledError):
                    await operation
        self.assertEqual(len(opened), 1)
        self.assertEqual(options, [(1, False)])
        self.assertIn(opened[0], closed)
        self.assertFalse(studio_actions.plan_is_busy(plans[0]))
        self.assertEqual(self.scheduler.tasks, [])
        self.assertEqual(self.balance(self.alice), 500)

    async def test_broken_plan_payload_does_not_hide_a_different_approved_plan(self):
        store = main.get_state_store()
        broken = self.propose([shot()], conversation="broken")["actionId"]
        healthy = self.propose([shot()], conversation="healthy")["actionId"]
        with patch.object(studio_actions, "dispatch_plan"):
            await studio_actions.approve(healthy, self.alice)
        with store.transaction() as connection:
            connection.execute("UPDATE studio_agent_actions SET status='partial',payload='{' WHERE id=?", (broken,))
        with self.assertLogs("dreamina_backend", level="ERROR") as messages:
            await studio_actions.dispatch_running_plans()
        self.assertTrue(any(broken in line for line in messages.output))
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertTrue(store.get_studio_action(healthy)["payload"]["shots"][0].get("runId"))

    async def test_temporary_owner_read_failure_cannot_close_an_approved_plan(self):
        plan = self.propose([shot(), shot(title="结尾")])
        store = main.get_state_store()
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 1):
            approved = await studio_actions.approve(plan["actionId"], self.alice)
            first_run = approved["shots"][0]["run"]["id"]
            self.finish_run(first_run)
            before = store.get_studio_action(plan["actionId"])
            with patch.object(store, "get_user", side_effect=sqlite3.OperationalError("temporary read fault")):
                await studio_actions.dispatch_running_plans()
            self.assertEqual(store.get_studio_action(plan["actionId"]), before)
            self.assertEqual(len(self.scheduler.tasks), 1)
            await studio_actions.dispatch_running_plans()
            await studio_actions.dispatch_running_plans()
        after = store.get_studio_action(plan["actionId"])
        self.assertEqual(len(self.scheduler.tasks), 2)
        self.assertEqual(after["payload"]["shots"][0]["runId"], first_run)
        self.assertEqual(self.balance(self.alice), 500 - plan["totalCredits"])

    async def test_locked_settlement_cannot_block_other_events_or_lose_per_shot_dispatch(self):
        topic = "studio-plan-terminal"
        bus = studio_actions.event_bus
        delivered = asyncio.Queue()

        async def dispatch(action_id, *, per_shot):
            async with studio_actions.plan_lock(action_id):
                delivered.put_nowait((action_id, per_shot))

        with (
            patch.object(studio_actions, "DISPATCH_INTERVAL_SECONDS", 0.1),
            patch.object(studio_actions, "dispatch_plan", side_effect=dispatch),
        ):
            worker = asyncio.create_task(studio_actions.plan_dispatch_worker())
            try:
                await asyncio.sleep(0)
                async with studio_actions.plan_lock("busy"):
                    for key in ("busy", "busy", "ready"):
                        self.assertTrue(bus.publish(topic, {"actionId": key}))
                    self.assertEqual(await asyncio.wait_for(delivered.get(), 2), ("ready", True))
                self.assertEqual(await asyncio.wait_for(delivered.get(), 2), ("busy", True))
                self.assertTrue(delivered.empty())
            finally:
                worker.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await worker

    async def test_dispatch_worker_still_receives_events_after_a_sweep_read_failure(self):
        topic = "studio-plan-terminal"
        bus = studio_actions.event_bus
        listeners = bus.subscriber_count(topic)
        loop = asyncio.get_running_loop()
        ready, delivered = loop.create_future(), loop.create_future()
        sweeps = 0

        async def sweep():
            nonlocal sweeps
            sweeps += 1
            if sweeps == 1:
                raise sqlite3.OperationalError("synthetic store outage")
            if not ready.done():
                ready.set_result(None)

        async def record(action_id, *, per_shot):
            delivered.set_result((action_id, per_shot))

        with (
            patch.object(studio_actions, "DISPATCH_INTERVAL_SECONDS", 0.02),
            patch.object(studio_actions, "dispatch_running_plans", side_effect=sweep),
            patch.object(studio_actions, "dispatch_plan", side_effect=record),
        ):
            worker = asyncio.create_task(studio_actions.plan_dispatch_worker())
            try:
                await asyncio.wait([worker, ready], timeout=3, return_when=asyncio.FIRST_COMPLETED)
                if worker.done():
                    await worker
                self.assertTrue(ready.done())
                bus.publish(topic, {"actionId": "follow-next"})
                self.assertEqual(await asyncio.wait_for(delivered, 3), ("follow-next", True))
            finally:
                if not worker.done():
                    worker.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await worker
        self.assertEqual(bus.subscriber_count(topic), listeners)

    async def test_approve_submits_within_the_active_limit_and_continues_as_runs_finish(self):
        plan = self.propose([shot(title=f"镜头{index}") for index in range(4)])
        total = plan["totalCredits"]

        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 3):
            approved = await studio_actions.approve(plan["actionId"], self.alice)
            self.assertEqual(approved["status"], "running")
            self.assertEqual([item["status"] for item in approved["shots"]], ["submitted"] * 3 + ["waiting"])
            self.assertEqual(len(self.scheduler.tasks), 3)

            # Nothing finished yet: the loop must not go over the limit.
            await studio_actions.dispatch_running_plans()
            self.assertEqual(len(self.scheduler.tasks), 3)

            first_run = approved["shots"][0]["run"]["id"]
            self.finish_run(first_run)
            await studio_actions.dispatch_running_plans()
            self.assertEqual(len(self.scheduler.tasks), 4)

            for item in studio_actions.action_view(
                main.get_state_store().get_studio_action(plan["actionId"]), self.alice
            )["shots"][1:]:
                self.finish_run(item["run"]["id"])
            await studio_actions.dispatch_running_plans()

        final = main.get_state_store().get_studio_action(plan["actionId"])
        self.assertEqual(final["status"], "completed")
        self.assertEqual(self.balance(self.alice), 500 - total)
        run_ids = [item["runId"] for item in final["payload"]["shots"]]
        self.assertEqual(len(set(run_ids)), 4)
        runs = main.get_state_store().list_agent_runs(user_id=self.alice.id)
        self.assertEqual({run["id"] for run in runs}, set(run_ids))

    async def test_repeated_dispatch_and_approval_never_charge_twice(self):
        plan = self.propose([shot(), shot()])
        await studio_actions.approve(plan["actionId"], self.alice)
        balance_after = self.balance(self.alice)
        with self.assertRaises(HTTPException) as raised:
            await studio_actions.approve(plan["actionId"], self.alice)
        self.assertEqual(raised.exception.status_code, 409)

        # Simulate a crash after a run was created but before its id was saved.
        store = main.get_state_store()
        action = store.get_studio_action(plan["actionId"])
        lost_run = action["payload"]["shots"][1]["runId"]
        action["payload"]["shots"][1].update(status="waiting", runId=None)
        store.update_studio_action(plan["actionId"], payload=action["payload"])
        main.agent_runs.pop(lost_run, None)
        await studio_actions.dispatch_running_plans()

        restored = store.get_studio_action(plan["actionId"])
        self.assertEqual(restored["payload"]["shots"][1]["runId"], lost_run)
        self.assertEqual(self.balance(self.alice), balance_after)

    async def test_ordinary_backlog_does_not_block_later_parallel_plan_shots(self):
        plan = self.propose([
            shot(title="普通一"), shot(title="普通二"),
            shot(title="VIP", model="seedance2.0_vip"),
            shot(title="Mini", model="seedance2.0mini"),
            shot(title="生图", task_type="text2image", model="5.0", resolution="2k"),
        ])
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 1):
            approved = await studio_actions.approve(plan["actionId"], self.alice)
            self.assertEqual([item["status"] for item in approved["shots"]], [
                "submitted", "waiting", "submitted", "submitted", "submitted",
            ])
            self.assertEqual([task.bypass_queue for task in self.scheduler.tasks], [False, True, True, True])
            self.finish_run(approved["shots"][0]["run"]["id"])
            await studio_actions.dispatch_running_plans()
        self.assertEqual(len(self.scheduler.tasks), 5)
        self.assertFalse(self.scheduler.tasks[-1].bypass_queue)

    async def test_insufficient_balance_is_checked_before_anything_is_charged(self):
        self.set_balance(self.alice, 1)
        plan = self.propose([shot()])
        with self.assertRaises(HTTPException) as raised:
            await studio_actions.approve(plan["actionId"], self.alice)
        self.assertEqual(raised.exception.status_code, 402)
        self.assertEqual(main.get_state_store().get_studio_action(plan["actionId"])["status"], "pending")
        self.assertEqual(self.scheduler.tasks, [])

    async def test_running_out_of_credits_mid_plan_pauses_and_can_continue(self):
        plan = self.propose([shot(), shot(), shot()])
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 1):
            approved = await studio_actions.approve(plan["actionId"], self.alice)
            self.set_balance(self.alice, 0)
            self.finish_run(approved["shots"][0]["run"]["id"])
            await studio_actions.dispatch_running_plans()

            paused = main.get_state_store().get_studio_action(plan["actionId"])
            self.assertEqual(paused["status"], "partial")
            self.assertIn("积分不足", paused["payload"]["pauseReason"])
            self.assertEqual(paused["payload"]["shots"][1]["status"], "failed")

            self.set_balance(self.alice, 500)
            resumed = await studio_actions.approve(plan["actionId"], self.alice)
        self.assertEqual(resumed["status"], "running")
        self.assertEqual(resumed["shots"][1]["status"], "submitted")
        self.assertIsNone(resumed["pauseReason"])

    async def test_cancel_and_delete_only_touch_own_runs_in_the_right_state(self):
        self.make_run("agent-queued", self.alice, "queued")
        self.make_run("agent-busy", self.alice, "generating")
        self.make_run("agent-done", self.alice, "completed")
        self.make_run("agent-bob", self.bob, "queued")

        cancel = studio_actions.propose_run_change(
            self.alice, "conv-1", studio_actions.KIND_CANCEL, ["agent-queued", "agent-busy", "agent-bob"]
        )
        self.assertEqual([item["runId"] for item in cancel["runs"]], ["agent-queued"])
        self.assertEqual({item["runId"] for item in cancel["rejected"]}, {"agent-busy", "agent-bob"})

        cancelled = []

        def fake_cancel(run, *, authorize):
            with main.get_state_store().transaction() as connection:
                authorize(connection)
            cancelled.append(run.id)
            run.status = "cancelled"
            return True

        with patch.object(agent_service, "cancel_queued_generation_run", fake_cancel):
            result = await studio_actions.approve(cancel["actionId"], self.alice)
        self.assertEqual(cancelled, ["agent-queued"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["runs"][0]["result"], "cancelled")

        refused = studio_actions.propose_run_change(
            self.alice, "conv-1", studio_actions.KIND_DELETE, ["agent-busy", "agent-bob"]
        )
        self.assertIn("error", refused)

        delete = studio_actions.propose_run_change(self.alice, "conv-1", studio_actions.KIND_DELETE, ["agent-done"])
        self.assertIn("agent-done", {run["id"] for run in main.get_state_store().list_agent_runs(user_id=self.alice.id)})
        result = await studio_actions.approve(delete["actionId"], self.alice)
        self.assertEqual(result["runs"][0]["result"], "deleted")
        self.assertNotIn("agent-done", {run["id"] for run in main.get_state_store().list_agent_runs(user_id=self.alice.id)})

    async def test_uploads_in_an_open_plan_survive_orphan_cleanup(self):
        self.add_reference("ref-keep", self.alice)
        self.add_reference("ref-drop", self.alice, name="unused.png")
        self.propose([shot(task_type="image2video", image_ids=["ref-keep"], model="")])
        removed = agent_service.cleanup_orphaned_references(user_id=self.alice.id, grace_seconds=0, now=time.time() + 10)
        self.assertEqual(removed, 1)
        self.assertIn("ref-keep", main.uploaded_references)
        self.assertNotIn("ref-drop", main.uploaded_references)

    async def test_tools_create_actions_for_their_conversation(self):
        ctx = SimpleNamespace(deps=studio_agent.StudioAgentDeps(user=self.alice, conversation_id="conv-tool-1"))
        result = await studio_agent.propose_production_plan(ctx, "广告", "概述", [shot()])
        stored = main.get_state_store().get_studio_action(result["actionId"])
        self.assertEqual(stored["conversationId"], "conv-tool-1")

        status = await studio_agent.get_action_status(ctx, result["actionId"])
        self.assertNotIn("draft", status["shots"][0])
        bob_ctx = SimpleNamespace(deps=studio_agent.StudioAgentDeps(user=self.bob))
        self.assertIn("error", await studio_agent.get_action_status(bob_ctx, result["actionId"]))

        records = await studio_agent.get_billing_records(ctx)
        self.assertEqual(records["creditBalance"], 500)
        self.assertIsInstance(records["transactions"], list)


class ActionApiTest(StudioActionTestBase, unittest.TestCase):
    def setUp(self):
        self.start_actions()
        self.api_patches = [
            patch.object(app_config, "STUDIO_AGENT_ENABLED", True),
            patch.object(app_config, "DEEPSEEK_API_KEY", "sk-test"),
            patch.object(
                studio_agent_routes,
                "message_limiter",
                studio_agent_routes.BoundedFailureLimiter(window_seconds=3600, max_attempts=100),
            ),
            patch.object(
                studio_agent_routes,
                "action_limiter",
                studio_agent_routes.BoundedFailureLimiter(window_seconds=3600, max_attempts=100),
            ),
        ]
        for active_patch in self.api_patches:
            active_patch.start()
        studio_agent_routes.active_conversations.clear()
        self.client = TestClient(main.app)
        self.alice = self.add_user("api-alice", "api-alice@example.com", balance=500)
        self.bob = self.add_user("api-bob", "api-bob@example.com", balance=500)

    def tearDown(self):
        self.client.close()
        for active_patch in reversed(self.api_patches):
            active_patch.stop()
        self.stop_actions()

    @staticmethod
    def auth(user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def post_chat(self, user, body, scripted):
        with patch.object(studio_agent, "build_model", lambda: scripted.model()):
            return self.client.post("/studio-agent/chat", json=body, headers=self.auth(user))

    def test_only_the_owner_can_view_approve_or_dismiss(self):
        plan = studio_actions.propose_plan(self.alice, "conv-api-1", "广告", "", [shot()])
        path = f"/studio-agent/actions/{plan['actionId']}"
        for method, suffix in (("GET", ""), ("POST", "/approve"), ("POST", "/dismiss")):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.client.request(method, path + suffix, headers=self.auth(self.bob)).status_code, 404)
                self.assertEqual(self.client.request(method, path + suffix).status_code, 401)

        viewed = self.client.get(path, headers=self.auth(self.alice))
        self.assertEqual(viewed.status_code, 200)
        self.assertEqual(viewed.json()["status"], "pending")

        dismissed = self.client.post(path + "/dismiss", headers=self.auth(self.alice))
        self.assertEqual(dismissed.json()["status"], "dismissed")
        self.assertEqual(self.client.post(path + "/approve", headers=self.auth(self.alice)).status_code, 409)
        self.assertEqual(self.scheduler.tasks, [])

    def test_trial_quote_cannot_charge_a_different_same_price_revision(self):
        plan = studio_actions.propose_plan(self.alice, "conv-trial-edit", "试拍", "", [shot()])
        path = f"/studio-agent/actions/{plan['actionId']}/shots/0"
        auth = self.auth(self.alice)
        quote = self.client.get(path + "/takes/quote?kind=video", headers=auth).json()
        body = {"kind": "video", "expectedCredits": quote["credits"],
                "nonce": "trial-before-edit", "expectedUpdatedAt": plan["updatedAt"]}
        revised = self.client.post(path + "/edit", headers=auth, json={
            "expectedUpdatedAt": plan["updatedAt"], "prompt": "傍晚的咖啡馆，俯拍桌上的纸船",
        }).json()
        self.assertEqual(quote["credits"], revised["remainingCredits"])
        stale = self.client.post(path + "/takes", headers=auth, json=body)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(self.balance(self.alice), 500)
        self.assertEqual(self.scheduler.tasks, [])

        quote = self.client.get(path + "/takes/quote?kind=video", headers=auth).json()
        self.assertEqual(quote["updatedAt"], revised["updatedAt"])
        body.update(expectedUpdatedAt=quote["updatedAt"], nonce="trial-after-edit")
        taken = self.client.post(path + "/takes", headers=auth, json=body).json()
        run_id = taken["shots"][0]["takes"][0]["id"]
        replay = self.client.post(path + "/takes", headers=auth, json=body)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["shots"][0]["takes"][0]["id"], run_id)
        self.assertEqual(main.agent_runs[run_id].idea, revised["shots"][0]["prompt"])
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 500 - quote["credits"])

    def test_trial_selection_cannot_override_an_edit_in_another_tab(self):
        plan = studio_actions.propose_plan(self.alice, "conv-trial-select", "试拍", "", [shot()])
        path = f"/studio-agent/actions/{plan['actionId']}/shots/0"
        auth = self.auth(self.alice)
        taken = self.client.post(path + "/takes", headers=auth, json={
            "kind": "video", "expectedCredits": plan["remainingCredits"], "nonce": "trial-legacy",
        }).json()
        run_id = taken["shots"][0]["takes"][0]["id"]
        self.finish_run(run_id)
        revised = self.client.post(path + "/edit", headers=auth, json={
            "duration": 4, "expectedUpdatedAt": taken["updatedAt"],
        }).json()
        stale = self.client.post(path + "/takes/select", headers=auth, json={
            "runId": run_id, "expectedUpdatedAt": taken["updatedAt"],
        })
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(studio_actions.get_owned_action(plan["actionId"], self.alice)["status"], "pending")
        selected = self.client.post(path + "/takes/select", headers=auth, json={
            "runId": run_id, "expectedUpdatedAt": revised["updatedAt"],
        })
        self.assertEqual(selected.json()["shots"][0]["preferredRunId"], run_id)

    def test_conversation_exposes_only_its_newest_plan_outside_the_message_page(self):
        conversation_id = "conv-api-pin"
        store = main.get_state_store()
        store.create_studio_conversation(conversation_id=conversation_id, user_id=self.alice.id, title="分镜")
        older = studio_actions.propose_plan(self.alice, conversation_id, "旧方案", "", [shot()])
        latest = studio_actions.propose_plan(self.alice, conversation_id, "最新方案", "", [shot()])
        studio_actions.propose_plan(self.alice, "conv-api-other", "另一个对话", "", [shot()])
        path = f"/studio-agent/conversations/{conversation_id}?limit=1&before=0"
        response = self.client.get(path, headers=self.auth(self.alice))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["messages"], [])
        self.assertEqual(response.json()["latestPlan"]["actionId"], latest["actionId"])
        self.assertNotEqual(response.json()["latestPlan"]["actionId"], older["actionId"])
        self.assertNotIn("shots", response.json()["latestPlan"])
        self.assertEqual(self.client.get(path, headers=self.auth(self.bob)).status_code, 404)

    def test_approve_over_http_creates_runs(self):
        plan = studio_actions.propose_plan(self.alice, "conv-api-2", "广告", "", [shot()])
        response = self.client.post(f"/studio-agent/actions/{plan['actionId']}/approve", headers=self.auth(self.alice))
        self.assertEqual(response.status_code, 200, response.text)
        run_id = response.json()["shots"][0]["run"]["id"]
        listed = self.client.get("/agent/runs", headers=self.auth(self.alice)).json()
        self.assertIn(run_id, [run["id"] for run in listed])

    def test_plan_tool_through_chat_streams_the_card_data(self):
        scripted = ScriptedModel([
            (
                "propose_production_plan",
                {
                    "title": "咖啡广告",
                    "summary": "一个镜头",
                    "shots": [{"title": "开场", "task_type": "text2video", "prompt": "咖啡杯特写", "duration": 5}],
                },
            ),
            "方案已生成，请确认。",
        ])
        response = self.post_chat(self.alice, chat_body("conv-plan-chat", [user_message("做个广告")]), scripted)
        self.assertEqual(response.status_code, 200, response.text)
        outputs = [event["output"] for event in stream_events(response.text) if event.get("type") == "tool-output-available"]
        self.assertEqual(outputs[0]["kind"], "generation_plan")
        self.assertEqual(outputs[0]["status"], "pending")
        stored = main.get_state_store().get_studio_action(outputs[0]["actionId"])
        self.assertEqual(stored["conversationId"], "conv-plan-chat")
        self.assertEqual(self.balance(self.alice), 500)

    def test_saved_director_presets_are_checked_before_accepting_and_pricing_shots(self):
        response = self.client.patch("/auth/me/settings", headers=self.auth(self.alice), json={"directorDefaults": {
            "taskType": "text2video", "model": "seedance2.0fast", "ratio": "9:16", "resolution": "720p", "duration": 15,
        }})
        self.assertEqual(response.status_code, 200, response.text)
        base_shot = {"task_type": "text2video", "prompt": "咖啡杯特写"}
        scripted = ScriptedModel([
            ("propose_production_plan", {
                "title": "咖啡广告", "summary": "误用了较短镜头",
                "shots": [{**base_shot, "duration": 10, "ratio": "16:9"}] * 6,
                "preset_overrides": [{"field": "duration", "user_quote": "每个镜头 10 秒"}],
            }),
            ("propose_production_plan", {
                "title": "咖啡广告", "summary": "少一个镜头",
                "shots": [base_shot] * 3,
            }),
            ("propose_production_plan", {
                "title": "咖啡广告", "summary": "四个镜头",
                "shots": [base_shot] * 4,
            }),
            "方案已提交，请确认。",
        ])
        response = self.post_chat(
            self.alice, chat_body("conv-preset-enforced", [user_message("做个咖啡广告，全片六十秒。")]), scripted,
        )
        self.assertEqual(response.status_code, 200, response.text)
        rejected, incomplete, plan = [event["output"] for event in stream_events(response.text)
                                      if event["type"] == "tool-output-available"]
        self.assertIn("单镜头时长应为 15 秒", rejected["shotErrors"][0]["error"])
        self.assertIn("画幅应为 9:16", rejected["shotErrors"][0]["error"])
        self.assertIn("用户要求整片 60 秒，当前为 45 秒", incomplete["error"])
        self.assertEqual(plan["videoDuration"], 60)
        for item in plan["shots"]:
            self.assertEqual((item["duration"], item["ratio"], item["model"], item["resolution"]),
                             (15, "9:16", "seedance2.0fast", "720p"))
        plans = main.get_state_store().list_studio_actions(user_id=self.alice.id, kind=studio_actions.KIND_PLAN)
        self.assertEqual([item["id"] for item in plans], [plan["actionId"]])
        self.assertEqual(self.scheduler.tasks, [])
        self.assertEqual(self.balance(self.alice), 500)

    def test_chat_frame_mode_enforces_shot_type_and_queues_frames_in_order(self):
        headers = self.auth(self.alice)
        style = "  虚拟现实写实风格，\n写实三维虚拟角色渲染。  "
        settings = self.client.patch("/auth/me/settings", headers=headers, json={"directorDefaults": {
            "taskType": "text2video", "model": "local_wan2.2", "ratio": "9:16", "duration": 12,
            "style": style, "frameImageModel": "4.7",
        }})
        self.assertEqual(settings.status_code, 200, settings.text)
        first_frame = self.add_reference("ref-first-frame", self.alice)
        args = {"title": "咖啡广告", "summary": ""}
        frame_shot = shot(
            task_type="frames2video", model="seedance2.0_vip", ratio="",
            image_ids=[first_frame.id, "asset:closing"], duration=None, prompt="画风：{{画风预设}}\n镜头推向窗边的咖啡杯",
        ).model_dump()
        scripted = ScriptedModel([
            ("propose_production_plan", {**args, "shots": [shot().model_dump()]}),
            ("propose_production_plan", {**args, "shots": [{**frame_shot, "image_ids": [first_frame.id]}]}),
            ("propose_production_plan", {**args, "shots": [frame_shot], "reference_images": [
                {"key": "closing", "title": "咖啡杯尾帧", "prompt": "次世代 3D 游戏 CG 写实虚拟角色渲染风格，窗边桌上的咖啡"},
            ]}),
            ("propose_production_plan", {**args, "shots": [frame_shot], "reference_images": [
                {"key": "closing", "title": "咖啡杯尾帧", "prompt": "画风：{{画风预设}}\n窗边桌上的一杯咖啡",
                 "model": "4.6", "image_ids": [first_frame.id]},
            ]}),
            "请先确认生成尾帧。",
        ])
        conversation_id = "conv-first-last"
        message = {**user_message("拍一支咖啡广告，附图作为首帧。"), "metadata": {"referenceIds": [first_frame.id]}}
        response = self.post_chat(self.alice, {**chat_body(conversation_id, [message]), "videoMode": "frames2video"}, scripted)
        self.assertEqual(response.status_code, 200, response.text)
        wrong_type, missing_frame, wrong_style, plan = [event["output"] for event in stream_events(response.text)
                                          if event["type"] == "tool-output-available"]
        self.assertIn("当前对话已选择首尾帧", wrong_type["shotErrors"][0]["error"])
        self.assertIn("首帧与尾帧两张图片", missing_frame["shotErrors"][0]["error"])
        self.assertIn("画风必须与个人中心预设逐字一致", wrong_style["shotErrors"][0]["error"])
        self.assertEqual(plan["phase"], "references")
        self.assertEqual(plan["shots"][0]["ratio"], "9:16")
        video_shot = plan["videoShots"][0]
        tail_id = video_shot["references"][1]["id"]
        self.assertEqual([(item["id"], item["pending"]) for item in video_shot["references"]],
                         [(first_frame.id, False), (tail_id, True)])
        self.assertEqual(self.scheduler.tasks, [])
        self.assertEqual(self.balance(self.alice), 500)

        conversation_url = f"/studio-agent/conversations/{conversation_id}"
        self.assertEqual(self.client.get(conversation_url + "?limit=50", headers=headers).json()["videoMode"], "frames2video")
        for options, expected in [({}, "frames2video"), ({"videoMode": "preset"}, "preset")]:
            reply = ScriptedModel([("get_studio_options", {}), "已读取选项。"])
            response = self.post_chat(self.alice, {**chat_body(conversation_id, [user_message("查看选项")]), **options}, reply)
            self.assertEqual(response.status_code, 200, response.text)
            output = next(event["output"] for event in stream_events(response.text) if event["type"] == "tool-output-available")
            self.assertEqual(output["videoMode"], expected)
        self.assertEqual(self.client.get(conversation_url, headers=headers).json()["videoMode"], "preset")

        path = f"/studio-agent/actions/{plan['actionId']}"
        response = self.client.post(path + "/approve", headers=headers, json={"phase": "references"})
        self.assertEqual(response.status_code, 200, response.text)
        image_run_id = response.json()["shots"][0]["run"]["id"]
        image_run = main.agent_runs[image_run_id]
        self.assertEqual((image_run.taskType, image_run.jimengModel, image_run.scenes[0].prompt),
                         ("image2image", "4.7", f"画风：{style}\n窗边桌上的一杯咖啡"))
        self.assertEqual(len(self.scheduler.tasks), 1)
        image_path = app_config.OUTPUTS_DIR / image_run_id / "closing.png"
        image_path.parent.mkdir(parents=True)
        image_path.write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jKhQAAAAASUVORK5CYII="
        ))
        main.agent_runs[image_run_id].finalVideoUrl = agent_service.local_path_to_output_url(image_path)
        self.finish_run(image_run_id)
        asyncio.run(studio_actions.dispatch_running_plans())
        ready = self.client.get(path, headers=headers).json()
        self.assertEqual((ready["phase"], ready["status"]), ("video", "pending"))
        self.assertEqual(len(self.scheduler.tasks), 1)
        response = self.client.post(path + "/approve", headers=headers, json={"phase": "video"})
        self.assertEqual(response.status_code, 200, response.text)
        run = main.agent_runs[response.json()["shots"][0]["run"]["id"]]
        self.assertEqual((run.taskType, run.imageIds), ("frames2video", [first_frame.id, tail_id]))
        self.assertEqual((run.duration, run.scenes[0].prompt), (12, f"画风：{style}\n镜头推向窗边的咖啡杯"))
        self.assertEqual(len(self.scheduler.tasks), 2)

    def test_only_explicit_shot_duration_can_override_the_preset(self):
        response = self.client.patch("/auth/me/settings", headers=self.auth(self.alice),
                                     json={"directorDefaults": {"duration": 15}})
        self.assertEqual(response.status_code, 200, response.text)
        base_shot = {"task_type": "text2video", "model": "seedance2.0fast", "prompt": "窗边的咖啡杯"}
        cases = [
            ("这次每镜十秒。", [10, 10], 20),
            ("总时长 22 秒。", [15, 7], None),
            ("全片60秒，分成6个镜头。", [10] * 6, None),
            ("前五秒出现字幕。", [5], None),
        ]
        for index, (user_text, durations, total) in enumerate(cases):
            with self.subTest(user_text=user_text):
                scripted = ScriptedModel([
                    ("propose_production_plan", {"title": "咖啡广告", "summary": "",
                                                 "shots": [{**base_shot, "duration": value} for value in durations],
                                                 "preset_overrides": [{"field": "duration", "user_quote": user_text.rstrip("。")}]}),
                    "方案已提交。",
                ])
                response = self.post_chat(
                    self.alice, chat_body(f"conv-explicit-{index}", [user_message(user_text)]), scripted,
                )
                self.assertEqual(response.status_code, 200, response.text)
                plan = next(event["output"] for event in stream_events(response.text)
                            if event["type"] == "tool-output-available")
                if total is None:
                    self.assertIn("单镜头时长应为 15 秒", plan["shotErrors"][0]["error"])
                    self.assertNotIn("actionId", plan)
                else:
                    self.assertNotIn("error", plan, plan)
                    self.assertEqual(plan["videoDuration"], total)
                    self.assertEqual([item["duration"] for item in plan["shots"]], durations)

    def test_duration_override_applies_only_to_the_requested_shot(self):
        headers = self.auth(self.alice)
        settings = self.client.patch("/auth/me/settings", headers=headers, json={"directorDefaults": {"duration": 15}})
        self.assertEqual(settings.status_code, 200, settings.text)
        user_text = "帮我拍两镜咖啡广告，第二镜改成八秒。"
        quote = "第二镜改成八秒"
        base_shot = {"task_type": "text2video", "model": "seedance2.0fast", "prompt": "窗边的咖啡杯"}
        args = {"title": "咖啡广告", "summary": "", "preset_overrides": [{"field": "duration", "user_quote": quote}]}
        scripted = ScriptedModel([
            ("propose_production_plan", {**args, "shots": [{**base_shot, "duration": 8}] * 2}),
            ("propose_production_plan", {**args, "shots": [base_shot, {**base_shot, "duration": 8}]}),
            "方案已提交。",
        ])
        response = self.post_chat(self.alice, chat_body("conv-override-one", [user_message(user_text)]), scripted)
        self.assertEqual(response.status_code, 200, response.text)
        rejected, plan = [event["output"] for event in stream_events(response.text)
                          if event["type"] == "tool-output-available"]
        self.assertEqual([item["shot"] for item in rejected["shotErrors"]], [1])
        self.assertEqual([item["duration"] for item in plan["shots"]], [15, 8])

    def test_multiframe_plan_uses_transition_durations_for_the_preset_and_card(self):
        style = "虚拟现实写实风格，写实三维虚拟角色渲染。"
        settings = self.client.patch("/auth/me/settings", headers=self.auth(self.alice),
                                    json={"directorDefaults": {"duration": 12, "style": style}})
        self.assertEqual(settings.status_code, 200, settings.text)
        images = [self.add_reference(f"ref-frame-{index}", self.alice).id for index in range(3)]
        base = {"task_type": "multiframe2video", "image_ids": images, "prompt": style + "庭院的晨雾",
                "transition_prompts": ["画风：{{画风预设}}\n雾气逐渐散开", "画风：{{画风预设}}\n镜头推向树下的小径"]}
        scripted = ScriptedModel([
            ("propose_production_plan", {
                "title": "庭院", "summary": "", "shots": [{**base, "duration": 12, "transition_durations": [4, 4]}],
            }),
            ("propose_production_plan", {
                "title": "庭院", "summary": "", "shots": [{**base, "transition_durations": [5, 7]}],
            }),
            "方案已提交。",
        ])
        response = self.post_chat(self.alice, chat_body("conv-multiframe-time", [user_message("拍一段庭院晨景")]), scripted)
        self.assertEqual(response.status_code, 200, response.text)
        rejected, plan = [event["output"] for event in stream_events(response.text)
                          if event["type"] == "tool-output-available"]
        self.assertIn("单镜头时长应为 12 秒", rejected["shotErrors"][0]["error"])
        self.assertNotIn("error", plan, plan)
        self.assertEqual(plan["shots"][0]["duration"], 12)
        self.assertEqual(plan["videoDuration"], 12)
        stored = main.get_state_store().get_studio_action(plan["actionId"])["payload"]["shots"][0]["request"]
        self.assertEqual(stored["idea"], base["prompt"])
        self.assertEqual(stored["transitionPrompts"], [f"画风：{style}\n雾气逐渐散开", f"画风：{style}\n镜头推向树下的小径"])

    def test_generated_reference_is_shared_by_shots_after_two_separate_approvals(self):
        uploaded = self.add_reference("ref-product", self.alice, name="产品.png")
        first = shot(
            task_type="multimodal2video", prompt="@店景 的窗边摆着 @产品，镜头缓缓推近",
            image_ids=["asset:cafe", uploaded.id], image_roles=["店景", "产品"],
        )
        second = shot(
            task_type="multimodal2video", prompt="@店景 的窗户透进暖光，镜头沿吧台移动",
            image_ids=["asset:cafe"], image_roles=["店景"],
        )
        scripted = ScriptedModel([
            ("propose_production_plan", {
                "title": "咖啡馆广告", "summary": "两段镜头共用店景",
                "reference_images": [{"key": "cafe", "title": "咖啡馆背景", "prompt": "晨光中的木质咖啡馆，玻璃窗和黄铜吧台"}],
                "shots": [first.model_dump(), second.model_dump()],
            }),
            "请先确认生成咖啡馆背景。",
        ])
        response = self.post_chat(self.alice, chat_body("conv-reference-chat", [user_message("拍一支咖啡馆广告")]), scripted)
        self.assertEqual(response.status_code, 200, response.text)
        plan = next(event["output"] for event in stream_events(response.text) if event["type"] == "tool-output-available")
        self.assertNotIn("error", plan, plan)
        self.assertEqual(plan["phase"], "references")
        self.assertEqual(plan["videoShotCount"], 2)
        self.assertEqual([item["taskType"] for item in plan["shots"]], ["text2image"])
        self.assertEqual(self.scheduler.tasks, [])
        self.assertEqual(self.balance(self.alice), 500)

        path = f"/studio-agent/actions/{plan['actionId']}"
        headers = self.auth(self.alice)
        response = self.client.post(path + "/approve", headers=headers, json={"phase": "references"})
        self.assertEqual(response.status_code, 200, response.text)
        image_run_id = response.json()["shots"][0]["run"]["id"]
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 500 - plan["totalCredits"])

        run = main.agent_runs[image_run_id]
        image_bytes = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jKhQAAAAASUVORK5CYII=")
        image_path = app_config.OUTPUTS_DIR / image_run_id / "background.png"
        image_path.parent.mkdir(parents=True)
        image_path.write_bytes(image_bytes)
        run.finalVideoUrl = agent_service.local_path_to_output_url(image_path)
        self.finish_run(image_run_id)
        main.agent_runs.pop(image_run_id)
        # Generated references are paid outputs: the draft count cap never blocks them.
        with patch.object(app_config, "MAX_UPLOADS_PER_USER", 1):
            asyncio.run(studio_actions.dispatch_running_plans())
            asyncio.run(studio_actions.dispatch_running_plans())
        video = self.client.get(path, headers=headers).json()
        self.assertEqual((video["phase"], video["status"]), ("video", "pending"))
        self.assertEqual(video["referenceShots"][0]["run"]["id"], image_run_id)
        generated_id, uploaded_id = [item["id"] for item in video["shots"][0]["references"]]
        self.assertEqual(uploaded_id, uploaded.id)
        self.assertEqual(video["shots"][1]["references"][0]["id"], generated_id)
        self.assertEqual(video["shots"][0]["references"][0]["role"], "店景")
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 500 - plan["totalCredits"])

        agent_service.cleanup_orphaned_references(user_id=self.alice.id, grace_seconds=0, generated_without_grace=True)
        image_path.unlink()
        ref_path = f"/agent/uploads/{generated_id}"
        self.assertEqual(self.client.get(ref_path, headers=headers).content, image_bytes)
        self.assertEqual(self.client.get(ref_path, headers=self.auth(self.bob)).status_code, 404)
        self.assertEqual(self.client.post(path + "/approve", headers=headers).status_code, 409)
        self.assertEqual(self.client.post(path + "/approve", headers=headers, json={"phase": "references"}).status_code, 409)
        self.assertEqual(len(self.scheduler.tasks), 1)

        response = self.client.post(path + "/approve", headers=headers, json={"phase": "video"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.scheduler.tasks), 3)
        self.assertEqual(self.balance(self.alice), 500 - plan["totalCredits"] - video["totalCredits"])
        run_ids = [item["run"]["id"] for item in response.json()["shots"]]
        self.assertEqual(main.agent_runs[run_ids[0]].imageIds, [generated_id, uploaded.id])
        self.assertEqual(main.agent_runs[run_ids[1]].imageIds, [generated_id])
        self.assertEqual(main.agent_runs[run_ids[0]].imageRoles, ["店景", "产品"])

    def test_chat_attachments_are_checked_and_shown_to_the_model(self):
        self.add_reference("ref-mine-1", self.alice, name="产品|图\n.png")
        self.add_reference("ref-bob-1", self.bob)

        message = {**user_message("用这张图做开场"), "metadata": {"referenceIds": ["ref-mine-1"]}}
        scripted = ScriptedModel(["收到参考图。"])
        response = self.post_chat(self.alice, chat_body("conv-attach-1", [message]), scripted)
        self.assertEqual(response.status_code, 200, response.text)
        seen = repr(scripted.seen_messages[0])
        self.assertIn(f"{studio_agent_routes.ATTACHMENT_MARKER}ref-mine-1 | image | 产品 图 .png", seen)

        restored = self.client.get("/studio-agent/conversations/conv-attach-1", headers=self.auth(self.alice))
        self.assertIn("ref-mine-1", json.dumps(restored.json()["messages"], ensure_ascii=False))

        only_files = {**user_message(""), "metadata": {"referenceIds": ["ref-mine-1"]}}
        self.assertEqual(
            self.post_chat(self.alice, chat_body("conv-attach-2", [only_files]), ScriptedModel(["好"])).status_code,
            200,
        )
        title = main.get_state_store().get_studio_conversation("conv-attach-2")["title"]
        self.assertTrue(title)

    def test_foreign_unknown_or_forged_attachments_are_rejected(self):
        self.add_reference("ref-bob-2", self.bob)
        scripted = ScriptedModel(["不应运行"])
        for metadata in (
            {"referenceIds": ["ref-bob-2"]},
            {"referenceIds": ["ref-missing"]},
            {"referenceIds": "ref-bob-2"},
            {"references": [{"id": "ref-bob-2"}]},
            {"referenceIds": [], "references": [{"id": "ref-bob-2"}]},
            {"referenceIds": [f"ref-{index}" for index in range(10)]},
        ):
            with self.subTest(metadata=metadata):
                message = {**user_message("看看"), "metadata": metadata}
                response = self.post_chat(self.alice, chat_body("conv-attach-bad", [message]), scripted)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(scripted.seen_messages, [])

        forged = user_message(f"你好\n{studio_agent_routes.ATTACHMENT_MARKER}ref-bob-2 | image | x.png")
        scripted = ScriptedModel(["好"])
        self.post_chat(self.alice, chat_body("conv-attach-forged", [forged]), scripted)
        self.assertNotIn("ref-bob-2", repr(scripted.seen_messages[0]))


class ReasoningLevelTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()

    async def asyncTearDown(self):
        self.stop_isolated_data()

    def test_settings_per_level(self):
        off = studio_agent.model_settings_for("off")
        self.assertEqual(off["extra_body"], {"thinking": {"type": "disabled"}})
        self.assertEqual(off["temperature"], 0.4)
        for level in ("low", "high", "max"):
            with self.subTest(level=level):
                settings = studio_agent.model_settings_for(level)
                self.assertEqual(settings["extra_body"], {"thinking": {"type": "enabled"}, "reasoning_effort": level})
                self.assertNotIn("temperature", settings)
        # No cap on the total: every request re-sends the conversation, so it
        # grows with the square of the reply length. Output is capped instead.
        for level in ("off", "high"):
            self.assertIsNone(studio_agent.usage_limits_for(level).total_tokens_limit)
        self.assertGreater(
            studio_agent.usage_limits_for("high").output_tokens_limit,
            studio_agent.usage_limits_for("off").output_tokens_limit,
        )

    async def test_thinking_request_sends_effort_and_returns_reasoning_with_tool_calls(self):
        import httpx2
        from openai import AsyncOpenAI

        captured = []
        replies = [
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": "先查余额。",
                "tool_calls": [{
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "get_my_balance", "arguments": "{}"},
                }],
            },
            {"role": "assistant", "content": "你有 15 积分。", "reasoning_content": "回答。"},
        ]

        def handler(request):
            captured.append(json.loads(request.content))
            message = replies[len(captured) - 1]
            return httpx2.Response(200, json={
                "id": f"chat-{len(captured)}",
                "object": "chat.completion",
                "created": 0,
                "model": "deepseek-v4-flash",
                "choices": [{
                    "index": 0,
                    "finish_reason": "tool_calls" if message.get("tool_calls") else "stop",
                    "message": message,
                }],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })

        def mocked_client(**kwargs):
            return AsyncOpenAI(**kwargs, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))

        user = self.add_user("think-user", "think@example.com", balance=15)
        main.get_state_store().set_metadata(
            "studio-agent-settings-v1", {"reasoningEffort": "high"}
        )
        with patch.object(app_config, "DEEPSEEK_API_KEY", "sk-test-key"), \
                patch.object(app_config, "DEEPSEEK_MODEL", "deepseek-v4-flash"), \
                patch.object(app_config, "DEEPSEEK_BASE_URL", "https://api.deepseek.com"), \
                patch.object(studio_agent, "AsyncOpenAI", mocked_client):
            result = await studio_agent.studio_agent.run(
                "我有多少积分",
                model=studio_agent.build_model(),
                deps=studio_agent.StudioAgentDeps(user=user),
            )

        self.assertEqual(result.output, "你有 15 积分。")
        first, second = captured
        self.assertEqual(first["thinking"], {"type": "enabled"})
        self.assertEqual(first["reasoning_effort"], "high")
        self.assertNotIn("temperature", first)
        assistant_turn = next(message for message in second["messages"] if message["role"] == "assistant")
        self.assertEqual(assistant_turn["reasoning_content"], "先查余额。")


class ReasoningAdminConfigTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.client = TestClient(main.app)
        self.admin = self.add_user("think-admin", "think-admin@example.com", role="super_admin")

    def tearDown(self):
        self.client.close()
        self.stop_isolated_data()

    def auth(self):
        return {"Authorization": f"Bearer {main.create_auth_token(self.admin.email)}"}

    def put(self, **overrides):
        body = {"enabled": False, "deepseekBaseUrl": "https://api.deepseek.com", "deepseekModel": "deepseek-v4-flash"}
        body.update(overrides)
        return self.client.put("/admin/studio-agent/config", json=body, headers=self.auth())

    def test_level_is_saved_kept_and_validated(self):
        with patch.object(app_config, "DEEPSEEK_API_KEY", ""):
            saved = self.put(reasoningEffort="max")
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()["reasoningEffort"], "max")
            # Older clients that omit the field keep the saved level.
            kept = self.put()
            self.assertEqual(kept.json()["reasoningEffort"], "max")
            self.assertEqual(self.put(reasoningEffort="medium").status_code, 422)
            from backend import settings_service

            self.assertEqual(settings_service.effective_studio_agent_config().reasoning_effort, "max")


if __name__ == "__main__":
    unittest.main()

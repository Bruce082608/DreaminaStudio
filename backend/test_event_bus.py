"""Event bus + realtime stream tests (pub/sub fan-out and SSE delivery)."""
import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import Request
from fastapi.testclient import TestClient

from backend import agent_service, app_config, auth, deps, local_agent, main
from backend.event_bus import EventBus, user_topic
from backend.routes import agent_routes, auth_routes, local_agent_routes
from backend.runtime_state import event_bus


class EventBusUnitTest(unittest.TestCase):
    def test_publish_reaches_every_subscriber(self):
        bus = EventBus()
        queues = [bus.subscribe(user_topic("u1")) for _ in range(3)]
        delivered = bus.publish(user_topic("u1"), {"type": "ping"})
        self.assertEqual(delivered, 3)
        for queue in queues:
            self.assertEqual(queue.get_nowait(), {"type": "ping"})

    def test_topics_are_isolated(self):
        bus = EventBus()
        queue = bus.subscribe(user_topic("u1"))
        bus.publish(user_topic("u2"), {"type": "ping"})
        self.assertTrue(queue.empty())

    def test_unsubscribe_stops_delivery_and_cleans_topic(self):
        bus = EventBus()
        queue = bus.subscribe(user_topic("u1"))
        bus.unsubscribe(user_topic("u1"), queue)
        self.assertEqual(bus.publish(user_topic("u1"), {"type": "ping"}), 0)
        self.assertNotIn(user_topic("u1"), bus.topics())

    def test_saturated_subscriber_drops_events_but_others_receive(self):
        bus = EventBus()
        slow = bus.subscribe(user_topic("u1"))
        fast = bus.subscribe(user_topic("u1"))
        for index in range(300):
            count = bus.publish(user_topic("u1"), {"type": "ping", "index": index})
            self.assertEqual(count, 2 if index < 256 else 1)
            self.assertEqual(fast.get_nowait()["index"], index)
        self.assertEqual(slow.qsize(), 256)
        self.assertTrue(fast.empty())

    def test_wait_cancellation_then_multiple_producers_wake_the_next_reader(self):
        async def scenario():
            bus = EventBus()
            queue = bus.subscribe("concurrent")
            first = asyncio.create_task(queue.get())
            await asyncio.sleep(0)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first

            def produce(worker):
                for index in range(50):
                    bus.publish("concurrent", {"worker": worker, "index": index})

            expected = list(range(50))
            received = {i: [] for i in range(4)}
            jobs = [asyncio.create_task(asyncio.to_thread(produce, i)) for i in received]
            for _ in range(200):
                event = await queue.get()
                received[event["worker"]].append(event["index"])
            await asyncio.gather(*jobs)
            self.assertEqual(received, {i: expected for i in range(4)})
            self.assertTrue(queue.empty())
            self.assertEqual(await asyncio.to_thread(bus.publish, "concurrent", {"tail": True}), 1)
            self.assertEqual(queue.get_nowait(), {"tail": True})

        asyncio.run(asyncio.wait_for(scenario(), 5))

    def test_worker_burst_is_bounded_before_the_subscriber_loop_resumes(self):
        async def scenario():
            bus = EventBus()
            queue = bus.subscribe("busy")
            counts = []
            worker = threading.Thread(
                target=lambda: counts.extend(bus.publish("busy", {"i": i}) for i in range(2000))
            )
            with self.assertLogs("dreamina_backend", level="WARNING") as logs:
                worker.start()
                worker.join()
                await asyncio.sleep(0)
            self.assertEqual(sum(counts), 256)
            self.assertEqual(len(logs.records), 1)
            self.assertEqual([queue.get_nowait()["i"] for _ in range(256)], list(range(256)))
            self.assertTrue(queue.empty())
            self.assertEqual(bus.publish("busy", {"i": 3000}), 1)
            self.assertEqual(await queue.get(), {"i": 3000})

        asyncio.run(scenario())

    def test_worker_then_loop_publish_cannot_reverse_event_order(self):
        async def scenario():
            bus = EventBus()
            queue = bus.subscribe("ordered")
            worker = threading.Thread(target=bus.publish, args=("ordered", {"i": 1}))
            worker.start()
            worker.join()
            bus.publish("ordered", {"i": 2})
            first = queue.get_nowait()
            second = await asyncio.wait_for(queue.get(), 1)
            self.assertEqual([first, second], [{"i": 1}, {"i": 2}])

        asyncio.run(scenario())

    def test_publish_from_worker_thread_wakes_waiting_subscriber(self):
        bus = EventBus()

        async def scenario():
            queue = bus.subscribe(user_topic("u1"))
            worker = threading.Thread(
                target=bus.publish, args=(user_topic("u1"), {"type": "ping"})
            )
            loop = asyncio.get_running_loop()
            loop.call_later(0.05, worker.start)
            return await asyncio.wait_for(queue.get(), timeout=2)

        self.assertEqual(asyncio.run(scenario()), {"type": "ping"})


class RunEventSigningTest(unittest.TestCase):
    def test_published_run_links_are_signed(self):
        bus_queue = event_bus.subscribe(user_topic("sign-user"))
        try:
            agent_service.publish_run_event({
                "id": "run-sign",
                "userId": "sign-user",
                "finalVideoUrl": "/api/outputs/run-sign/scene/final.mp4",
                "scenes": [{
                    "id": "scene",
                    "videoUrl": "/api/outputs/run-sign/scene/final.mp4",
                    "mediaUrls": ["/api/outputs/run-sign/scene/final.mp4"],
                }],
            })
            run = bus_queue.get_nowait()["run"]
        finally:
            event_bus.unsubscribe(user_topic("sign-user"), bus_queue)
        self.assertIn("signature=", run["finalVideoUrl"])
        self.assertIn("signature=", run["scenes"][0]["videoUrl"])
        self.assertIn("signature=", run["scenes"][0]["mediaUrls"][0])


class RealtimeStreamTest(unittest.TestCase):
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
        main.login_failure_limiter._entries.clear()
        self.client = TestClient(main.app)
        self.user = self.add_user(
            user_id="stream-user", email="stream-user@example.com"
        )

    def tearDown(self):
        main.login_failure_limiter._entries.clear()
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def add_user(self, *, user_id: str, email: str, role: str = "user") -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name="Stream User",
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

    def store_notification(self, *, title: str, created_at: float) -> dict:
        store = app_config.get_state_store()
        return store.create_notification(
            {
                "id": f"note-{title}",
                "eventKey": f"event-{title}",
                "recipientUserId": self.user.id,
                "type": "admin_message",
                "severity": "info",
                "title": title,
                "message": f"body-{title}",
                "createdAt": created_at,
            }
        )

    def test_admin_notification_publishes_to_recipient_topic(self):
        queue = event_bus.subscribe(user_topic(self.user.id))
        try:
            admin = self.add_user(
                user_id="stream-admin",
                email="stream-admin@example.com",
                role="admin",
            )
            response = self.client.post(
                "/admin/notifications",
                headers=self.headers_for(admin.email),
                json={
                    "audience": "user",
                    "recipientUserId": self.user.id,
                    "title": "总线通知",
                    "message": "通过事件总线送达",
                    "idempotencyKey": "bus-test-1",
                },
            )
            self.assertEqual(response.status_code, 200, response.text)

            delivered = []
            while not queue.empty():
                delivered.append(queue.get_nowait())
            notifications = [
                event["notification"]
                for event in delivered
                if event.get("type") == "notification"
            ]
            self.assertTrue(
                any(item.get("title") == "总线通知" for item in notifications),
                f"expected pushed notification, got {delivered}",
            )
        finally:
            event_bus.unsubscribe(user_topic(self.user.id), queue)

    def stream_request(self):
        request = Request({"type": "http", "method": "GET", "headers": []})
        request.is_disconnected = AsyncMock(return_value=False)
        account = app_config.get_state_store().get_user(user_id=self.user.id)
        token = main.create_auth_token(self.user.email, account.get("tokenVersion", 0))
        user = deps.get_current_user("Bearer " + token, request)
        return request, user

    def test_progress_burst_cannot_hide_deletion_or_account_refresh(self):
        async def scenario():
            request, user = self.stream_request()
            topic = user_topic(user.id)
            runs = (await agent_routes.stream_agent_events(request, user)).body_iterator
            notices = (await auth_routes.stream_notifications(request, current_user=user)).body_iterator
            try:
                await anext(runs)
                for _ in range(4):
                    await anext(notices)
                for i in range(300):
                    event_bus.publish(topic, {
                        "type": "agent_run",
                        "run": {"id": "fast", "userId": user.id, "status": "generating", "updatedAt": i},
                    })
                event_bus.publish(topic, {"type": "agent_run_deleted", "runId": "fast", "userId": user.id})
                event_bus.publish(topic, {"type": "account_changed"})
                with self.subTest(channel="runs"):
                    self.assertIn("event: agent_run_deleted", await asyncio.wait_for(anext(runs), 1))
                with self.subTest(channel="account"):
                    self.assertIn("event: account", await asyncio.wait_for(anext(notices), 1))
            finally:
                await runs.aclose()
                await notices.aclose()
            self.assertEqual(event_bus.subscriber_count(topic), 0)

        asyncio.run(scenario())

    def test_overloaded_stream_drains_a_contiguous_prefix_then_forces_reconnect(self):
        async def scenario():
            request, user = self.stream_request()
            topic = user_topic(user.id)
            stream = (await auth_routes.stream_notifications(request, current_user=user)).body_iterator
            try:
                with patch("backend.event_bus._SUBSCRIBER_QUEUE_MAX", 3):
                    for _ in range(4):
                        await anext(stream)
                for i in range(4):
                    notification = self.store_notification(title=f"burst-{i}", created_at=100 + i)
                    event_bus.publish(topic, {"type": "notification", "notification": notification})
                self.assertIn("burst-0", await asyncio.wait_for(anext(stream), 1))
                last = self.store_notification(title="after-gap", created_at=104)
                event_bus.publish(topic, {"type": "notification", "notification": last})
                self.assertIn("burst-1", await asyncio.wait_for(anext(stream), 1))
                self.assertIn("burst-2", await asyncio.wait_for(anext(stream), 1))
                with self.assertRaises(StopAsyncIteration):
                    await asyncio.wait_for(anext(stream), 1)
            finally:
                await stream.aclose()
            self.assertEqual(event_bus.subscriber_count(topic), 0)

            resumed = (await auth_routes.stream_notifications(request, after=102, current_user=user)).body_iterator
            try:
                for _ in range(2):
                    await anext(resumed)
                self.assertIn("burst-3", await asyncio.wait_for(anext(resumed), 1))
                self.assertIn("after-gap", await asyncio.wait_for(anext(resumed), 1))
            finally:
                await resumed.aclose()

        asyncio.run(scenario())

    def test_nonzero_cursor_replays_more_than_one_page_in_order_with_tied_times(self):
        # Rows 100..102 share a timestamp across the page boundary.
        expected = [f"burst-{i:03d}" for i in range(1, 108)]
        for i, title in enumerate(expected, 1):
            self.store_notification(title=title, created_at=1000 + (100 if 100 <= i <= 102 else i))

        async def scenario():
            request, user = self.stream_request()
            stream = (await auth_routes.stream_notifications(request, after=1000, current_user=user)).body_iterator
            received = []
            try:
                async for item in stream:
                    if item.startswith("event: control"):
                        break
                    if item.startswith("event: notification"):
                        received.append(json.loads(item.split("data: ", 1)[1])["title"])
                self.assertEqual(received, expected)
            finally:
                await stream.aclose()

            initial = (await auth_routes.stream_notifications(request, current_user=user)).body_iterator
            try:
                recent = []
                async for item in initial:
                    if item.startswith("event: control"):
                        break
                    if item.startswith("event: notification"):
                        recent.append(json.loads(item.split("data: ", 1)[1])["title"])
                self.assertEqual(recent, expected[-100:])
            finally:
                await initial.aclose()

        asyncio.run(asyncio.wait_for(scenario(), 5))

    def test_revocation_stops_queued_private_events_and_releases_subscribers(self):
        async def scenario():
            for route, opening, local in [
                (agent_routes.stream_agent_events, 1, False),
                (auth_routes.stream_notifications, 4, False),
                (local_agent_routes.events, 2, True),
            ]:
                with self.subTest(route=route.__name__):
                    request, user = self.stream_request()
                    topic = local_agent.topic(user.id) if local else user_topic(user.id)
                    response = await route(request, user) if local else await route(request, current_user=user)
                    stream = response.body_iterator
                    try:
                        for _ in range(opening):
                            await asyncio.wait_for(anext(stream), 2)
                        self.assertEqual(event_bus.subscriber_count(topic), 1)
                        if local:
                            event = {"type": "update", "bridgeId": "local", "event": {"text": "private"}}
                        elif opening == 1:
                            event = {"type": "agent_run_deleted", "runId": "private", "userId": user.id}
                        else:
                            event = {"type": "account_changed"}
                        event_bus.publish(topic, event)
                        store = app_config.get_state_store()
                        await asyncio.to_thread(store.update_user_metadata, user.id, increments=["tokenVersion"])
                        with self.assertRaises(StopAsyncIteration):
                            await asyncio.wait_for(anext(stream), 2)
                        self.assertEqual(event_bus.subscriber_count(topic), 0)
                    finally:
                        await stream.aclose()
        asyncio.run(scenario())

    def test_already_open_stream_observes_token_expiry_without_an_extra_event_query(self):
        async def scenario():
            request, user = self.stream_request()
            store = app_config.get_state_store()
            stream = (await agent_routes.stream_agent_events(request, user)).body_iterator
            try:
                await anext(stream)
                event = {"type": "agent_run_deleted", "runId": "private", "userId": user.id}
                with patch.object(store, "get_user", wraps=store.get_user) as queries:
                    for _ in range(20):
                        event_bus.publish(user_topic(user.id), event)
                        self.assertIn("private", await asyncio.wait_for(anext(stream), 2))
                    self.assertEqual(queries.call_count, 0)
                event_bus.publish(user_topic(user.id), event)
                with patch.object(time, "time", return_value=time.time() + auth.AUTH_TOKEN_TTL_SECONDS + 5):
                    with self.assertRaises(StopAsyncIteration):
                        await asyncio.wait_for(anext(stream), 2)
            finally:
                await stream.aclose()
        asyncio.run(scenario())

    def test_session_changes_between_authentication_and_first_snapshot_are_seen(self):
        async def scenario():
            request, user = self.stream_request()
            stream = (await agent_routes.stream_agent_events(request, user)).body_iterator
            store = app_config.get_state_store()
            store.update_user_role(user.id, "admin")
            try:
                with self.assertRaises(StopAsyncIteration):
                    await anext(stream)
            finally:
                await stream.aclose()
        asyncio.run(scenario())

    def test_reconnecting_notifications_include_grant_between_auth_and_subscription(self):
        admin = self.add_user(user_id="grant-admin", email="grant-admin@example.com", role="admin")
        store = app_config.get_state_store()
        topic = user_topic(self.user.id)

        async def scenario():
            request, user = self.stream_request()
            stream = (await auth_routes.stream_notifications(request, current_user=user)).body_iterator
            try:
                # The account event cannot reach a subscriber that hasn't started iterating.
                self.assertEqual(event_bus.subscriber_count(topic), 0)
                granted = await asyncio.to_thread(
                    self.client.post, f"/admin/users/{self.user.id}/credits",
                    headers=self.headers_for(admin.email),
                    json={"amount": 20, "reason": "reconnect", "idempotencyKey": "reconnect-grant"},
                )
                self.assertEqual(granted.status_code, 200)
                self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], 30)
                with patch.object(store, "get_user", wraps=store.get_user) as queries:
                    chunk = await asyncio.wait_for(anext(stream), 2)
                    while not chunk.startswith("event: session\n"):
                        chunk = await asyncio.wait_for(anext(stream), 2)
                    session = json.loads(chunk.split("data: ", 1)[1])
                    self.assertEqual(session, {"creditBalance": 30, "role": "user"})
                    for _ in range(10):
                        event_bus.publish(topic, {"type": "account_changed"})
                        self.assertIn("event: account", await asyncio.wait_for(anext(stream), 2))
                    self.assertEqual(queries.call_count, 1)
            finally:
                await stream.aclose()
            self.assertEqual(event_bus.subscriber_count(topic), 0)
        asyncio.run(scenario())

    def test_stream_invalidation_follows_commit_and_ignores_balance_changes(self):
        store = app_config.get_state_store()
        marker = store.session_revision(self.user.id)
        with self.assertRaisesRegex(RuntimeError, "aborted"):
            with store.transaction() as connection:
                store.update_user_metadata(self.user.id, increments=["tokenVersion"], connection=connection)
                self.assertIs(store.session_revision(self.user.id), marker)
                raise RuntimeError("aborted")
        self.assertIs(store.session_revision(self.user.id), marker)
        store.upsert_user({**store.get_user(user_id=self.user.id), "creditBalance": 100})
        self.assertIs(store.session_revision(self.user.id), marker)
        with store.transaction() as connection:
            store.update_user_metadata(self.user.id, increments=["tokenVersion"], connection=connection)
            self.assertIs(store.session_revision(self.user.id), marker)
        self.assertIsNot(store.session_revision(self.user.id), marker)
        self.assertFalse(store._session_writes)

    def test_notification_stream_delivers_catch_up_then_pushed_event(self):
        from backend.routes import auth_routes

        self.store_notification(title="历史通知", created_at=time.time())

        class FakeRequest:
            def __init__(self):
                self.disconnect_after = 5
                self.calls = 0

            async def is_disconnected(self):
                self.calls += 1
                return self.calls > self.disconnect_after

        async def scenario():
            response = await auth_routes.stream_notifications(
                request=FakeRequest(),
                after=0,
                current_user=self.user,
            )
            generator = response.body_iterator
            chunks = []

            async def feeder():
                await asyncio.sleep(0.05)
                event_bus.publish(
                    user_topic(self.user.id),
                    {
                        "type": "notification",
                        "notification": self.store_notification(
                            title="实时通知", created_at=time.time() + 1
                        ),
                    },
                )
                event_bus.publish(user_topic(self.user.id), {
                    "type": "notification",
                    "notification": {"type": "admin_banner", "title": "横幅正文"},
                })
                event_bus.publish(user_topic(self.user.id), {"type": "banner_changed"})
                event_bus.publish(user_topic(self.user.id), {"type": "account_changed"})
                event_bus.publish(user_topic(self.user.id), {"type": "site_control", "control": {"paused": False}})

            feeder_task = asyncio.create_task(feeder())
            try:
                async for chunk in generator:
                    chunks.append(chunk)
            finally:
                await feeder_task
            return chunks

        chunks = asyncio.run(scenario())
        joined = "".join(chunks)
        self.assertIn("历史通知", joined)
        self.assertIn("实时通知", joined)
        self.assertEqual(joined.count("event: banner"), 3)
        self.assertEqual(joined.count("event: control"), 2)
        self.assertEqual(joined.count("event: account"), 1)
        session = next(chunk for chunk in chunks if chunk.startswith("event: session\n"))
        self.assertEqual(json.loads(session.split("data: ", 1)[1]), {
            "creditBalance": self.user.creditBalance, "role": self.user.role,
        })
        self.assertNotIn("横幅正文", joined)
        self.assertEqual(event_bus.subscriber_count(user_topic(self.user.id)), 0)

    def test_agent_events_stream_emits_snapshot_then_live_update(self):
        from backend.routes import agent_routes

        now = time.time()
        run = main.AgentRun(
            id="stream-run-1",
            userId=self.user.id,
            userEmail=self.user.email,
            status="generating",
            stage="jimeng_generating",
            idea="a quiet lake",
            duration=5,
            style="realistic",
            ratio="16:9",
            createdAt=now,
            updatedAt=now,
        )
        main.agent_runs[run.id] = run

        class FakeRequest:
            def __init__(self):
                self.disconnect_after = 1
                self.calls = 0

            async def is_disconnected(self):
                self.calls += 1
                return self.calls > self.disconnect_after

        async def scenario():
            response = await agent_routes.stream_agent_events(
                request=FakeRequest(),
                current_user=self.user,
            )
            generator = response.body_iterator
            chunks = []

            async def feeder():
                await asyncio.sleep(0.05)
                updated = run.model_copy(update={"status": "completed"})
                publish_payload = agent_service.agent_run_storage_payload(updated)
                event_bus.publish(
                    user_topic(self.user.id),
                    {"type": "agent_run", "run": publish_payload},
                )

            feeder_task = asyncio.create_task(feeder())
            try:
                async for chunk in generator:
                    chunks.append(chunk)
            finally:
                await feeder_task
            return chunks

        try:
            chunks = asyncio.run(scenario())
        finally:
            main.agent_runs.pop(run.id, None)
        joined = "".join(chunks)
        self.assertIn("stream-run-1", joined)
        self.assertIn("completed", joined)
        self.assertEqual(event_bus.subscriber_count(user_topic(self.user.id)), 0)


if __name__ == "__main__":
    unittest.main()

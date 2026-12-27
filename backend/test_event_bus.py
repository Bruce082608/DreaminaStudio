"""Event bus + realtime stream tests (pub/sub fan-out and SSE delivery)."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import agent_service, app_config, main
from backend.event_bus import EventBus, user_topic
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
            bus.publish(user_topic("u1"), {"type": "ping", "index": index})
        self.assertEqual(slow.qsize(), 256)
        self.assertEqual(fast.qsize(), 256)


    def test_publish_from_worker_thread_wakes_waiting_subscriber(self):
        import threading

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

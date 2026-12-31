"""「我的 agent」: pairing, routing between one user's page and computers, removal."""
import asyncio
import json
import threading
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from backend import app_config, auth, local_agent, main
from backend.routes import local_agent_routes
from backend.runtime_state import event_bus
from backend.test_studio_agent import IsolatedDataMixin


class LocalAgentTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        local_agent.reset()
        self.limits = [
            patch.object(local_agent_routes, name, local_agent_routes.BoundedFailureLimiter(window_seconds=60, max_attempts=5))
            for name in ("pairing_limiter", "code_failure_limiter")
        ]
        for limit in self.limits:
            limit.start()
        self.alice = self.add_user("agent-alice", "alice@example.com")
        self.bob = self.add_user("agent-bob", "bob@example.com")
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()
        for limit in self.limits:
            limit.stop()
        local_agent.reset()
        self.stop_isolated_data()

    def web(self, method, path, user=None, **kwargs):
        token = main.create_auth_token((user or self.alice).email)
        return self.client.request(method, f"/local-agent{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs)

    def bridge(self, path, token="", **payload):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.post(f"/local-agent/bridge{path}", headers=headers, json=payload)

    def poll(self, token, instance="instance-1", agents=()):
        return asyncio.create_task(self.bridge("/poll", token, instance=instance, agents=list(agents)))

    async def pair(self, user=None, token="", name="书房电脑"):
        pairing = (await self.web("POST", "/pairings", user)).json()
        response = await self.bridge("/pair", token, code=pairing["code"], name=name, platform="win32")
        return pairing, response

    async def connected(self, user=None):
        """A paired computer whose bridge is waiting for commands."""
        _, response = await self.pair(user)
        paired = response.json()
        waiting = self.poll(paired["token"], agents=[{"id": "codex", "name": "Codex"}])
        await asyncio.sleep(0.05)
        return paired, waiting

    async def idle_bridge(self):
        paired = (await self.pair())[1].json()
        with patch.object(local_agent, "POLL_SECONDS", 0):
            self.assertEqual((await self.poll(paired["token"])).json(), {"commands": []})
        return paired

    async def queue_command(self, paired):
        bridge_id = paired["bridgeId"]
        call = asyncio.create_task(self.web(
            "POST", f"/bridges/{bridge_id}/call", json={"payload": "{}", "signature": "s" * 43},
        ))
        self.addAsyncCleanup(self.finish_call, call)

        async def queued():
            while not local_agent._connections[bridge_id].commands:
                self.assertFalse(call.done())
                await asyncio.sleep(0)
        await asyncio.wait_for(queued(), 2)
        return call

    @staticmethod
    async def finish_call(call):
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)

    async def test_revoked_browser_cannot_finish_pairing(self):
        issued = (await self.web("POST", "/pairings")).json()
        main.get_state_store().update_user_metadata(self.alice.id, increments=["tokenVersion"])
        result = await self.bridge("/pair", code=issued["code"], name="本机")
        self.assertEqual(result.status_code, 400)
        self.assertEqual(main.get_state_store().list_local_agent_bridges(self.alice.id), [])

    async def test_concurrent_pairings_commit_once_outside_the_event_loop(self):
        code = (await self.web("POST", "/pairings")).json()["code"]
        store = main.get_state_store()
        loop_thread = threading.get_ident()
        writers = []
        insert = store.create_local_agent_bridge

        def observe(**kwargs):
            writers.append(threading.get_ident())
            return insert(**kwargs)

        with patch.object(store, "create_local_agent_bridge", side_effect=observe):
            results = await asyncio.gather(*(self.bridge("/pair", code=code) for _ in range(4)))
        self.assertEqual(sorted(result.status_code for result in results), [200, 400, 400, 400])
        self.assertEqual(len(writers), 1)
        self.assertNotIn(loop_thread, writers)
        self.assertEqual(len(store.list_local_agent_bridges(self.alice.id)), 1)

    async def test_disconnect_signal_is_not_lost_when_a_command_arrives_during_the_check(self):
        paired = await self.idle_bridge()
        bridge = local_agent.authenticate_bridge(paired["token"])
        checks = 0

        async def disconnected():
            nonlocal checks
            checks += 1
            if checks == 1:
                await self.queue_command(paired)
                return True
            return False

        with patch.object(local_agent, "POLL_CHECK_SECONDS", 0.01):
            abandoned = await local_agent.poll(
                bridge, instance="instance-1", version="", agents=[], disconnected=disconnected,
            )
        self.assertEqual(abandoned, [])
        accepted = await asyncio.wait_for(self.poll(paired["token"]), 2)
        self.assertEqual(len(accepted.json()["commands"]), 1)

    async def test_disconnected_browser_is_checked_even_when_asgi_has_not_cancelled_it(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        connection = local_agent._connections[paired["bridgeId"]]
        pending = next(iter(connection.calls.values()))

        async def closed():
            return True

        pending.disconnected = closed
        self.assertEqual((await self.poll(paired["token"])).json(), {"commands": []})
        self.assertEqual((await asyncio.wait_for(call, 2)).status_code, 409)

    async def test_cancelled_http_call_is_never_sent_on_the_next_poll(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        await self.finish_call(call)
        with patch.object(local_agent, "POLL_SECONDS", 0):
            self.assertEqual((await self.poll(paired["token"])).json(), {"commands": []})

    async def test_revocation_after_queueing_prevents_delivery_but_keeps_paired_device(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        main.get_state_store().update_user_metadata(self.alice.id, increments=["tokenVersion"])
        with patch.object(local_agent, "POLL_SECONDS", 0):
            self.assertEqual((await self.poll(paired["token"])).json(), {"commands": []})
        self.assertEqual((await asyncio.wait_for(call, 2)).status_code, 401)
        self.assertEqual(len(main.get_state_store().list_local_agent_bridges(self.alice.id)), 1)

    async def test_removal_during_last_disconnect_check_discards_the_command(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        bridge = local_agent.authenticate_bridge(paired["token"])

        async def disconnected():
            response = await self.web("DELETE", f"/bridges/{bridge['id']}")
            self.assertEqual(response.status_code, 200)
            return False

        with self.assertRaises(HTTPException) as removed:
            await local_agent.poll(bridge, instance="instance-1", version="", agents=[], disconnected=disconnected)
        self.assertEqual(removed.exception.status_code, 401)
        self.assertEqual((await call).status_code, 409)

    async def test_takeover_completes_queued_caller_immediately(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        with patch.object(local_agent, "POLL_SECONDS", 0):
            self.assertEqual((await self.poll(paired["token"], instance="instance-2")).json(), {"commands": []})
        done, _ = await asyncio.wait({call}, timeout=1)
        self.assertIn(call, done)
        self.assertEqual(call.result().status_code, 409)

    async def test_session_rotation_during_poll_does_not_signal_a_permanent_takeover(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        store = main.get_state_store()
        read = store.local_agent_owner

        def rotate_after_read(bridge_id):
            result = read(bridge_id)
            if not result.get("tokenVersion"):
                store.update_user_metadata(self.alice.id, increments=["tokenVersion"])
            return result

        with patch.object(store, "local_agent_owner", side_effect=rotate_after_read):
            poll = await self.poll(paired["token"])
        # The desktop process exits on 409. A web login change must keep
        # the device paired while rejecting just the stale command.
        self.assertEqual(poll.status_code, 200, poll.text)
        self.assertEqual(poll.json(), {"commands": []})
        self.assertEqual((await call).status_code, 401)

    async def test_expired_web_authority_cannot_pair_or_release_a_command(self):
        paired = await self.idle_bridge()
        with patch.object(auth, "AUTH_TOKEN_TTL_SECONDS", 30):
            issued = (await self.web("POST", "/pairings")).json()
            call = await self.queue_command(paired)
        with patch.object(time, "time", return_value=time.time() + 60), patch.object(local_agent, "POLL_SECONDS", 0):
            with self.subTest("pair"):
                self.assertEqual((await self.bridge("/pair", code=issued["code"])).status_code, 400)
            with self.subTest("command"):
                self.assertEqual((await self.poll(paired["token"])).json(), {"commands": []})
                self.assertEqual((await asyncio.wait_for(call, 2)).status_code, 401)

    async def test_late_reply_after_revocation_does_not_reach_the_old_browser(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        command = (await self.poll(paired["token"])).json()["commands"][0]
        main.get_state_store().update_user_metadata(self.alice.id, increments=["tokenVersion"])
        await self.bridge("/send", paired["token"], replies=[{"id": command["id"], "result": "late"}])
        response = await asyncio.wait_for(call, 2)
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("late", response.text)

    async def test_retired_bridge_events_are_not_forwarded_as_the_new_instance(self):
        paired = await self.idle_bridge()
        with patch.object(local_agent, "POLL_SECONDS", 0):
            await self.bridge("/poll", paired["token"], instance="instance-2", instanceOnSend=True)
        topic = local_agent.topic(self.alice.id)
        feed = event_bus.subscribe(topic)
        try:
            for origin in ({"instance": "instance-1"}, {}):
                with self.subTest(origin=origin):
                    response = await self.bridge("/send", paired["token"], events=[{"seq": 1}], **origin)
                    self.assertEqual(response.status_code, 409)
                    self.assertTrue(feed.empty())
            accepted = await self.bridge("/send", paired["token"], instance="instance-2", events=[{"seq": 2}])
            self.assertEqual(accepted.status_code, 200)
            self.assertEqual(feed.get_nowait()["event"], {"seq": 2})
        finally:
            event_bus.unsubscribe(topic, feed)

    async def test_pairing_is_single_use_and_stores_only_a_hash(self):
        pairing, response = await self.pair()
        paired = response.json()
        self.assertEqual(paired["account"], "alice@example.com")
        self.assertEqual((await self.web("GET", f"/pairings/{pairing['id']}")).json(), {"status": "paired", "bridgeId": paired["bridgeId"]})
        self.assertEqual((await self.web("GET", f"/pairings/{pairing['id']}", self.bob)).json()["status"], "expired")
        self.assertEqual((await self.bridge("/pair", code=pairing["code"])).status_code, 400)
        with app_config.get_state_store().connection() as connection:
            row = dict(connection.execute("SELECT * FROM local_agent_bridges").fetchone())
        self.assertNotIn(paired["token"], json.dumps(row))
        self.assertEqual((await self.web("GET", "/bridges")).json()["bridges"][0]["name"], "书房电脑")
        self.assertEqual((await self.web("GET", "/bridges", self.bob)).json()["bridges"], [])

    async def test_codes_expire_and_guessing_is_limited(self):
        pairing = (await self.web("POST", "/pairings")).json()
        with patch.object(local_agent.time, "time", return_value=time.time() + 601):
            self.assertEqual((await self.bridge("/pair", code=pairing["code"])).status_code, 400)
        for _ in range(4):
            self.assertEqual((await self.bridge("/pair", code="AAAAAAAAAAAA")).status_code, 400)
        self.assertEqual((await self.bridge("/pair", code="AAAAAAAAAAAA")).status_code, 429)

    async def test_authorising_another_browser_keeps_the_same_computer(self):
        paired = (await self.pair())[1].json()
        pairing, response = await self.pair(token=paired["token"])
        self.assertEqual(response.json(), {"bridgeId": paired["bridgeId"], "account": "alice@example.com"})
        self.assertEqual((await self.web("GET", f"/pairings/{pairing['id']}")).json()["bridgeId"], paired["bridgeId"])
        # Another account on the same computer becomes a separate connection.
        other = (await self.pair(self.bob, token=paired["token"]))[1].json()
        self.assertNotEqual(other["bridgeId"], paired["bridgeId"])
        self.assertIn("token", other)

    async def test_legacy_running_bridge_cannot_silently_replace_its_account(self):
        paired = await self.idle_bridge()
        call = await self.queue_command(paired)
        token = paired["token"]
        invite = (await self.web("POST", "/pairings", self.bob)).json()
        # 1.1.1 does not send a process identity with pairs or replies.
        switched = await self.bridge("/pair", token, code=invite["code"], version="1.1.1")
        self.assertEqual(switched.status_code, 409)
        self.assertEqual((await self.web("GET", "/bridges", self.bob)).json()["bridges"], [])
        command = (await self.poll(token)).json()["commands"][0]
        await self.bridge("/send", token, replies=[{"id": command["id"], "result": "alice"}])
        self.assertEqual((await call).json(), {"result": "alice"})
        # Once the process stops polling, the second account may pair separately.
        local_agent._connections[paired["bridgeId"]].seen_at -= local_agent.ONLINE_SECONDS + 1
        retry = await self.bridge("/pair", token, code=invite["code"], version="1.1.1")
        self.assertEqual(retry.status_code, 200)
        self.assertNotEqual(retry.json()["bridgeId"], paired["bridgeId"])

    async def test_live_browser_pairing_requires_the_same_persisted_device_after_restart(self):
        paired = await self.idle_bridge()
        local_agent.reset()  # The relay forgot the live process, not the persisted device.
        args = {"activeBridgeId": paired["bridgeId"], "version": "1.1.3"}
        invite = (await self.web("POST", "/pairings", self.bob)).json()
        switched = await self.bridge("/pair", paired["token"], code=invite["code"], **args)
        self.assertEqual(switched.status_code, 409)
        self.assertEqual((await self.web("GET", "/bridges", self.bob)).json()["bridges"], [])
        same = (await self.web("POST", "/pairings")).json()
        missing = await self.bridge("/pair", code=same["code"], **args)
        self.assertEqual(missing.status_code, 409)
        added = await self.bridge("/pair", paired["token"], code=same["code"], **args)
        self.assertEqual(added.json(), {"bridgeId": paired["bridgeId"], "account": self.alice.email})

    async def test_command_reaches_only_the_owners_computer_and_returns_its_answer(self):
        paired, waiting = await self.connected()
        command = {"payload": '{"method":"sessions"}', "signature": "s" * 43}
        stranger = await self.web("POST", f"/bridges/{paired['bridgeId']}/call", self.bob, json=command)
        self.assertEqual(stranger.status_code, 409)

        call = asyncio.create_task(self.web("POST", f"/bridges/{paired['bridgeId']}/call", json=command))
        received = (await waiting).json()["commands"]
        self.assertEqual([(item["payload"], item["signature"]) for item in received], [(command["payload"], command["signature"])])
        feed = event_bus.subscribe(local_agent.topic(self.alice.id))
        await self.bridge("/send", paired["token"], replies=[{"id": received[0]["id"], "result": {"sessions": []}}], events=[{"seq": 1}])
        self.assertEqual((await call).json(), {"result": {"sessions": []}})
        self.assertEqual(feed.get_nowait(), {"type": "update", "bridgeId": paired["bridgeId"], "event": {"seq": 1}})
        event_bus.unsubscribe(local_agent.topic(self.alice.id), feed)

    async def test_agent_errors_and_offline_computers_are_reported(self):
        paired, waiting = await self.connected()
        path = f"/bridges/{paired['bridgeId']}/call"
        command = {"payload": "{}", "signature": "s" * 43}
        call = asyncio.create_task(self.web("POST", path, json=command))
        command_id = (await waiting).json()["commands"][0]["id"]
        await self.bridge("/send", paired["token"], replies=[{"id": command_id, "error": "Codex 还没有登录"}])
        failed = await call
        self.assertEqual((failed.status_code, failed.json()["detail"]), (422, "Codex 还没有登录"))

        with patch.object(local_agent, "CALL_TIMEOUT_SECONDS", 0.05):
            self.assertEqual((await self.web("POST", path, json=command)).status_code, 504)
        # The abandoned command is not run later.
        with patch.object(local_agent, "POLL_SECONDS", 0.05):
            self.assertEqual((await self.poll(paired["token"])).json(), {"commands": []})
        with patch.object(local_agent, "ONLINE_SECONDS", 0):
            self.assertFalse((await self.web("GET", "/bridges")).json()["bridges"][0]["online"])
            self.assertEqual((await self.web("POST", path, json=command)).status_code, 409)

    async def test_newer_bridge_process_takes_over(self):
        paired, old = await self.connected()
        new = self.poll(paired["token"], instance="instance-2")
        self.assertEqual((await old).status_code, 409)
        self.assertEqual((await self.poll(paired["token"], instance="instance-1")).status_code, 409)
        call = asyncio.create_task(self.web("POST", f"/bridges/{paired['bridgeId']}/call", json={"payload": "{}", "signature": "s" * 43}))
        self.assertEqual(len((await new).json()["commands"]), 1)
        call.cancel()

    async def test_a_repeated_poll_replaces_the_lost_one(self):
        paired, lost = await self.connected()
        current = self.poll(paired["token"])
        self.assertEqual((await lost).json(), {"commands": []})
        call = asyncio.create_task(self.web("POST", f"/bridges/{paired['bridgeId']}/call", json={"payload": "{}", "signature": "s" * 43}))
        self.assertEqual(len((await current).json()["commands"]), 1)
        call.cancel()

    async def test_disconnect_retires_only_the_process_and_keeps_the_pairing(self):
        paired, waiting = await self.connected()
        path = f"/bridges/{paired['bridgeId']}"
        token = paired["token"]
        self.assertEqual((await self.web("POST", path + "/disconnect", self.bob)).status_code, 404)
        feed = event_bus.subscribe(local_agent.topic(self.alice.id))
        try:
            self.assertEqual((await self.web("POST", path + "/disconnect")).status_code, 200)
            self.assertEqual(feed.get_nowait()["type"], "bridges")
            self.assertEqual((await asyncio.wait_for(waiting, 2)).status_code, 409)
            self.assertEqual((await self.poll(token)).status_code, 409)
            self.assertEqual((await self.bridge("/send", token, events=[{"late": True}])).status_code, 409)
            self.assertTrue(feed.empty())
            saved = (await self.web("GET", "/bridges")).json()["bridges"][0]
            self.assertEqual(saved["id"], paired["bridgeId"])
            self.assertFalse(saved["online"])
            self.assertEqual(saved["agents"], [])
            self.assertEqual((await self.bridge("/send", token)).status_code, 200)
            with patch.object(local_agent, "POLL_SECONDS", 0):
                self.assertEqual((await self.poll(token, instance="restarted")).status_code, 200)
            self.assertTrue((await self.web("GET", "/bridges")).json()["bridges"][0]["online"])
            self.assertEqual((await self.poll(token)).status_code, 409)
        finally:
            event_bus.unsubscribe(local_agent.topic(self.alice.id), feed)

    async def test_disconnect_rejects_pending_calls_and_drops_unsent_commands(self):
        paired = await self.idle_bridge()
        pending = await self.queue_command(paired)
        await self.web("POST", f"/bridges/{paired['bridgeId']}/disconnect")
        self.assertEqual((await asyncio.wait_for(pending, 2)).status_code, 409)
        with patch.object(local_agent, "POLL_SECONDS", 0):
            self.assertEqual((await self.poll(paired["token"], instance="restarted")).json(), {"commands": []})

    async def test_removal_disconnects_at_once(self):
        paired, waiting = await self.connected()
        self.assertEqual((await self.web("DELETE", f"/bridges/{paired['bridgeId']}", self.bob)).status_code, 404)
        self.assertEqual((await self.web("DELETE", f"/bridges/{paired['bridgeId']}")).status_code, 200)
        self.assertEqual((await waiting).status_code, 401)
        self.assertEqual((await self.bridge("/send", paired["token"])).status_code, 401)
        # The computer can be connected again with a new code.
        self.assertEqual((await self.pair(token=paired["token"]))[1].status_code, 401)

    async def test_disabled_account_and_feature_switches(self):
        paired = (await self.pair())[1].json()
        with patch.object(app_config, "LOCAL_AGENT_ADMIN_ONLY", True):
            self.assertEqual((await self.web("GET", "/bridges")).status_code, 403)
            admin = self.add_user("agent-admin", "admin-agent@example.com", role="admin")
            self.assertEqual((await self.web("GET", "/bridges", admin)).status_code, 200)
        with patch.object(app_config, "LOCAL_AGENT_ENABLED", False):
            self.assertEqual((await self.bridge("/poll", paired["token"], instance="instance-1")).status_code, 503)
        users = main.load_users()
        users[self.alice.email].status = "disabled"
        main.save_users(users)
        self.assertEqual((await self.bridge("/poll", paired["token"], instance="instance-1")).status_code, 401)

    async def test_at_most_five_computers(self):
        with patch.object(local_agent_routes.pairing_limiter, "max_attempts", 100):
            for number in range(local_agent.MAX_BRIDGES_PER_USER):
                self.assertEqual((await self.pair(name=f"pc-{number}"))[1].status_code, 200)
            self.assertEqual((await self.pair())[1].status_code, 409)


if __name__ == "__main__":
    unittest.main()

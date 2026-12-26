"""「我的 agent」: pairing, routing between one user's page and computers, removal."""
import asyncio
import json
import time
import unittest
from unittest.mock import patch

import httpx

from backend import app_config, local_agent, main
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

"""Paid HTTP providers must never repeat a POST when its response is lost."""
from unittest.mock import AsyncMock, patch

import httpx

from backend import agent_service, app_config, ark_provider, main, minimax_provider, run_retries
from backend.generation_scheduler import GenerationAccount
from backend.jimeng_cli import JimengCliResult, JimengCliSubmissionUncertain
from backend.model_availability import set_model_availability
from backend.provider_errors import ExternalProviderError, ExternalTaskPending
from backend.test_account_pool_resilience import AccountPoolTestCase


LANES = (
    (ark_provider, "ark", "ark_seedance2.0", "720p"),
    (minimax_provider, "minimax", "minimax_h3", "768p"),
)


def fake_client(handler):
    return httpx.AsyncClient(base_url="https://generation.example.test", transport=httpx.MockTransport(handler))


class ProviderSubmissionTest(AccountPoolTestCase):
    async def test_lost_receipt_via_api_and_scheduler_holds_one_debit_across_restart(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver")
        self.addAsyncCleanup(client.aclose)
        for module, lane, model, resolution in LANES:
            with self.subTest(lane=lane):
                set_model_availability(model, True)
                self.scheduler.register_account(GenerationAccount(id=lane, backend=lane))
                calls = []
                durable_flags = []

                def accept_then_drop_receipt(request):
                    calls.append(request.method)
                    run_id = next(r.id for r in main.agent_runs.values() if r.jimengModel == model)
                    durable_flags.append(self.store.list_shots(run_id=run_id)[0]["externalSubmissionUncertain"])
                    raise httpx.ReadTimeout("lost receipt")

                with (
                    patch.object(app_config, lane.upper() + "_API_KEY", "fake-provider-key-0123456789"),
                    patch.object(module, "_client", lambda: fake_client(accept_then_drop_receipt)),
                    patch.object(self.scheduler, "max_attempts", 1),
                ):
                    response = await client.post(
                        "/agent/runs", headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
                        json={"taskType": "text2video", "idea": "清晨湖面", "duration": 5, "ratio": "16:9",
                              "jimengModel": model, "resolution": resolution},
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    run_id = response.json()["id"]
                    await self.scheduler.wait_idle(timeout=5)
                    agent_service.restore_persistent_state()
                    await agent_service.resume_persistent_tasks()
                    await run_retries.dispatch_ready_retries()
                    self.assertEqual(calls, ["POST"])
                    self.assertEqual(durable_flags, [True])
                    self.assertEqual(self.store.get_agent_run(run_id)["stage"], "manual_reconciliation")
                    self.assertEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=run_id)], ["debit"])

    async def test_unconfirmed_server_responses_stop_retries_but_connect_failures_are_safe(self):
        for module, lane, _, _ in LANES:
            for error in (httpx.ConnectTimeout("connect"), httpx.ReadTimeout("read"), 408, 502, 200):
                def respond(request):
                    if isinstance(error, Exception):
                        raise error
                    return httpx.Response(error, text="lost receipt")

                with (
                    self.subTest(lane=lane, error=error),
                    patch.object(module, "_auth_headers", return_value={}),
                    patch.object(module, "_client", lambda: fake_client(respond)),
                ):
                    safe = isinstance(error, httpx.ConnectTimeout)
                    with self.assertRaises(ExternalProviderError if safe else JimengCliSubmissionUncertain) as caught:
                        await module._create_task({})
                    self.assertEqual(agent_service.is_retryable_generation_error(caught.exception), safe)

    async def test_valid_receipt_survives_gateway_error(self):
        for module, lane, _, _ in LANES:
            field = "task_id" if lane == "minimax" else "id"
            for status, extra in (
                (502, {}), (429, {"error": {"code": "1002"}}),
                (529, {"error": {"code": "1002"}}),
                (200, {"base_resp": {"status_code": 1000}}),
                (200, {"error": {"code": "1002"}}),
            ):
                with (
                    self.subTest(lane=lane, status=status, extra=extra),
                    patch.object(module, "_auth_headers", return_value={}),
                    patch.object(module, "_client", lambda: fake_client(
                        lambda request: httpx.Response(status, json={field: "upstream-receipt", **extra}),
                    )),
                ):
                    self.assertEqual(await module._create_task({}), "upstream-receipt")

    async def test_minimax_529_receipt_is_persisted_then_only_polled_via_api(self):
        set_model_availability("minimax_h3", True)
        self.scheduler.register_account(GenerationAccount(id="minimax", backend="minimax"))
        self.scheduler.retry_base_seconds = 0.01
        calls = []
        receipts = []

        def gateway(request):
            calls.append(request.method)
            if request.method == "POST":
                return httpx.Response(529, json={"task_id": 12345, "base_resp": {"status_code": 1002}})
            run = next(iter(main.agent_runs.values()))
            receipts.append((request.url.path.split("/")[-1], self.store.list_shots(run_id=run.id)[0]["externalTaskId"]))
            if len(receipts) == 1:
                return httpx.Response(404, json={"task": {"id": "other", "status": "failed"}})
            return httpx.Response(200, json={"task": {"id": 12345, "status": "succeeded"}})

        delivery = JimengCliResult(video_url="https://media.example.test/ok.mp4", files=[], submit_id="12345")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as client:
            with (
                patch.object(app_config, "MINIMAX_API_KEY", "fake-provider-key-0123456789"),
                patch.object(minimax_provider, "_client", lambda: fake_client(gateway)),
                patch.object(minimax_provider, "_collect_success", AsyncMock(return_value=delivery)),
            ):
                response = await client.post(
                    "/agent/runs", headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
                    json={"taskType": "text2video", "idea": "清晨湖面", "duration": 5, "ratio": "16:9",
                          "jimengModel": "minimax_h3", "resolution": "768p"},
                )
                self.assertEqual(response.status_code, 200, response.text)
                await self.scheduler.wait_idle(timeout=3)
        run_id = response.json()["id"]
        self.assertEqual(calls, ["POST", "GET", "GET"])
        self.assertEqual(receipts, [("12345", "12345")] * 2)
        self.assertEqual(self.store.get_agent_run(run_id)["status"], "completed")
        self.assertEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=run_id)], ["debit"])

    async def test_poll_with_conflicting_receipts_or_redirect_is_not_delivery(self):
        for module, lane, model, resolution in LANES:
            for code, extra in ((200, {"task_id": "foreign"}), (302, {})):
                task = {"id": "original", "status": "succeeded", **extra}
                reply = {"task": task} if lane == "minimax" else task
                with (
                    self.subTest(lane=lane, code=code),
                    patch.object(module, f"get_{lane}_task", AsyncMock(return_value=(code, reply))),
                    patch.object(module, "_collect_success", AsyncMock()) as collect,
                ):
                    with self.assertRaises(ExternalTaskPending):
                        await getattr(module, f"wait_for_{lane}_task")(
                            "original", model=model, resolution=resolution, output_dir=self.data_dir, shot=None,
                            **({"has_input_video": False} if lane == "ark" else {}),
                        )
                    collect.assert_not_awaited()

    async def test_mismatched_poll_cannot_deliver_or_reject_original_task(self):
        for module, lane, model, resolution in LANES:
            for code, status in ((200, "succeeded"), (200, "failed"), (404, "failed"), (422, "failed")):
                task = {"id": "foreign", "status": status}
                reply = {"task": task} if lane == "minimax" else task
                with (
                    self.subTest(lane=lane, code=code, status=status),
                    patch.object(module, f"get_{lane}_task", AsyncMock(return_value=(code, reply))),
                    patch.object(module, "_collect_success", AsyncMock()) as collect,
                ):
                    with self.assertRaises(ExternalTaskPending) as pending:
                        await getattr(module, f"wait_for_{lane}_task")(
                            "original", model=model, resolution=resolution, output_dir=self.data_dir, shot=None,
                            **({"has_input_video": False} if lane == "ark" else {}),
                        )
                    self.assertEqual(pending.exception.submit_id, "original")
                    collect.assert_not_awaited()

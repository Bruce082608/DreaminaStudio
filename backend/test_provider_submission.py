"""Paid HTTP providers must never repeat a POST when its response is lost."""
import asyncio
import inspect
import json
import sqlite3
import time
from unittest.mock import AsyncMock, patch

import httpx

from backend import agent_service, app_config, ark_provider, main, minimax_provider, run_retries, runtime_state, zexi_provider
from backend import studio_actions, studio_agent
from backend.generation_scheduler import GenerationAccount
from backend.jimeng_cli import JimengCliResult, JimengCliSubmissionUncertain
from backend.model_availability import set_model_availability
from backend.provider_errors import ExternalProviderError, ExternalTaskPending
from backend.provider_submission import submission_headers
from backend.test_account_pool_resilience import AccountPoolTestCase
from backend.test_ark_provider import MP4_BYTES
from backend.test_director_paid_intent import plan
from backend.test_studio_agent import ScriptedModel, chat_body, stream_events, user_message


LANES = (
    (ark_provider, "ark", "ark_seedance2.0", "720p"),
    (minimax_provider, "minimax", "minimax_h3", "768p"),
)


def fake_client(handler):
    return httpx.AsyncClient(base_url="https://generation.example.test", transport=httpx.MockTransport(handler))


class ProviderSubmissionTest(AccountPoolTestCase):
    async def test_conflicting_gateway_json_is_not_a_receipt_or_rejection(self):
        for module, lane, _, _ in LANES:
            for body in (
                b'{"id":"A","id":"B"}',
                b'{"task_id":"A","task\\u005fid":"B"}',
                b'{"id":"A","code":1002,"message":"private-diagnostic"',
                b'{"id":"A","id":null,"message":"private-diagnostic"}',
            ):
                with (
                    self.subTest(lane=lane, body=body),
                    patch.object(module, "_auth_headers", return_value={}),
                    patch.object(module, "_client", lambda: fake_client(lambda _: httpx.Response(429, content=body))),
                ):
                    with self.assertRaises(JimengCliSubmissionUncertain) as caught:
                        await module._create_task({})
                    self.assertNotIn("private-diagnostic", agent_service.generation_error_detail(caught.exception))

    async def test_polling_gateway_cannot_hide_another_receipt_in_a_duplicate_key(self):
        for module, lane, model, resolution in LANES:
            for status in ("failed", "succeeded"):
                task = '{"id":"wrong","id":"owned","status":"' + status + '","message":"非公开"}'
                body = '{"task":' + task + '}' if lane == "minimax" else task
                with (
                    self.subTest(lane=lane, status=status),
                    patch.object(module, "_auth_headers", return_value={}),
                    patch.object(module, "_client", lambda: fake_client(
                        lambda _: httpx.Response(200, content=body.encode()),
                    )),
                    patch.object(module, "_collect_success", AsyncMock()) as collect,
                ):
                    with self.assertRaises(ExternalTaskPending) as caught:
                        await getattr(module, f"wait_for_{lane}_task")(
                            "owned", model=model, resolution=resolution, output_dir=self.data_dir, shot=None,
                            **({"has_input_video": False} if lane == "ark" else {}),
                        )
                    self.assertEqual(caught.exception.submit_id, "owned")
                    self.assertNotIn("非公开", agent_service.generation_error_detail(caught.exception))
                    collect.assert_not_awaited()

    async def test_poll_transport_failures_do_not_store_raw_request_diagnostics(self):
        for module, lane, model, resolution in LANES:
            with (
                self.subTest(lane=lane),
                patch.object(module, f"get_{lane}_task", AsyncMock(side_effect=httpx.ReadError("private-diagnostic"))),
            ):
                with self.assertRaises(ExternalTaskPending) as caught:
                    await getattr(module, f"wait_for_{lane}_task")(
                        "owned", model=model, resolution=resolution, output_dir=self.data_dir, shot=None,
                        **({"has_input_video": False} if lane == "ark" else {}),
                    )
                self.assertNotIn("private-diagnostic", agent_service.generation_error_detail(caught.exception))

    async def test_utf8_receipts_survive_gateway_messages(self):
        for module, lane, _, _ in LANES:
            with (
                self.subTest(lane=lane),
                patch.object(module, "_auth_headers", return_value={}),
                patch.object(module, "_client", lambda: fake_client(
                    lambda _: httpx.Response(202, content='{"id":"owned","message":"已受理"}'.encode()),
                )),
            ):
                self.assertEqual(await module._create_task({}), "owned")

    async def test_missing_local_checkpoint_only_downloads_the_same_order_with_original_credentials(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver")
        self.addAsyncCleanup(client.aclose)
        for module, lane, model, resolution in (*LANES, (zexi_provider, "zexi", "zexi_seedance-select-2.5", "720p")):
            with self.subTest(provider=lane):
                set_model_availability(model, True)
                account = GenerationAccount(id=lane, backend=lane)
                calls, queued = [], []
                original = "simulated-owner-A"
                key = original
                order = f"receipt_{lane}"
                http_client = httpx.AsyncClient
                upsert = self.store.upsert_agent_run

                async def enqueue(tasks, before_enqueue=None, **kwargs):
                    if before_enqueue and inspect.isawaitable(commit := before_enqueue()):
                        await commit
                    queued.extend(tasks)

                def gateway(request):
                    self.assertEqual(request.headers["Authorization"], f"Bearer {original}")
                    calls.append(request.method)
                    if request.method == "POST":
                        return httpx.Response(200, json={"task_id" if lane == "minimax" else "id": order})
                    self.assertIn(order, str(request.url))
                    status = {"id": order, "status": "succeeded"}
                    return httpx.Response(200, json={"task": status} if lane == "minimax" else status)

                def offline_client(**kwargs):
                    return http_client(transport=httpx.MockTransport(gateway), **kwargs)

                async def receive(*args, **kwargs):
                    folder = kwargs.get("output_dir") or args[-1]
                    folder.mkdir(parents=True, exist_ok=True)
                    target = folder / "paid.mp4"
                    target.write_bytes(MP4_BYTES)
                    if lane == "zexi":
                        return target
                    return JimengCliResult(str(target), [str(target)], order)

                def fail_terminal(payload, **kwargs):
                    if payload["status"] == "completed":
                        raise sqlite3.OperationalError("interrupted terminal write")
                    return upsert(payload, **kwargs)

                with (
                    patch.object(self.scheduler, "submit_many", enqueue),
                    patch.object(ark_provider, "effective_ark_api_key", lambda: (key, "admin")),
                    patch.object(minimax_provider, "effective_minimax_api_key", lambda: (key, "admin")),
                    patch.object(zexi_provider.zexi_settings, "_read", lambda _: (key, "admin", None, None)),
                    patch.object(httpx, "AsyncClient", offline_client),
                    patch.object(module, "_download" if lane == "zexi" else "_collect_success", receive),
                ):
                    response = await client.post(
                        "/agent/runs", headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
                        json={"taskType": "text2video", "idea": "浮标灯", "duration": 5, "ratio": "16:9",
                              "jimengModel": model, "resolution": resolution},
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    rid = response.json()["id"]
                    with patch.object(self.store, "upsert_agent_run", fail_terminal):
                        await agent_service.execute_generation_task(queued.pop(), account)
                    self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
                    shot, = self.store.list_shots(run_id=rid)
                    clip = agent_service.output_url_to_local_path(shot["videoUrl"])
                    for damage in (b"x", b"<!DOCTYPE html><title>Service unavailable</title>", None):
                        if damage is None:
                            clip.rename(clip.with_suffix(".offline"))
                        else:
                            clip.write_bytes(damage)
                        agent_service.restore_persistent_state()
                        await agent_service.resume_persistent_tasks()
                        self.assertEqual(self.store.get_agent_run(rid)["status"], "generating")
                        self.assertEqual(calls, ["POST", "GET"])
                    key = "simulated-owner-B"
                    with patch.object(agent_service, "generation_run_remaining_seconds", return_value=0):
                        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                    self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
                    self.assertEqual(self.store.get_shot(shot["id"])["status"], "completed")
                    self.assertEqual(calls, ["POST", "GET"])
                    key = original
                    self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
                    self.assertEqual(calls, ["POST", "GET", "GET"])
                    self.assertFalse(queued)
                    self.assertEqual(clip.read_bytes(), MP4_BYTES)
                    self.assertEqual(self.store.get_agent_run(rid)["status"], "completed")
                    self.assertEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=rid)], ["debit"])

    async def test_binding_survives_progress_late_recovery_and_eviction(self):
        _, shot, run = await self.vip_task()
        run.jimengModel = "ark_seedance2.0"
        original = "fake-account-A-0123456789"
        submission_headers(shot, "ark", {"Authorization": f"Bearer {original}"})
        marker = shot.providerCredentialId
        self.mark_submitted(shot, run, account_id="ark", submit_id="paid")
        agent_service.persist_shot(shot, run.id)
        shot.progress = 45
        await agent_service.sync_run_from_shots_async(run)
        self.assertEqual(self.store.get_shot(shot.id)["providerCredentialId"], marker)
        agent_service.expire_generation_run(run)
        self.assertEqual(self.store.get_shot(shot.id)["providerCredentialId"], marker)
        agent_service.restore_persistent_state()
        delivery = JimengCliResult(video_url="https://media.example.test/ok.mp4", files=[], submit_id="paid")
        calls = []

        def gateway(request):
            calls.append((request.method, request.headers["Authorization"] == f"Bearer {original}"))
            return httpx.Response(200, json={"id": "paid", "status": "succeeded"})

        with (
            patch.object(app_config, "ARK_API_KEY", "fake-account-B-0123456789"),
            patch.object(ark_provider, "_client", lambda: fake_client(gateway)),
            patch.object(ark_provider, "_collect_success", AsyncMock(return_value=delivery)),
        ):
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.assertEqual(calls, [])
            self.assertEqual(self.store.get_shot(shot.id)["providerCredentialId"], marker)
            app_config.ARK_API_KEY = original
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(calls, [("GET", True)])
        self.assertEqual(runtime_state.evict_terminal_run_cache(max_terminal_runs=0), 1)
        self.assertNotIn(shot.id, main.shots_db)
        self.assertEqual(agent_service.load_agent_run_from_store(run.id).status, "completed")
        self.assertEqual(main.shots_db[shot.id].providerCredentialId, marker)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 2)

    async def test_scheduler_waits_for_original_credential_without_consuming_delivery_budget(self):
        set_model_availability("minimax_h3", True)
        self.scheduler.register_account(GenerationAccount(id="minimax", backend="minimax"))
        held, restored = asyncio.Event(), asyncio.Event()
        calls, delays = [], []
        retry = self.scheduler._retry_later
        original = "fake-account-A-0123456789"

        async def controlled_wait(item, *, delay=None, keep_order=False):
            delays.append(delay)
            held.set()
            await restored.wait()
            await retry(item, delay=0.01, keep_order=keep_order)

        def gateway(request):
            calls.append(request.method)
            if request.method == "POST":
                app_config.MINIMAX_API_KEY = "fake-account-B-0123456789"
                return httpx.Response(200, json={"task_id": "accepted"})
            self.assertEqual(request.headers["Authorization"], f"Bearer {original}")
            return httpx.Response(200, json={"task": {"id": "accepted", "status": "succeeded"}})

        delivery = JimengCliResult(video_url="https://media.example.test/ok.mp4", files=[], submit_id="accepted")
        with (
            patch.object(self.scheduler, "_retry_later", controlled_wait),
            patch.object(app_config, "MINIMAX_API_KEY", original),
            patch.object(minimax_provider, "_client", lambda: fake_client(gateway)),
            patch.object(minimax_provider, "_collect_success", AsyncMock(return_value=delivery)),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as client:
                response = await client.post(
                    "/agent/runs", headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
                    json={"taskType": "text2video", "idea": "山峦", "duration": 5, "ratio": "16:9",
                          "jimengModel": "minimax_h3", "resolution": "768p"},
                )
                self.assertEqual(response.status_code, 200, response.text)
            await asyncio.wait_for(held.wait(), 3)
            run = main.agent_runs[response.json()["id"]]
            shot = main.shots_db[run.scenes[0].id]
            self.assertEqual(delays, [60.0])
            elapsed = 2 * agent_service.GENERATION_RUN_TIMEOUT_SECONDS
            run.generationStartedAt -= elapsed
            shot.providerPausedAt -= elapsed
            await agent_service.reconcile_late_official_results()
            self.assertEqual((calls, run.stage, run.creditRefundedAt), (["POST"], "provider_credentials_changed", None))
            app_config.MINIMAX_API_KEY = original
            restored.set()
            await self.scheduler.wait_idle(timeout=3)
            self.assertEqual(self.store.get_agent_run(run.id)["status"], "completed")
            self.assertEqual(calls, ["POST", "GET"])
            self.assertEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=run.id)], ["debit"])

    async def test_legacy_receipt_warns_about_missing_binding_and_only_queries(self):
        _, shot, run = await self.vip_task()
        run.jimengModel = "ark_seedance2.0"
        self.mark_submitted(shot, run, account_id="ark", submit_id="legacy")
        self.scheduler.register_account(GenerationAccount(id="ark", backend="ark"))
        calls = []

        def gateway(request):
            calls.append((request.method, request.url.path.split("/")[-1]))
            return httpx.Response(200, json={"id": "legacy", "status": "succeeded"})

        delivery = JimengCliResult(video_url="https://media.example.test/ok.mp4", files=[], submit_id="legacy")
        with (
            patch.object(app_config, "ARK_API_KEY", "fake-legacy-account-key"),
            patch.object(ark_provider, "_client", lambda: fake_client(gateway)),
            patch.object(ark_provider, "_collect_success", AsyncMock(return_value=delivery)),
            self.assertLogs("dreamina_backend", level="WARNING") as logs,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            await self.scheduler.wait_idle(timeout=3)
        self.assertIn("predates provider credential binding", str(logs.output))
        self.assertEqual(calls, [("GET", "legacy")])
        self.assertFalse(self.store.list_shots(run_id=run.id)[0].get("providerCredentialId"))

    async def test_rotating_credentials_pauses_accepted_orders_across_restart(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver")
        self.addAsyncCleanup(client.aclose)
        original, other = "fake-account-A-0123456789", "fake-account-B-0123456789"
        headers = {"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"}
        for module, lane, model, resolution in LANES:
            with self.subTest(lane=lane):
                set_model_availability(model, True)
                account = GenerationAccount(id=lane, backend=lane)
                key_field = lane.upper() + "_API_KEY"
                queued, calls = [], []

                async def enqueue(tasks, before_enqueue=None, *, restoring=False):
                    if before_enqueue:
                        pending = before_enqueue()
                        if inspect.isawaitable(pending):
                            await pending
                    queued.extend(tasks)

                def gateway(request):
                    calls.append((request.method, request.headers["Authorization"] == f"Bearer {original}"))
                    if request.method == "POST":
                        setattr(app_config, key_field, other)
                        return httpx.Response(200, json={"task_id" if lane == "minimax" else "id": "receipt"})
                    task = {"id": "receipt", "status": "succeeded"}
                    return httpx.Response(200, json={"task": task} if lane == "minimax" else task)

                delivery = JimengCliResult(video_url="https://media.example.test/ok.mp4", files=[], submit_id="receipt")
                with (
                    patch.object(self.scheduler, "submit_many", enqueue),
                    patch.object(app_config, key_field, original),
                    patch.object(module, "_client", lambda: fake_client(gateway)),
                    patch.object(module, "_collect_success", AsyncMock(return_value=delivery)),
                    self.assertLogs("dreamina_backend", level="INFO") as logs,
                ):
                    response = await client.post(
                        "/agent/runs", headers=headers,
                        json={"taskType": "text2video", "idea": "湖面", "duration": 5, "ratio": "16:9",
                              "jimengModel": model, "resolution": resolution},
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    run_id = response.json()["id"]
                    task = queued.pop()
                    for key in (other, ""):
                        if not key:
                            setattr(app_config, key_field, key)
                        with self.assertRaises(ExternalTaskPending) as held:
                            await agent_service.execute_generation_task(task, account)
                        self.assertGreaterEqual(held.exception.retry_delay_seconds, 30)
                        await agent_service.handle_generation_failure(task, account, held.exception, True)
                        self.assertEqual(calls, [("POST", True)])
                        run = self.store.get_agent_run(run_id)
                        self.assertEqual(run["stage"], "provider_credentials_changed")
                        self.assertIn("恢复", run["error"])
                        self.assertFalse(run.get("creditRefundedAt"))
                        shot = self.store.list_shots(run_id=run_id)[0]
                        marker = shot["providerCredentialId"]
                        self.assertTrue(marker)
                        self.assertNotIn(original, str(shot))
                        self.assertNotIn(marker, main.shots_db[task.scene_id].model_dump_json())
                        self.assertNotIn(marker, (await client.get(f"/agent/runs/{run_id}", headers=headers)).text)
                        later = time.time() + agent_service.GENERATION_RUN_TIMEOUT_SECONDS * 2
                        self.assertGreater(agent_service.generation_run_remaining_seconds(main.agent_runs[run_id], now=later), 0)
                        agent_service.restore_persistent_state()
                        await agent_service.resume_persistent_tasks()
                        task = queued.pop()
                    setattr(app_config, key_field, original)
                    await agent_service.execute_generation_task(task, account)
                    self.assertEqual(calls, [("POST", True), ("GET", True)])
                    self.assertEqual(self.store.get_agent_run(run_id)["status"], "completed")
                    self.assertEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=run_id)], ["debit"])
                for private in (original, other, marker):
                    self.assertNotIn(private, str(logs.output))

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

    async def test_conflicting_submit_receipts_require_review(self):
        for module, lane, _, _ in LANES:
            with (
                self.subTest(lane=lane),
                patch.object(module, "_auth_headers", return_value={}),
                patch.object(module, "_client", lambda: fake_client(
                    lambda request: httpx.Response(200, json={"id": "A", "task_id": "B"}),
                )),
                self.assertRaises(JimengCliSubmissionUncertain),
            ):
                await module._create_task({})

    async def test_gateway_poll_errors_do_not_refund_or_trigger_a_new_paid_attempt(self):
        for module, lane, model, resolution in LANES:
            for code, reply in ((403, {"error": {"code": "AccessDenied"}}), (404, {}), (401, {"id": "paid"})):
                with (
                    self.subTest(lane=lane, code=code),
                    patch.object(module, f"get_{lane}_task", AsyncMock(return_value=(code, reply))),
                ):
                    with self.assertRaises(ExternalTaskPending) as held:
                        await getattr(module, f"wait_for_{lane}_task")(
                            "paid", model=model, resolution=resolution, output_dir=self.data_dir, shot=None,
                            **({"has_input_video": False} if lane == "ark" else {}),
                        )
                    self.assertEqual(held.exception.submit_id, "paid")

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

    async def rejected_shot(self, lane, *, director=True, code=None, correct=False):
        if lane == "zexi":
            module, model, resolution = zexi_provider, "zexi_seedance-select-mini", "720p"
        else:
            module, _, model, resolution = next(item for item in LANES if item[1] == lane)
        set_model_availability(model, True)
        self.scheduler.register_account(GenerationAccount(id=lane, backend=lane))
        calls = []
        error = code or ("2013" if lane == "minimax" else "InvalidParameter")

        def gateway(request):
            calls.append(request.method)
            if correct and request.method == "GET":
                self.assertTrue(request.url.path.endswith("/edited"))
                return httpx.Response(200, json={"id": "edited", "status": "succeeded"})
            if correct and json.loads(request.content)["duration"] == 6:
                return httpx.Response(200, json={"id": "edited"})
            return httpx.Response(400, json={"error": {"code": error, "message": "unsupported duration"}})

        model_stub = ScriptedModel([plan(model=model, resolution=resolution), "开始生成。"])
        auth = {"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"}
        if lane == "zexi":
            from backend.test_zexi_integration import transport
            credential = patch.dict("os.environ", ZEXI_SELECT_API_KEY="fake-provider-key-0123456789")
            network = transport(gateway)
        else:
            credential = patch.object(app_config, f"{lane.upper()}_API_KEY", "fake-provider-key-0123456789")
            network = patch.object(module, "_client", lambda: fake_client(gateway))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
                                     headers=auth) as client:
            with (
                patch.object(app_config, "STUDIO_AGENT_ENABLED", True),
                patch.object(app_config, "DEEPSEEK_API_KEY", "offline"),
                credential,
                patch.object(studio_agent, "build_model", model_stub.model),
                network,
            ):
                if director:
                    body = {**chat_body("conv-invalid-media", [user_message("请拍一段咖啡广告")]), "executionMode": "auto"}
                    response = await client.post("/studio-agent/chat", json=body)
                    self.assertEqual(response.status_code, 200, response.text)
                    events = stream_events(response.text)
                    output, = [e["output"] for e in events if e["type"] == "tool-output-available"]
                    self.assertTrue(output.get("autoExecuted"), output)
                    path = f"/studio-agent/actions/{output['actionId']}"
                    await self.scheduler.wait_idle(timeout=4)
                    await studio_actions.dispatch_running_plans()
                    await self.scheduler.wait_idle(timeout=4)
                    agent_service.restore_persistent_state()
                    await agent_service.resume_persistent_tasks()
                    await studio_actions.dispatch_running_plans()
                    await self.scheduler.wait_idle(timeout=4)
                    view = (await client.get(path)).json()
                    self.assertEqual(calls, ["POST"], view.get("pauseReason"))
                    self.assertEqual(view["status"], "partial")
                    self.assertIn("修改", view["pauseReason"])
                    self.assertFalse(view.get("awaitingRetryFollowup"))
                else:
                    response = await client.post("/agent/runs", json={
                        "taskType": "text2video", "idea": "清晨湖面", "duration": 5,
                        "jimengModel": model, "ratio": "16:9", "resolution": resolution,
                    })
                    self.assertEqual(response.status_code, 200, response.text)
                    await self.scheduler.wait_idle(timeout=4)
                    path = "/agent/runs/" + response.json()["id"]
                    view = (await client.get(path + "?follow_retry=true")).json()
                    denied = await client.patch(path + "/auto-retry", json={"enabled": True})
                    self.assertFalse((view.get("autoRetry") or {}).get("canStart"))
                    self.assertEqual(denied.status_code, 409)
                    self.assertIn("修改", denied.json()["detail"])
                    self.assertNotIn("受理", denied.json()["detail"])
                    await run_retries.dispatch_ready_retries()
                    self.assertEqual(calls, ["POST"])
                entries = self.store.list_credit_transactions(user_id=self.user.id)
                self.assertCountEqual([entry["type"] for entry in entries], ["debit", "refund"])
                self.assertEqual(sum(entry["amount"] for entry in entries), 0)
                if correct:
                    edited = await client.post(path + "/shots/0/edit", json={
                        "expectedUpdatedAt": view["updatedAt"], "duration": 6,
                    })
                    self.assertEqual(edited.status_code, 200, edited.text)
                    revised = edited.json()
                    self.assertEqual(revised["status"], "pending")
                    self.assertFalse(revised.get("pauseReason"))
                    stale = await client.post(path + "/approve", json={
                        "expectedUpdatedAt": view["updatedAt"], "expectedCredits": view["remainingCredits"],
                    })
                    self.assertEqual(stale.status_code, 409)
                    self.assertEqual(calls, ["POST"])
                    delivery = JimengCliResult("https://media.example.test/edited.mp4", [], "edited")
                    with patch.object(ark_provider, "_collect_success", AsyncMock(return_value=delivery)):
                        approved = await client.post(path + "/approve", json={
                            "expectedUpdatedAt": revised["updatedAt"], "expectedCredits": revised["remainingCredits"],
                        })
                        self.assertEqual(approved.status_code, 200, approved.text)
                        await self.scheduler.wait_idle(timeout=4)
                    self.assertEqual(calls, ["POST", "POST", "GET"])
                    run = (await client.get(path)).json()["shots"][0]["run"]
                    saved = self.store.get_agent_run(run["id"])
                    self.assertEqual((saved["duration"], saved["status"]), (6, "completed"))
                    txs = self.store.list_credit_transactions(user_id=self.user.id)
                    self.assertEqual(len(txs), 3)
                    self.assertEqual(sum(entry["amount"] for entry in txs), -revised["remainingCredits"])

    async def test_user_edit_reopens_a_rejected_plan_at_the_new_price_only_after_confirmation(self):
        await self.rejected_shot("ark", correct=True)

    async def test_director_cannot_repeat_ark_parameter_errors_after_restart(self):
        await self.rejected_shot("ark")

    async def test_director_cannot_repeat_minimax_parameter_errors_after_restart(self):
        await self.rejected_shot("minimax")

    async def test_director_cannot_repeat_zexi_parameter_errors_after_restart(self):
        await self.rejected_shot("zexi")

    async def test_director_cannot_repeat_zexi_input_moderation_after_restart(self):
        await self.rejected_shot("zexi", code="content_policy_violation")

    async def test_director_cannot_resend_the_same_rejected_text_after_restart(self):
        await self.rejected_shot("ark", code="InputTextSensitiveContentDetected.PolicyViolation")

    async def test_workspace_cannot_auto_retry_a_parameter_error(self):
        await self.rejected_shot("ark", director=False)

    async def test_director_cannot_repeat_a_provider_restriction_on_reference_photos(self):
        await self.rejected_shot("ark", code="InputImageSensitiveContentDetected.PrivacyInformation")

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
                return httpx.Response(403, json={"error": {"code": "AccessDenied"}})
            if len(receipts) == 2:
                return httpx.Response(404, text="<html>Gateway route not found</html>")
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
        self.assertEqual(calls, ["POST", "GET", "GET", "GET"])
        self.assertEqual(receipts, [("12345", "12345")] * 3)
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

"""jimeng-novel (即梦短剧 CLI) lane: login, node generation, follow-ups, billing.

The CLI is replaced by a small script that reproduces the JSON envelopes
captured from jimeng-novel 1.0.6 (2026-11-14), so the tests exercise the real
subprocess path, the per-account HOME isolation and the error mapping.
"""
import asyncio
import copy
import json
import os
import sqlite3
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from backend import (
    agent_service,
    app_config,
    billing,
    billing_service,
    follow_up_service,
    main,
    model_availability,
    novel_catalog_check,
    novel_provider,
    video_service,
)
from backend import dreamina_capabilities as capabilities
from backend.dreamina_capabilities import (
    NOVEL_DRAFT_MODEL,
    NOVEL_FINALIZE_MODEL,
    NOVEL_UPSCALE_MODEL,
    CapabilityError,
    GenerationRequest,
    task_models,
    validate_generation_request_params,
)
from backend.generation_providers import MODEL_NOTES
from backend.generation_scheduler import GenerationTask
from backend.jimeng_account_pool import JimengAccountPoolError, JimengAccountPoolService
from backend.jimeng_cli import JimengAccountUnavailable, JimengCliSubmissionUncertain, JimengCliTaskPending
from backend.model_availability import set_model_availability
from backend.provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
from backend.test_studio_actions import AcceptingScheduler
from backend.test_studio_agent import IsolatedDataMixin
from backend.test_video_container import MP4_BYTES

MOCK_NOVEL_SCRIPT = f"MP4_BYTES = {MP4_BYTES!r}\n" + r'''
import json
import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
home = Path(os.environ["HOME"])
token = Path(os.environ["XDG_DATA_HOME"]) / "dreamina_novel_cli" / "byted_cli_user_token.json"
if Path(__file__).with_name("shared-login").exists():
    # Emulate a native credential store scoped to the service user, not HOME.
    token = Path(__file__).with_name("shared-login")
state_file = home / "mock-novel-state.json"
args = sys.argv[1:]
with (home / "mock-novel-calls.jsonl").open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(args, ensure_ascii=False) + "\n")


def load():
    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return {"nodes": {}, "upscales": {}}


def save(state):
    state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def out(status, data=None, error=None, code=0):
    print(json.dumps({"status": status, "data": data, "error": error, "context": {}}, ensure_ascii=False))
    if args[:2] == ["node", "run"] and Path(__file__).with_name("interrupt").is_file():
        sys.stdout.flush()
        print('{"debug":"private-cli-diagnostic"}', file=sys.stderr, flush=True)
        Path(__file__).with_name("acknowledged").touch()
        time.sleep(10)
    sys.exit(code)


def fail(code, message, submitted=None, data=None):
    out("error", data, {"code": code, "message": message, "hint": "", "retryable": False, "submitted": submitted}, 1)


def opt(name):
    return args[args.index(name) + 1] if name in args else ""


if args[:1] == ["status"]:
    print(json.dumps({"logged_in": token.exists(), "expires_at": "2999-01-01T00:00:00+08:00"}))
    sys.exit(0)
if args[:1] == ["logout"]:
    token.unlink(missing_ok=True)
    sys.exit(0)
if args[:1] == ["login"]:
    if token.exists():
        print("即梦登录成功。")
        sys.exit(0)
    print("请在即梦网页确认授权（如未自动打开，请手动访问）：")
    print("https://jimeng.jianying.com/ai-tool/cli-auth?cli_name=novel_cli&verification_uri=x%3Fuser_code%3Dc0ffee42")
    print("用户验证码：c0ffee42", flush=True)
    deadline = time.time() + float(opt("--timeout").rstrip("s") or 5)
    while time.time() < deadline:
        if (home / "approve.flag").exists():
            token.parent.mkdir(parents=True, exist_ok=True)
            token.write_text("{}", encoding="utf-8")
            print("即梦登录成功。")
            sys.exit(0)
        if (home / "deny.flag").exists():
            break
        time.sleep(0.05)
    sys.stderr.write("AUTH_FAILED: 等待网页授权：操作超时 c0ffee42\n")
    sys.exit(1)

if not token.exists():
    fail("COMMAND_FAILED", "刷新授权：登录态已失效，请执行 login")

state = load()
key = opt("--key")
if args[:2] == ["credit", "get"]:
    out("success", {"balance": 6917, "team_id": "0", "unit": "credit"})
if args[:2] == ["canvas", "create"]:
    out("success", {"projectId": "900001", "name": opt("--name"), "team_id": "0"})
if args[:2] == ["node", "create"]:
    create_fault = home / "mock-node-create-failed"
    if "[create-pipe-closed]" in opt("--prompt") and not create_fault.exists():
        create_fault.touch()
        fail("COMMAND_FAILED", "canvas runtime pipe closed; inspect canvas before retrying")
    state["nodes"][key] = {"status": "idle", "polls": 0, "prompt": opt("--prompt"), "type": opt("--type")}
    params = dict(args[index + 1].split("=", 1) for index, arg in enumerate(args) if arg == "--param")
    if "duration" in params:
        params["duration"] = int(params["duration"])
    state["nodes"][key]["params"] = params
    if any(marker in opt("--prompt") for marker in ("[video-edit]", "[unsettled-video-edit]", "[duration-only-edit]")):
        state["nodes"][key]["fixed_edit_parameters"] = (
            params.get("taskType") != "edit" or params.get("duration") not in (None, -1)
            or params.get("ratio") not in (None, "adaptive")
        )
    save(state)
    if "[missing-reference]" in opt("--prompt"):
        out("success", {"key": key, "config": {"generation": {"references": [{"name": "图片2", "ref": "saved"}]}}})
    out("success", {"key": key, "nodeId": "n1", "created": True, "saved": True, "state": {"status": "ready"}})
if args[:2] == ["node", "get"]:
    node = state["nodes"].get(key)
    if not node:
        fail("TARGET_NOT_FOUND", "节点不存在")
    out("success", {"key": key, "config": {"generation": node.get("params", {})}})
if args[:2] == ["credit", "estimate"]:
    out("success", {"items": [{"key": key, "estimatedCredits": 15, "priceStatus": "available"}], "total": 15})
if args[:2] == ["node", "finalize"]:
    node = state["nodes"].get(key)
    if not node or node["status"] != "succeeded":
        fail("PRECONDITION_FAILED", "样片未完成或已过期", False)
    final_key = key + ".final"
    if final_key in state["nodes"]:
        fail("PRECONDITION_FAILED", "正片节点已存在", False)
    state["nodes"][final_key] = {"status": "idle", "polls": 0, "prompt": node["prompt"], "type": "video"}
    save(state)
    out("success", {"items": [{"key": final_key, "nodeId": "n2", "created": True}]})
if args[:2] == ["node", "run"]:
    node = state["nodes"].get(key)
    if not node:
        fail("TARGET_NOT_FOUND", "节点不存在")
    if node["status"] != "idle":
        fail("PRECONDITION_FAILED", "节点已有进行中的生成", False,
             {"items": [{"key": key, "status": "not_submitted"}]})
    if "[edit-rejected-before-submit]" in node["prompt"] and node.get("params", {}).get("taskType") != "edit":
        fail("SUBMIT_REJECTED", "模型识别到是视频编辑任务，时长（duration）必须传 -1 或不传。", False)
    if "[reject-credit]" in node["prompt"]:
        fail("SUBMIT_REJECTED", "积分不足，请充值后重试", False)
    if "[refused-once]" in node["prompt"] and not state.get("refused"):
        state["refused"] = True
        save(state)
        fail("SUBMIT_REJECTED", "服务器繁忙，请稍后重试", False)
    node["status"] = "running"
    save(state)
    if "[submit-response-timeout]" in node["prompt"]:
        fail("COMMAND_FAILED", "request failed or timed out; outcome may be unknown; do not resubmit generation")
    out("success", {"items": [{"key": key, "nodeId": "n1", "runId": "r1", "threadId": "t1", "status": "submitted"}]})
if args[:2] == ["node", "result"]:
    node = state["nodes"].get(key)
    if not node:
        fail("TARGET_NOT_FOUND", "节点不存在")
    if node["status"] == "idle":
        out("success", {"items": [{"key": key, "status": "idle"}]})
    busy = "[fail-busy-second-image]" in node["prompt"] and key.endswith("-image-2-a1")
    if node["status"] == "running":
        node["polls"] += 1
        if node["polls"] < 2:
            save(state)
            out("running", {"items": [{"key": key, "status": "running", "canvas": "running",
                                       "credits": {"deducted": 0, "preDeducted": 15}}]})
        node["status"] = "failed" if busy or node.get("fixed_edit_parameters") or "[fail-content]" in node["prompt"] else "succeeded"
        save(state)
    if node["status"] == "failed":
        if node.get("fixed_edit_parameters"):
            message = "模型根据提示词识别到这是视频编辑任务。比例（ratio）必须传 adaptive 或不传，时长（duration）必须传 -1 或不传。"
            if "[duration-only-edit]" in node["prompt"]:
                message = "模型根据提示词识别到这是视频编辑任务。该任务下输出时长必须跟随待编辑视频，因此时长（duration）必须传 -1 或不传。"
            out("success", {"items": [{
                "key": key, "status": "failed", "canvas": "failed", "completed": True,
                "error_message": message,
                "credits": {"deducted": 0, "preDeducted": 15 if "[unsettled-video-edit]" in node["prompt"] else 0},
            }]})
        if busy:
            out("success", {"items": [{"key": key, "status": "failed", "canvas": "failed", "type": "image",
                                       "error_message": "服务器繁忙，请稍后重试",
                                       "credits": {"deducted": 0, "preDeducted": 0, "returned": 1, "settlementStatus": 6}}]})
        out("success", {"items": [{"key": key, "status": "failed",
                                   "error": {"code": "GENERATION_TOOL_FAILED", "message": "生成内容未通过审核"}}]})
    item = {"key": key, "status": "succeeded", "canvas": "applied", "credits": {"deducted": 15}}
    directory = opt("--out")
    if directory:
        target = Path(directory) / ("result.png" if node["type"] == "image" else "result.mp4")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"mock-media" if node["type"] == "image" else MP4_BYTES)
        item["localPath"] = str(target)
    out("success", {"items": [item], "deductedTotal": 15})
if args[:1] == ["upscale"]:
    source, destination = args[1], opt("--out")
    record_key = "|".join((source, opt("--to"), opt("--mode")))
    record = state["upscales"].setdefault(record_key, {"calls": 0})
    record["calls"] += 1
    save(state)
    base = {"file": source, "to": opt("--to"), "mode": opt("--mode"), "runId": "ur1", "threadId": "ut1", "cached": False}
    if record["calls"] < 2:
        out("running", {**base, "credits": {"deducted": 0, "preDeducted": 5}})
    Path(destination).write_bytes(MP4_BYTES)
    out("success", {**base, "credits": {"deducted": 5}, "outputAssetId": "a1", "path": destination})
sys.exit(2)
'''


def fail_final_commit(upsert):
    def interrupted(record, **kwargs):
        if record["status"] == "completed":
            raise sqlite3.OperationalError("terminal write interrupted")
        return upsert(record, **kwargs)
    return interrupted


class NovelLaneTestBase(IsolatedDataMixin):
    def start_lane(self):
        self.start_isolated_data()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        script = self.data_dir / "mock_jimeng_novel.py"
        script.write_text(MOCK_NOVEL_SCRIPT, encoding="utf-8")
        self.lane_patches = [
            # refresh_account checks all lanes. Never discover or run the
            # developer's installed npm or official CLI in this fixture.
            patch("backend.jimeng_account_pool.resolve_legacy_cli_command", return_value=None),
            patch("backend.jimeng_account_pool.resolve_dreamina_command", return_value=None),
            patch.object(novel_provider, "resolve_novel_command", return_value=[sys.executable, str(script)]),
            patch.object(novel_provider, "_notify_admins", lambda *args, **kwargs: None),
            patch.object(novel_provider, "POLL_WAIT_SECONDS", 0),
        ]
        for active in self.lane_patches:
            active.start()
        novel_provider._account_pauses.clear()
        novel_provider.reset_ready_cache()
        self.pool = JimengAccountPoolService(
            store_factory=app_config.get_state_store,
            accounts_dir=self.data_dir / "accounts",
            configured_accounts=[],
            novel_login_timeout_seconds=120,
        )
        self.record = self.pool.create_account(display_name="短剧账号", region="cn", actor="admin@example.com")
        self.account_id = self.record["id"]
        self.home_dir = Path(self.record["homeDir"])
        self.lane_account = agent_service.novel_lane_account(self.account_id)

    def stop_lane(self):
        for active in reversed(self.lane_patches):
            active.stop()
        novel_provider._account_pauses.clear()
        novel_provider.reset_ready_cache()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.stop_isolated_data()

    def sign_in(self):
        token = self.home_dir / ".local" / "share" / "dreamina_novel_cli" / "byted_cli_user_token.json"
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text("{}", encoding="utf-8")
        app_config.get_state_store().update_jimeng_account(self.account_id, {"novelLoginState": "logged_in"})
        novel_provider.reset_ready_cache()
        return token

    def calls(self):
        log = self.home_dir / "mock-novel-calls.jsonl"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def commands(self):
        return [" ".join(call[:2]) for call in self.calls()]

    def set_node(self, key, **values):
        state_file = self.home_dir / "mock-novel-state.json"
        state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {"nodes": {}, "upscales": {}}
        state["nodes"][key] = {"status": "idle", "polls": 0, "prompt": "", "type": "video", **values}
        state_file.write_text(json.dumps(state), encoding="utf-8")

    def record_now(self):
        return app_config.get_state_store().get_jimeng_account(self.account_id)

    @staticmethod
    def job(prompt="海边的日落", model="novel_seedance2.5", resolution="720p", task_ref=None):
        run = SimpleNamespace(
            id="agent-1", jimengModel=model, ratio="16:9", resolution=resolution, duration=5, generateNum=1,
        )
        scene = SimpleNamespace(id="agent-1-scene-1", prompt=prompt, duration=5)
        shot = SimpleNamespace(externalTaskId=task_ref, providerCredits=None, providerEstimatedCredits=None,
                               novelImageParts=[])
        return run, scene, shot


class NovelLoginTest(NovelLaneTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_lane()

    async def asyncTearDown(self):
        await self.pool.stop()
        self.stop_lane()

    def snapshot_account(self):
        snapshot = self.pool.snapshot({"accounts": [], "availableConcurrency": 0, "active": 0, "queued": 0})
        return snapshot, snapshot["accounts"][0]

    @patch.object(app_config, "NOVEL_NATIVE_WINDOWS", False)
    async def test_independent_homes_can_still_run_two_novel_accounts(self):
        self.sign_in()
        other = self.pool.create_account(display_name="second", region="cn", actor="test@example.test")
        token = Path(other["homeDir"]) / ".local" / "share" / "dreamina_novel_cli" / "byted_cli_user_token.json"
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text("{}", encoding="utf-8")
        with patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": "irrelevant"}):
            await self.pool.initialize()
            self.assertEqual(novel_provider.novel_lane_status()["readyAccounts"], 2)
            self.assertTrue(novel_provider.is_lane_account_available(self.account_id))
            self.assertTrue(novel_provider.is_lane_account_available(other["id"]))
            self.assertEqual(self.commands(), ["status"])
            self.assertTrue((Path(other["homeDir"]) / "mock-novel-calls.jsonl").exists())

    @patch.object(app_config, "NOVEL_NATIVE_WINDOWS", True)
    async def test_invalid_windows_binding_even_after_failed_refresh_hides_old_balance(self):
        self.sign_in()
        store = app_config.get_state_store()
        store.update_jimeng_account(self.account_id, {"novelCredit": 420})
        with (
            patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": "missing"}),
            patch.object(self.pool, "refresh_account", side_effect=OSError("probe interrupted")),
        ):
            await self.pool.initialize()
            self.assertFalse(novel_provider.is_lane_account_available(self.account_id))
            snapshot, record = self.snapshot_account()
            self.assertEqual(snapshot["summary"]["novelReady"], 0)
            self.assertIsNone(record.get("novelCredit"))
            self.assertEqual(record.get("novelLoginState"), "not_logged_in")
            self.assertIn("Windows", record.get("novelLastError"))
            self.assertEqual(self.calls(), [])

    @patch.object(app_config, "NOVEL_NATIVE_WINDOWS", True)
    async def test_disabling_the_only_windows_owner_immediately_hides_models(self):
        self.sign_in()
        with patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": ""}):
            await self.pool.initialize()
            self.assertTrue(novel_provider.has_ready_account())
            self.pool.set_enabled(self.account_id, enabled=False, actor="test@example.test")
            self.assertFalse(novel_provider.has_ready_account())
            self.pool.set_enabled(self.account_id, enabled=True, actor="test@example.test")
            self.assertTrue(novel_provider.has_ready_account())

    async def test_one_shared_windows_login_cannot_be_claimed_by_two_slots(self):
        (self.data_dir / "shared-login").touch()
        other = self.pool.create_account(display_name="second", region="cn", actor="test@example.test")
        with (
            patch.object(app_config, "NOVEL_NATIVE_WINDOWS", True),
            patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": ""}),
        ):
            await self.pool.initialize()
            self.assertEqual(self.snapshot_account()[0]["summary"]["novelReady"], 0)
            self.assertEqual(novel_provider.novel_lane_status()["readyAccounts"], 0)
            self.assertFalse(novel_provider.has_ready_account())
            self.assertFalse(novel_provider.is_lane_account_available(other["id"]))
            self.assertIn("Windows", self.record_now()["novelLastError"])
            self.assertEqual(self.calls(), [])
            self.assertFalse((Path(other["homeDir"]) / "mock-novel-calls.jsonl").exists())

    async def test_windows_ambiguous_login_rejects_the_real_request_before_debit(self):
        (self.data_dir / "shared-login").touch()
        self.pool.create_account(display_name="second", region="cn", actor="test@example.test")
        user = self.add_user("novel-owner", "owner@example.test", balance=30)
        set_model_availability("5.5", True)
        scheduler = AcceptingScheduler()
        body = dict(taskType="text2image", jimengModel="5.5", resolution="2k", generateNum=1, idea="山谷")
        with (
            patch.object(app_config, "NOVEL_NATIVE_WINDOWS", True),
            patch.object(agent_service, "generation_scheduler", scheduler),
            patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": ""}),
        ):
            client = AsyncClient(transport=ASGITransport(app=main.app), base_url="http://testserver", headers={
                "Authorization": f"Bearer {main.create_auth_token(user.email)}", "Idempotency-Key": "same-key",
            })
            self.addAsyncCleanup(client.aclose)
            await self.pool.initialize()
            blocked = await client.post("/agent/runs", json=body)
            self.assertEqual(blocked.status_code, 503, blocked.text)
            self.assertEqual(app_config.get_state_store().list_credit_transactions(), [])
            self.assertEqual(scheduler.tasks, [])
            with patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": self.account_id}):
                await self.pool.initialize()
                for _ in range(2):
                    created = await client.post("/agent/runs", json=body)
                    self.assertEqual(created.status_code, 200, created.text)
                task, = scheduler.tasks
                await agent_service.execute_generation_task(task, self.lane_account)
                order = app_config.get_state_store().get_agent_run(task.run_id)
                self.assertEqual((order["status"], self.commands().count("node run")), ("completed", 1))
                self.assertEqual(len(app_config.get_state_store().list_credit_transactions()), 1)

    async def test_windows_only_probes_the_named_slot_and_rejects_relogin_on_another(self):
        marker = self.data_dir / "shared-login"
        marker.touch()
        other = self.pool.create_account(display_name="second", region="cn", actor="test@example.test")
        store = app_config.get_state_store()
        store.update_jimeng_account(other["id"], {"novelLoginState": "logged_in", "novelCredit": 123})
        with (
            patch.object(app_config, "NOVEL_NATIVE_WINDOWS", True),
            patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": self.account_id}),
        ):
            await self.pool.initialize()
            self.assertEqual(novel_provider.novel_lane_status()["readyAccounts"], 1)
            self.assertTrue(novel_provider.is_lane_account_available(self.account_id))
            self.assertFalse(novel_provider.is_lane_account_available(other["id"]))
            self.assertIsNone(store.get_jimeng_account(other["id"]).get("novelCredit"))
            with self.assertRaises(JimengAccountPoolError):
                await self.pool.start_novel_login(other["id"], actor="test@example.test", restart=True)
            self.assertTrue(marker.exists())
            self.assertFalse((Path(other["homeDir"]) / "mock-novel-calls.jsonl").exists())
            self.assertEqual(self.commands(), ["status"])
            # A stale positive record is not sufficient to enter another canvas.
            store.update_jimeng_account(other["id"], {"novelLoginState": "logged_in"})
            self.assertFalse(novel_provider.is_lane_account_available(other["id"]))
            with self.assertRaises(ExternalProviderError):
                novel_provider.account_context(agent_service.novel_lane_account(other["id"]))

    async def test_removing_a_windows_slot_never_transfers_its_login_to_a_different_slot(self):
        (self.data_dir / "shared-login").touch()
        with (
            patch.object(app_config, "NOVEL_NATIVE_WINDOWS", True),
            patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": ""}),
        ):
            await self.pool.initialize()
            self.assertTrue(novel_provider.is_lane_account_available(self.account_id))
            other = self.pool.create_account(display_name="second", region="cn", actor="test@example.test")
            self.pool.set_enabled(self.account_id, enabled=False, actor="test@example.test")
            self.pool.delete_account(self.account_id, actor="test@example.test")
            app_config._state_store_cache = None
            await self.pool.initialize()
            self.assertFalse(novel_provider.is_lane_account_available(other["id"]))
            self.assertFalse((Path(other["homeDir"]) / "mock-novel-calls.jsonl").exists())

    async def test_web_authorization_completes_inside_the_account_home(self):
        started = await self.pool.start_novel_login(self.account_id, actor="admin@example.com")
        self.assertEqual(started["novelLoginState"], "authorizing")
        self.assertFalse(novel_provider.is_lane_account_available(self.account_id))
        starting, account = self.snapshot_account()
        self.assertTrue(account["novelLogin"]["running"])
        self.assertEqual(account["dispatchState"], "logging_in")
        self.assertEqual(starting["summary"]["loggingIn"], 1)
        self.assertEqual(starting["summary"]["offline"], 0)
        self.assertIn("cli-auth", account["novelLogin"]["verificationUri"])
        self.assertEqual(account["novelLogin"]["userCode"], "c0ffee42")
        self.assertFalse(account["novelReady"])
        with self.assertRaises(JimengAccountPoolError):
            await self.pool.start_novel_login(self.account_id, actor="admin@example.com")

        (self.home_dir / "approve.flag").write_text("ok", encoding="utf-8")
        await asyncio.wait_for(self.pool._novel_login_tasks[self.account_id], timeout=30)

        record = self.record_now()
        self.assertEqual(record["novelLoginState"], "logged_in")
        self.assertEqual(record["novelCredit"], 6917)
        self.assertIsNone(record["novelLastError"])
        # The login lives in this account's own data directory.
        self.assertTrue(
            (self.home_dir / ".local" / "share" / "dreamina_novel_cli" / "byted_cli_user_token.json").is_file()
        )
        snapshot, account = self.snapshot_account()
        self.assertTrue(account["novelReady"])
        self.assertIsNone(account["novelLogin"]["verificationUri"])
        self.assertEqual(snapshot["summary"]["novelReady"], 1)
        self.assertEqual(snapshot["summary"]["dispatchable"], 1)
        self.assertEqual(snapshot["summary"]["offline"], 0)
        self.assertEqual(account["dispatchState"], "idle")
        active = self.pool.snapshot({
            "accounts": [{"id": novel_provider.lane_account_id(self.account_id), "active": 2}],
            "active": 5, "parallelActive": 3,
        })
        self.assertEqual(active["summary"]["active"], 2)
        self.assertEqual(active["summary"]["busy"], 1)
        self.assertEqual(active["summary"]["parallelActive"], 0)
        self.assertEqual(active["accounts"][0]["dispatchState"], "busy")
        self.assertTrue(novel_provider.is_lane_account_available(self.account_id))
        events = [event["eventType"] for event in app_config.get_state_store().list_jimeng_account_events(limit=10)]
        self.assertIn("novel_login_started", events)
        self.assertIn("novel_login_succeeded", events)

    async def test_refused_authorization_never_stores_the_link_or_code(self):
        await self.pool.start_novel_login(self.account_id, actor="admin@example.com")
        (self.home_dir / "deny.flag").write_text("no", encoding="utf-8")
        await asyncio.wait_for(self.pool._novel_login_tasks[self.account_id], timeout=30)

        record = self.record_now()
        self.assertEqual(record["novelLoginState"], "not_logged_in")
        self.assertIn("超时", record["novelLastError"])
        stored = json.dumps(
            [record, app_config.get_state_store().list_jimeng_account_events(limit=10)], ensure_ascii=False, default=str,
        )
        self.assertNotIn("c0ffee42", stored)
        self.assertNotIn("cli-auth", stored)
        self.assertIsNone(self.pool.novel_login_session(self.account_id))

    async def test_health_check_reads_login_state_and_balance(self):
        with patch("backend.jimeng_account_pool.run_cli_json", return_value={}) as unrelated_cli:
            refreshed = await self.pool.refresh_account(self.account_id, record_event=False)
            self.assertEqual(refreshed["novelLoginState"], "not_logged_in")
            self.sign_in()
            app_config.get_state_store().update_jimeng_account(self.account_id, {"novelLoginState": "not_logged_in"})
            refreshed = await self.pool.refresh_account(self.account_id, record_event=False)
        unrelated_cli.assert_not_awaited()
        self.assertEqual(refreshed["novelLoginState"], "logged_in")
        self.assertEqual(refreshed["novelCredit"], 6917)
        self.assertEqual(refreshed["healthState"], "healthy")
        self.assertIsNone(refreshed["lastError"])

    async def test_restart_signs_out_before_a_new_authorization(self):
        token = self.sign_in()
        await self.pool.start_novel_login(self.account_id, actor="admin@example.com", restart=True)
        self.assertFalse(token.exists())
        self.assertEqual(self.record_now()["novelLoginState"], "authorizing")
        self.assertEqual(self.commands()[:2], ["logout", "login --timeout"])


class NovelGenerationTest(NovelLaneTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_lane()
        self.sign_in()
        self.output_dir = self.data_dir / "outputs" / "agent-1" / "agent-1-scene-1"

    async def asyncTearDown(self):
        await self.pool.stop()
        self.stop_lane()

    async def generate(self, run, scene, shot, task_type="text2video", **extra):
        self.submitted = []
        self.updates = []

        async def on_submit(task_ref):
            # The node reference must be durable before anything is submitted.
            self.submitted.append((task_ref, "node run" in self.commands()))
            shot.externalTaskId = task_ref

        async def on_update(update):
            self.updates.append(update.status)

        return await novel_provider.generate_novel_media(
            run=run, scene=scene, shot=shot, task_type=task_type, account=self.lane_account, attempt=1,
            output_dir=self.output_dir, on_submit=on_submit, on_update=on_update, timeout_seconds=60, **extra,
        )

    async def test_new_shot_creates_quotes_submits_and_downloads(self):
        run, scene, shot = self.job()
        result = await self.generate(run, scene, shot)

        self.assertEqual(
            self.commands(),
            ["canvas create", "node create", "node result", "credit estimate", "node run", "node result", "node result"],
        )
        task_ref = "novel:900001:ds/agent-1/agent-1-scene-1-a1"
        self.assertEqual(self.submitted, [(task_ref, False)])
        self.assertEqual(result.submit_id, task_ref)
        self.assertEqual(result.media_type, "video")
        self.assertEqual(Path(result.files[0]).read_bytes(), MP4_BYTES)
        self.assertEqual(Path(result.files[0]).parent, self.output_dir)
        self.assertEqual((shot.providerEstimatedCredits, shot.providerCredits), (15, 15))
        self.assertIn("running", self.updates)
        self.assertEqual(self.record_now()["novelProjectId"], "900001")
        create = next(call for call in self.calls() if call[:2] == ["node", "create"])
        self.assertEqual(create[create.index("--model") + 1], "Seedance_2.5")
        self.assertIn("resolution=720p", create)
        self.assertIn("duration=5", create)
        self.assertEqual(create[-2:], ["-j", "--full"])

        # The canvas is reused for the next shot of the same account.
        run2, scene2, shot2 = self.job()
        run2.id, scene2.id = "agent-2", "agent-2-scene-1"
        await self.generate(run2, scene2, shot2)
        self.assertEqual(self.commands().count("canvas create"), 1)

    async def test_running_node_is_followed_without_a_second_submission(self):
        key = "ds/agent-1/agent-1-scene-1-a1"
        self.set_node(key, status="running")
        run, scene, shot = self.job(task_ref=novel_provider.encode_task_ref("900001", key))
        result = await self.generate(run, scene, shot)
        self.assertEqual(set(self.commands()), {"node result"})
        self.assertEqual(self.submitted, [])
        self.assertTrue(Path(result.files[0]).is_file())

    async def test_saved_but_unsubmitted_node_is_submitted_once_after_a_crash(self):
        key = "ds/agent-1/agent-1-scene-1-a1"
        self.set_node(key, status="idle")
        run, scene, shot = self.job(task_ref=novel_provider.encode_task_ref("900001", key))
        shot.novelPreparedNode = shot.externalTaskId
        await self.generate(run, scene, shot)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertNotIn("node create", self.commands())

    async def test_canvas_pipe_closure_while_creating_node_retries_before_charging(self):
        run, scene, shot = self.job(prompt="[create-pipe-closed] 海边")
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        self.assertTrue(agent_service.is_retryable_generation_error(raised.exception))
        self.assertEqual(raised.exception.code, "COMMAND_FAILED")
        self.assertGreaterEqual(raised.exception.retry_delay_seconds, 15)
        self.assertIsNone(shot.externalTaskId)
        self.assertNotIn("node run", self.commands())

        await self.generate(run, scene, shot)
        self.assertEqual(self.commands().count("node create"), 2)
        self.assertEqual(self.commands().count("node run"), 1)

    async def test_missing_saved_image_alias_prevents_paid_submission(self):
        run, scene, shot = self.job(prompt="[missing-reference] 茶馆")
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot, task_type="multimodal2video",
                                image_paths=[Path("cup.png"), Path("table.png")], image_labels=["杯子", "桌子"])
        self.assertEqual(raised.exception.code, "ReferenceMismatch")
        self.assertTrue(agent_service.is_retryable_generation_error(raised.exception))
        self.assertIsNone(shot.externalTaskId)
        self.assertEqual(self.commands(), ["canvas create", "node create"])

    async def test_unverified_saved_reference_prevents_paid_submission(self):
        run, scene, shot = self.job()
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot, task_type="multimodal2video",
                                image_paths=[Path("cup.png")], image_labels=["杯子"])
        self.assertEqual(raised.exception.code, "ReferenceMismatch")
        self.assertIsNone(shot.externalTaskId)
        self.assertNotIn("node run", self.commands())

    async def test_unknown_node_run_outcome_queries_the_accepted_node_without_resubmitting(self):
        run, scene, shot = self.job(prompt="[submit-response-timeout] 海边")
        with self.assertRaises(ExternalTaskPending) as raised:
            await self.generate(run, scene, shot)
        self.assertEqual(raised.exception.submit_id, shot.externalTaskId)
        self.assertTrue(agent_service.is_retryable_generation_error(raised.exception))

        result = await self.generate(run, scene, shot)
        self.assertEqual(result.submit_id, raised.exception.submit_id)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(self.commands().count("node create"), 1)

    async def queued_image(self, idea, *, count=1):
        user = self.add_user("novel-owner", "owner@example.test", balance=30)
        set_model_availability("5.5", True)
        scheduler = AcceptingScheduler()
        request = main.AgentCreatePayload(
            taskType="text2image", jimengModel="5.5", resolution="2k", generateNum=count,
            idea=idea,
        )
        with patch.object(agent_service, "generation_scheduler", scheduler):
            order = await video_service.create_run(request, user, "lost-novel-response")
        return order, scheduler.tasks[0]

    async def interrupted_images(self, count):
        order, task = await self.queued_image("海上浮标", count=count)
        store = app_config.get_state_store()
        with patch.object(store, "upsert_agent_run", side_effect=fail_final_commit(store.upsert_agent_run)):
            await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(store.get_agent_run(order.id)["stage"], "result_ready")
        shot = store.get_shot(task.scene_id)
        self.assertEqual(len(shot["mediaUrls"]), count)
        paths = [agent_service.output_url_to_local_path(url) for url in shot["mediaUrls"]]
        paths[0].rename(paths[0].with_suffix(".offline"))
        recovery = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(store.get_agent_run(order.id)["status"], "generating")
            self.assertFalse(recovery.tasks)
        return order, task, paths

    async def test_missing_novel_download_queries_the_original_node_without_running_it_again(self):
        order, task, paths = await self.interrupted_images(1)
        store = app_config.get_state_store()
        node = store.get_shot(task.scene_id)["externalTaskId"]
        with patch.object(novel_provider, "is_lane_account_available", return_value=False):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(store.get_shot(task.scene_id)["externalTaskId"], node)
        run = store.get_agent_run(order.id)
        self.assertEqual(run["status"], "completed")
        current = agent_service.output_url_to_local_path(run["finalVideoUrl"])
        self.assertEqual(current.read_bytes(), paths[0].with_suffix(".offline").read_bytes())
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])

    async def test_incomplete_novel_batch_preserves_each_paid_node_until_its_files_are_back(self):
        order, task, paths = await self.interrupted_images(2)
        store = app_config.get_state_store()
        original = store.get_shot(task.scene_id)
        commands = self.commands()
        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(self.commands(), commands)
        self.assertEqual(store.get_shot(task.scene_id)["novelImageParts"], original["novelImageParts"])
        paths[0].with_suffix(".offline").rename(paths[0])
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(store.get_agent_run(order.id)["status"], "completed")
        self.assertEqual(store.get_shot(task.scene_id)["mediaUrls"], original["mediaUrls"])
        self.assertEqual(self.commands().count("node run"), 2)
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])

    async def test_recovered_batch_keeps_the_original_bytes_for_every_paid_node(self):
        order, task, paths = await self.interrupted_images(2)
        store = app_config.get_state_store()
        paths[0].with_suffix(".offline").rename(paths[0])
        saved = paths[1].read_bytes()
        paths[1].write_bytes(b"x" * len(saved))
        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(store.get_agent_run(order.id)["stage"], "result_ready")
        self.assertEqual(len(store.get_shot(task.scene_id)["receivedMediaDigests"]), 2)
        paths[1].write_bytes(saved)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(self.commands().count("node run"), 2)
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])

    async def test_incomplete_generation_identity_is_never_used_for_a_second_download(self):
        order, task, paths = await self.interrupted_images(1)
        store = app_config.get_state_store()
        saved = store.get_shot(task.scene_id)
        before = store.get_agent_run(order.id)
        for missing in ("threadId", "runId"):
            with self.subTest(missing=missing), patch.object(
                novel_provider, "resume_novel_task", AsyncMock(side_effect=AssertionError("unsafe replay")),
            ) as poll:
                changed = copy.deepcopy(saved)
                changed["novelNodeReceipt"].pop(missing)
                store.upsert_agent_run(before)
                store.upsert_shot(changed, default_run_id=order.id)
                agent_service.restore_persistent_state()
                await agent_service.resume_persistent_tasks()
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                poll.assert_not_awaited()
                self.assertEqual(store.get_agent_run(order.id)["stage"], "result_ready")
        paths[0].with_suffix(".offline").rename(paths[0])
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])

    async def test_recovered_image_batch_checks_count_node_ordinals_directory_and_order(self):
        order, task, paths = await self.interrupted_images(2)
        store = app_config.get_state_store()
        saved = store.get_shot(task.scene_id)
        before = store.get_agent_run(order.id)
        paths[0].with_suffix(".offline").rename(paths[0])
        for fault in ("duplicate", "partial", "exchanged", "owner", "scene-order", "other-run"):
            with self.subTest(fault=fault):
                shot = copy.deepcopy(saved)
                run = copy.deepcopy(before)
                parts = shot["novelImageParts"]
                if fault == "duplicate":
                    parts[0]["submitId"] = parts[1]["submitId"]
                elif fault == "partial":
                    parts.pop(0)
                    shot["mediaUrls"].pop(0)
                    shot["videoUrl"] = shot["mediaUrls"][0]
                elif fault == "exchanged":
                    parts[0]["file"], parts[1]["file"] = parts[1]["file"], parts[0]["file"]
                    shot["mediaUrls"].reverse()
                    shot["videoUrl"] = shot["mediaUrls"][0]
                elif fault == "owner":
                    shot["novelNodeReceipt"]["taskRef"] = parts[0]["submitId"]
                elif fault == "scene-order":
                    run["scenes"][0]["mediaUrls"].reverse()
                else:
                    parts[0]["submitId"] = novel_provider.encode_task_ref(
                        "900001", novel_provider.node_key("other", "other", 1, image_number=1),
                    )
                store.upsert_agent_run(run)
                store.upsert_shot(shot, default_run_id=order.id)
                agent_service.restore_persistent_state()
                await agent_service.resume_persistent_tasks()
                await agent_service.reconcile_late_official_results()
                blocked = store.get_agent_run(order.id)
                self.assertEqual(blocked["stage"], "result_ready")
                self.assertIn("回执不一致", blocked["error"])
                self.assertFalse(blocked.get("finalVideoUrl"))
        store.upsert_agent_run(before)
        store.upsert_shot(saved, default_run_id=order.id)
        agent_service.restore_persistent_state()
        await agent_service.resume_persistent_tasks()
        self.assertEqual(store.get_agent_run(order.id)["status"], "completed")
        self.assertEqual(self.commands().count("node run"), 2)
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])

    async def check_interrupted_node_restart(self, interruption):
        order, task = await self.queued_image("海上浮标")
        store = app_config.get_state_store()
        (self.data_dir / "interrupt").touch()
        communicate = novel_provider.communicate_cli_process

        async def after_receipt(process, timeout, *, capture_receipt):
            if not capture_receipt:
                return await communicate(process, timeout)
            # A real local CLI has flushed both pipes but has not exited.
            for _ in range(400):
                if (self.data_dir / "acknowledged").exists():
                    break
                await asyncio.sleep(0.01)
            else:
                process.kill()
                await process.communicate()
                self.fail("No receipt from the local CLI")
            if interruption == "pipe":
                process.stderr.set_exception(BrokenPipeError())
            if interruption == "cancel":
                asyncio.get_running_loop().call_soon(asyncio.current_task().cancel)
            return await communicate(process, 0.1, capture_receipt=True)

        expected = asyncio.CancelledError if interruption == "cancel" else ExternalTaskPending
        with patch.object(novel_provider, "communicate_cli_process", after_receipt), self.assertRaises(expected):
            await agent_service.execute_generation_task(task, self.lane_account)
        saved = store.get_shot(task.scene_id)
        self.assertNotIn("private-cli-diagnostic", str(saved))
        receipt = saved["novelNodeReceipt"]
        self.assertEqual((receipt["threadId"], receipt["runId"]), ("t1", "r1"))
        agent_service.restore_persistent_state()
        recovery = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery):
            await agent_service.resume_persistent_tasks()
        resumed, = recovery.tasks
        _, key = novel_provider.decode_task_ref(receipt["taskRef"])
        for status in ("succeeded", "failed"):
            other = {"key": key, "status": status, "threadId": "t2", "runId": "r2"}
            reply = novel_provider.NovelEnvelope(0, {"status": "success", "data": {"items": [other]}}, "", "")
            with patch.object(novel_provider, "_query_node", return_value=reply), self.assertRaises(ExternalTaskPending):
                await agent_service.execute_generation_task(resumed, self.lane_account)
        self.assertFalse(store.get_agent_run(order.id).get("finalVideoUrl"))
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])
        await agent_service.execute_generation_task(resumed, self.lane_account)
        self.assertEqual(store.get_agent_run(order.id)["status"], "completed")
        self.assertEqual(self.commands().count("node run"), 1)

    async def test_two_json_streams_preserve_generation_across_restart(self):
        await self.check_interrupted_node_restart("timeout")

    async def test_broken_diagnostic_pipe_preserves_generation_across_restart(self):
        await self.check_interrupted_node_restart("pipe")

    async def test_cancel_between_cli_receipt_and_exit_preserves_generation_across_restart(self):
        await self.check_interrupted_node_restart("cancel")

    async def test_generation_receipt_is_private_and_durable_before_first_poll(self):
        order, task = await self.queued_image("湖面")
        store = app_config.get_state_store()
        with patch.object(novel_provider, "wait_for_node", side_effect=asyncio.CancelledError()):
            with self.assertRaises(asyncio.CancelledError):
                await agent_service.execute_generation_task(task, self.lane_account)
        saved = store.get_shot(task.scene_id)
        receipt = saved["novelNodeReceipt"]
        self.assertEqual(receipt["taskRef"], saved["externalTaskId"])
        self.assertEqual((receipt["threadId"], receipt["runId"]), ("t1", "r1"))
        self.assertNotIn("novelNodeReceipt", main.shots_db[task.scene_id].model_dump())
        self.assertNotIn("novelNodeReceipt", json.dumps(store.get_agent_run(order.id)))
        agent_service.restore_persistent_state()
        recovery = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery):
            await agent_service.resume_persistent_tasks()
        self.assertEqual(len(recovery.tasks), 1)
        stale = novel_provider.NovelEnvelope(1, {
            "status": "error", "data": {"threadId": "t2", "runId": "r1"},
            "error": {"code": "GENERATION_TOOL_FAILED", "message": "stale"},
        }, "", "")
        with patch.object(novel_provider, "_query_node", return_value=stale):
            with self.assertRaises(ExternalTaskPending):
                await agent_service.execute_generation_task(recovery.tasks[0], self.lane_account)
        self.assertEqual(store.get_shot(task.scene_id)["novelNodeReceipt"], receipt)
        await agent_service.execute_generation_task(recovery.tasks[0], self.lane_account)
        self.assertEqual(main.agent_runs[order.id].status, "completed")
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(len(store.list_credit_transactions()), 1)

    async def test_duplicate_node_poll_keys_do_not_overwrite_the_wrong_generation(self):
        order, task = await self.queued_image("海边")
        store = app_config.get_state_store()
        with patch.object(novel_provider, "wait_for_node", side_effect=asyncio.CancelledError()):
            with self.assertRaises(asyncio.CancelledError):
                await agent_service.execute_generation_task(task, self.lane_account)
        receipt = store.get_shot(task.scene_id)["novelNodeReceipt"]
        self.assertEqual(receipt["runId"], "r1")
        agent_service.restore_persistent_state()
        # The second occurrence names our task, but cannot erase the first.
        program = r'''
import json, sys
from pathlib import Path
args = sys.argv
assert args[2:4] == ["node", "result"]
item = {"key": args[args.index("--key") + 1], "runId": "r1", "status": args[1]}
if "--out" in args:
    target = Path(args[args.index("--out") + 1]) / "wrong.png"
    target.write_bytes(b"another generation")
    item["localPath"] = str(target)
reply = json.dumps({"status": "success", "data": {"items": [item]}})
print(reply.replace('"runId": "r1"', '"runId":"other","runId":"r1"'))
'''
        script = self.data_dir / "mock_duplicate_result.py"
        script.write_text(program, encoding="utf-8")
        for state in ("failed", "succeeded"):
            with (
                self.subTest(state=state),
                patch.object(novel_provider, "resolve_novel_command", return_value=[sys.executable, str(script), state]),
                self.assertRaises(ExternalTaskPending),
            ):
                await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(store.get_shot(task.scene_id)["novelNodeReceipt"], receipt)
        self.assertFalse(store.get_agent_run(order.id).get("finalVideoUrl"))
        await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(store.get_agent_run(order.id)["status"], "completed")
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])

    async def test_partial_acknowledgment_enriched_by_poll_rejects_conflicting_item_error(self):
        cli = novel_provider.run_novel
        run, scene, shot = self.job()

        async def partial(args, **kwargs):
            reply = await cli(args, **kwargs)
            if args[:2] == ["node", "run"]:
                reply.items[0].pop("runId")
            elif args[:2] == ["node", "result"] and "--out" in args:
                item = reply.items[0]
                if item["status"] == "running":
                    item.update(threadId="t1", runId="r1")
                else:
                    item.update(status="failed", error={"code": "GENERATION_TOOL_FAILED", "runId": "r2"})
            return reply

        with patch.object(novel_provider, "run_novel", side_effect=partial):
            with self.assertRaises(ExternalTaskPending):
                await self.generate(run, scene, shot)
        self.assertEqual(shot.novelNodeReceipt.runId, "r1")
        self.assertEqual(shot.novelNodeReceipt.threadId, "t1")
        self.assertFalse(list(self.output_dir.rglob("*.mp4")))
        self.assertEqual(self.commands().count("node run"), 1)

    async def test_ambiguous_paid_receipt_cannot_be_cleared_by_unidentified_success(self):
        cli = novel_provider.run_novel
        run, scene, shot = self.job()

        async def conflict(args, **kwargs):
            reply = await cli(args, **kwargs)
            if args[:2] == ["node", "run"]:
                reply.data["runId"] = "other-run"
            return reply

        with patch.object(novel_provider, "run_novel", side_effect=conflict):
            with self.assertRaises(ExternalTaskPending):
                await self.generate(run, scene, shot)
        self.assertTrue(shot.novelNodeReceipt.ambiguous)
        with self.assertRaises(ExternalTaskPending):
            await self.generate(run, scene, shot)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertFalse(list(self.output_dir.rglob("*.mp4")))

    async def test_partial_node_receipts_reject_conflicts_in_each_available_id(self):
        cli = novel_provider.run_novel
        for field in ("threadId", "runId"):
            with self.subTest(field=field):
                run, scene, shot = self.job()
                run.id += "-" + field

                async def partial(args, **kwargs):
                    reply = await cli(args, **kwargs)
                    if args[:2] == ["node", "run"]:
                        reply.items[0].pop("threadId" if field == "runId" else "runId")
                    if args[:2] == ["node", "result"] and "--out" in args:
                        reply.data[field] = "other"
                    return reply

                with patch.object(novel_provider, "run_novel", side_effect=partial):
                    with self.assertRaises(ExternalTaskPending):
                        await self.generate(run, scene, shot)
                await self.generate(run, scene, shot)
        self.assertEqual(self.commands().count("node run"), 2)

    async def test_lost_submit_reply_binds_first_active_node_before_later_failure(self):
        order, task = await self.queued_image("[submit-response-timeout] 天空")
        with self.assertRaises(ExternalTaskPending) as lost:
            await agent_service.execute_generation_task(task, self.lane_account)
        await agent_service.handle_generation_failure(task, self.lane_account, lost.exception, True)
        store = app_config.get_state_store()

        async def switched(context, project_id, key, **kwargs):
            item = {"key": key, "status": "running", "threadId": "t1", "runId": "original"}
            if kwargs.get("output_dir"):
                item.update(status="failed", runId="foreign")
            return novel_provider.NovelEnvelope(0, {"status": "success", "data": {"items": [item]}}, "", "")

        with patch.object(novel_provider, "_query_node", side_effect=switched):
            with self.assertRaises(ExternalTaskPending):
                await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(store.get_shot(task.scene_id)["novelNodeReceipt"]["runId"], "original")
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(len(store.list_credit_transactions(run_id=order.id)), 1)

    @patch.object(app_config, "NOVEL_NATIVE_WINDOWS", True)
    async def test_pending_node_prevents_windows_login_transfer_until_original_settles(self):
        (self.data_dir / "shared-login").touch()
        with patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": self.account_id}):
            await self.pool.initialize()
            order, task = await self.queued_image("山间晨雾")
            with patch.object(novel_provider, "wait_for_node", side_effect=asyncio.CancelledError()):
                with self.assertRaises(asyncio.CancelledError):
                    await agent_service.execute_generation_task(task, self.lane_account)
            self.assertTrue(agent_service.expire_generation_run(main.agent_runs[order.id]))
            other = self.pool.create_account(display_name="second", region="cn", actor="test@example.test")
            store = app_config.get_state_store()
            ledger = store.list_credit_transactions(run_id=order.id)
            saved = store.get_shot(task.scene_id)
            calls = self.calls()
            with patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": other["id"]}):
                await self.pool.initialize()
                self.assertEqual(novel_provider.novel_lane_status()["readyAccounts"], 0)
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                self.assertEqual(store.get_metadata(novel_provider.WINDOWS_OWNER_KEY)["accountId"], self.account_id)
                self.assertEqual(store.get_shot(task.scene_id)["externalTaskId"], saved["externalTaskId"])
                self.assertEqual(self.calls(), calls)
                self.assertFalse((Path(other["homeDir"]) / "mock-novel-calls.jsonl").exists())
            await self.pool.initialize()
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(self.commands().count("node run"), 1)
            self.assertEqual(store.get_shot(task.scene_id)["accountId"], self.lane_account.id)
            self.assertEqual(store.list_credit_transactions(run_id=order.id), ledger)
            with patch.dict(os.environ, {"DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID": other["id"]}):
                await self.pool.initialize()
                self.assertTrue(novel_provider.is_lane_account_available(other["id"]))
                self.assertFalse(novel_provider.is_lane_account_available(self.account_id))

    async def test_refunded_node_waits_for_enabled_owner_and_finished_login(self):
        order, task = await self.queued_image("江面")
        store = app_config.get_state_store()
        with patch.object(novel_provider, "wait_for_node", side_effect=asyncio.CancelledError()):
            with self.assertRaises(asyncio.CancelledError):
                await agent_service.execute_generation_task(task, self.lane_account)
        self.assertTrue(agent_service.expire_generation_run(main.agent_runs[order.id]))
        ledger = store.list_credit_transactions(run_id=order.id)
        saved = store.get_shot(task.scene_id)
        calls = self.calls()
        for enabled, login, authorizing in (
            (False, "logged_in", False), (True, "expired", False), (True, "logged_in", True),
        ):
            store.update_jimeng_account(self.account_id, {"enabled": enabled, "novelLoginState": login})
            with (
                self.subTest(enabled=enabled, login=login, authorizing=authorizing),
                patch.object(agent_service.jimeng_account_pool, "novel_login_running", return_value=authorizing),
                patch.object(novel_provider, "resume_novel_task", AsyncMock(
                    side_effect=ExternalTaskPending(saved["externalTaskId"], "等待原账号"),
                )) as poll,
            ):
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                self.assertEqual(store.get_agent_run(order.id)["status"], "reconciling")
                self.assertEqual(store.get_shot(task.scene_id)["externalTaskId"], saved["externalTaskId"])
                poll.assert_not_awaited()
        self.assertEqual(self.calls(), calls)
        agent_service.restore_persistent_state()
        await agent_service.resume_persistent_tasks()
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(store.get_shot(task.scene_id)["accountId"], self.lane_account.id)
        self.assertEqual(store.list_credit_transactions(run_id=order.id), ledger)

    async def test_stopped_node_recovery_discards_inflight_download_and_preserves_refund(self):
        order, task = await self.queued_image("江面")
        store = app_config.get_state_store()
        with patch.object(novel_provider, "wait_for_node", side_effect=asyncio.CancelledError()):
            with self.assertRaises(asyncio.CancelledError):
                await agent_service.execute_generation_task(task, self.lane_account)
        self.assertTrue(agent_service.expire_generation_run(main.agent_runs[order.id]))
        self.assertEqual(store.get_agent_run(order.id)["status"], "reconciling")
        ledger = store.list_credit_transactions(run_id=order.id)
        self.assertEqual(len(ledger), 2)

        async def finish_after_stop(context, project_id, key, *, output_dir, **kwargs):
            agent_service.stop_reconciling_run(order.id)
            target = output_dir / "late.png"
            target.write_bytes(b"late")
            item = {"key": key, "status": "succeeded", "threadId": "t1", "runId": "r1", "localPath": str(target)}
            return novel_provider.NovelEnvelope(0, {"status": "success", "data": {"items": [item]}}, "", "")

        with patch.object(novel_provider, "_query_node", side_effect=finish_after_stop):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        agent_service.restore_persistent_state()
        self.assertEqual(agent_service.recover_late_downloaded_runs(), 0)
        self.assertEqual(store.get_agent_run(order.id)["status"], "failed")
        self.assertEqual(store.get_shot(task.scene_id)["externalReconciliationState"], "expired")
        self.assertEqual(store.list_credit_transactions(run_id=order.id), ledger)
        self.assertFalse(list((app_config.OUTPUTS_DIR / order.id).rglob("*.png")))

    async def test_accepted_receipt_write_failure_retries_only_the_poll(self):
        order, task = await self.queued_image("烽火")
        write = agent_service._write_runtime_snapshot

        def fail_receipt(payload, shots):
            if shots[0].get("novelNodeReceipt"):
                raise sqlite3.OperationalError("receipt unavailable")
            return write(payload, shots)

        with patch.object(agent_service, "_write_runtime_snapshot", side_effect=fail_receipt):
            with self.assertRaises(JimengCliTaskPending) as pending:
                await agent_service.execute_generation_task(task, self.lane_account)
        await agent_service.handle_generation_failure(task, self.lane_account, pending.exception, True)
        agent_service.restore_persistent_state()
        store = app_config.get_state_store()
        self.assertEqual(store.get_shot(task.scene_id)["novelNodeReceipt"]["runId"], "r1")
        await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(len(store.list_credit_transactions(run_id=order.id)), 1)
        self.assertEqual(store.get_agent_run(order.id)["status"], "completed")

    async def test_image_batch_has_a_new_receipt_for_each_node(self):
        cli = novel_provider.run_novel
        receipts = {}

        async def unique(args, **kwargs):
            reply = await cli(args, **kwargs)
            if args[:2] == ["node", "run"]:
                key = reply.items[0]["key"]
                receipts[key] = f"run-{len(receipts)}"
                reply.items[0]["runId"] = receipts[key]
            if args[:2] == ["node", "result"] and "--out" in args:
                item = reply.items[0]
                item["runId"] = receipts[item["key"]]
            return reply

        run, scene, shot = self.job(model="5.5", resolution="1.5k")
        run.generateNum = 3
        with patch.object(novel_provider, "run_novel", side_effect=unique):
            result = await self.generate(run, scene, shot, task_type="text2image")
        self.assertEqual(len(result.files), 3)
        self.assertEqual(shot.novelNodeReceipt.runId, "run-2")
        self.assertEqual(shot.novelNodeReceipt.taskRef, result.submit_id)
        self.assertEqual(self.commands().count("node run"), 3)

    async def test_claim_storage_failure_and_explicit_refusal_only_allow_one_accepted_generation(self):
        order, task = await self.queued_image("[refused-once] 海边")
        store = app_config.get_state_store()
        with patch.object(store, "claim_novel_node", side_effect=sqlite3.OperationalError("database unavailable")):
            with self.assertRaises(JimengCliTaskPending) as pending:
                await agent_service.execute_generation_task(task, self.lane_account)
        await agent_service.handle_generation_failure(task, self.lane_account, pending.exception, True)
        self.assertNotIn("node run", self.commands())
        self.assertTrue(store.get_shot(task.scene_id).get("novelPreparedNode"))
        with self.assertRaises(ExternalProviderBusy) as refused:
            await agent_service.execute_generation_task(task, self.lane_account)
        await agent_service.handle_generation_failure(task, self.lane_account, refused.exception, True)
        self.assertIsNone(store.get_shot(task.scene_id).get("externalTaskId"))
        await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(self.commands().count("node run"), 2)
        self.assertEqual(main.agent_runs[order.id].status, "completed")
        self.assertEqual(len(store.list_credit_transactions()), 1)

    async def test_late_ready_after_timeout_and_restart_never_repeats_node_run(self):
        order, task = await self.queued_image("[submit-response-timeout] 海边")
        with self.assertRaises(ExternalTaskPending) as raised:
            await agent_service.execute_generation_task(task, self.lane_account)
        await agent_service.handle_generation_failure(task, self.lane_account, raised.exception, True)
        accepted = raised.exception.submit_id
        agent_service.restore_persistent_state()
        recovery = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery):
            await agent_service.resume_persistent_tasks()
        self.assertEqual(len(recovery.tasks), 1)
        real_query = novel_provider._query_node
        statuses = []

        async def stale_then_live(context, project_id, key, **kwargs):
            if not statuses:
                statuses.append("ready")
                return novel_provider.NovelEnvelope(
                    0, {"status": "success", "data": {"items": [{"key": key, "status": "ready"}]}}, "", "",
                )
            reply = await real_query(context, project_id, key, **kwargs)
            statuses.append(reply.items[0]["status"])
            return reply

        with patch.object(novel_provider, "_query_node", side_effect=stale_then_live):
            await agent_service.execute_generation_task(recovery.tasks[0], self.lane_account)
        self.assertEqual(statuses, ["ready", "running", "succeeded"])
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(self.commands().count("credit estimate"), 1)
        self.assertEqual(main.shots_db[task.scene_id].externalTaskId, accepted)
        self.assertEqual(main.agent_runs[order.id].status, "completed")
        self.assertEqual(len(app_config.get_state_store().list_credit_transactions()), 1)

    async def test_saved_node_recovers_if_interrupted_before_the_paid_command(self):
        _, task = await self.queued_image("湖面")
        with patch.object(novel_provider, "_estimate_node", side_effect=asyncio.CancelledError()):
            with self.assertRaises(asyncio.CancelledError):
                await agent_service.execute_generation_task(task, self.lane_account)
        prepared = app_config.get_state_store().get_shot(task.scene_id)
        self.assertEqual(prepared.get("novelPreparedNode"), prepared["externalTaskId"])
        self.assertNotIn("novelPreparedNode", main.shots_db[task.scene_id].model_dump())
        agent_service.restore_persistent_state()
        recovery = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery):
            await agent_service.resume_persistent_tasks()
        await agent_service.execute_generation_task(recovery.tasks[0], self.lane_account)
        self.assertFalse(app_config.get_state_store().get_shot(task.scene_id).get("novelPreparedNode"))
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(self.commands().count("node create"), 1)

    async def test_legacy_idle_is_not_proof_that_the_paid_command_never_started(self):
        key = "ds/agent-1/agent-1-scene-1-a1"
        self.set_node(key, status="idle")
        run, scene, shot = self.job(task_ref=novel_provider.encode_task_ref("900001", key))
        with self.assertRaises(ExternalTaskPending) as pending:
            await self.generate(run, scene, shot)
        self.assertEqual(pending.exception.submit_id, shot.externalTaskId)
        self.assertEqual(set(self.commands()), {"node result"})

    async def test_unrelated_canvas_responses_cannot_redirect_a_new_or_final_generation(self):
        for final in (False, True):
            with self.subTest(final=final):
                run, scene, shot = self.job()
                commands = []

                async def wrong_node(command, **kwargs):
                    commands.append(command[:2])
                    data = {"key": "ds/other", "items": [{"key": "ds/other", "status": "idle"}]}
                    return novel_provider.NovelEnvelope(0, {"status": "success", "data": data}, "", "")

                with patch.object(novel_provider, "ensure_project", return_value="900001"), \
                        patch.object(novel_provider, "run_novel", side_effect=wrong_node):
                    with self.assertRaises(ExternalProviderError) as raised:
                        if final:
                            await novel_provider.finalize_novel_draft(
                                shot=shot, account=self.lane_account, source_task_ref="novel:900001:ds/original",
                                output_dir=self.output_dir,
                            )
                        else:
                            await self.generate(run, scene, shot)
                self.assertEqual(raised.exception.code, "NodeMismatch")
                self.assertEqual(commands, [["node", "finalize" if final else "create"]])
                self.assertIsNone(shot.externalTaskId)

    async def test_paid_node_submission_prioritizes_receipts_and_ignores_foreign_rejections(self):
        ref = "novel:900001:ds/original"
        context = novel_provider.account_context(self.lane_account)
        for item in ({"key": "ds/other", "status": "failed"},
                     {"key": "ds/original", "status": "submitted", "runId": "r1", "threadId": "t1"}):
            with self.subTest(key=item["key"]):
                reply = novel_provider.NovelEnvelope(1, {
                    "status": "error", "error": {"code": "SUBMIT_REJECTED"}, "data": {"items": [item]},
                }, "", "")
                with patch.object(novel_provider, "run_novel", return_value=reply):
                    with self.assertRaises(ExternalTaskPending) as raised:
                        await novel_provider._submit_node(context, ref)
                self.assertEqual(raised.exception.submit_id, ref)

    async def test_direct_receipt_overrides_a_conflicting_busy_refusal(self):
        context = novel_provider.account_context(self.lane_account)
        ref = "novel:900001:ds/original"
        reply = novel_provider.NovelEnvelope(1, {
            "status": "error",
            "data": {"key": "ds/original", "threadId": "t1", "runId": "r1"},
            "error": {"code": "SUBMIT_REJECTED", "submitted": False, "message": "服务器繁忙"},
        }, "", "")
        with patch.object(novel_provider, "run_novel", return_value=reply):
            with self.assertRaises(ExternalTaskPending) as raised:
                await novel_provider._submit_node(context, ref)
        self.assertEqual(raised.exception.submit_id, ref)

    async def test_resumed_node_not_found_keeps_receipt_and_never_creates_a_second_node(self):
        run, scene, shot = self.job(prompt="[submit-response-timeout] 海边")
        with self.assertRaises(ExternalTaskPending):
            await self.generate(run, scene, shot)
        ref = shot.externalTaskId
        missing = novel_provider.NovelEnvelope(
            1, {"status": "error", "error": {"code": "TARGET_NOT_FOUND", "message": "节点不存在"}}, "", "",
        )
        with patch.object(novel_provider, "_query_node", return_value=missing):
            with self.assertRaises(ExternalTaskPending) as raised:
                await self.generate(run, scene, shot)
        self.assertEqual(raised.exception.submit_id, ref)
        self.assertEqual((await self.generate(run, scene, shot)).submit_id, ref)
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(self.commands().count("node create"), 1)

    async def test_node_poll_rejects_mixed_receipts_and_leftover_files(self):
        ref = "novel:900001:ds/my-node"
        context = novel_provider.account_context(self.lane_account)
        for problem in ("wrong_key", "mixed", "project", "failure", "no_status", "foreign_path", "empty",
                        "no_file", "truncated"):
            with self.subTest(problem=problem):
                async def untrusted(*args, output_dir, **kwargs):
                    candidate = output_dir / "foreign.mp4"
                    if problem == "foreign_path":
                        candidate = self.data_dir / "other-order.mp4"
                    candidate.parent.mkdir(parents=True, exist_ok=True)
                    if problem != "no_file":
                        candidate.write_bytes({"empty": b"", "truncated": MP4_BYTES[:-1]}.get(problem, MP4_BYTES))
                    item = {"key": "ds/my-node", "status": "succeeded"}
                    if problem != "no_file":
                        item["localPath"] = str(candidate)
                    data = {"items": [item]}
                    if problem in ("wrong_key", "failure"):
                        item["key"] = "ds/other"
                    if problem == "failure":
                        item.update(status="failed", error={"message": "other order rejected"})
                    if problem == "mixed":
                        data["items"].insert(0, {"key": "ds/other", "status": "succeeded"})
                    if problem == "project":
                        data["projectId"] = "other-canvas"
                    if problem == "no_status":
                        item.pop("status")
                    return novel_provider.NovelEnvelope(0, {"status": "success", "data": data}, "", "")

                with patch.object(novel_provider, "_query_node", side_effect=untrusted):
                    with self.assertRaises(ExternalTaskPending) as raised:
                        await novel_provider.wait_for_node(
                            context, ref, media_kind="video", output_dir=self.output_dir, timeout_seconds=1,
                        )
                self.assertEqual(raised.exception.submit_id, ref)
                self.assertEqual(list(self.output_dir.rglob("*.mp4")), [])

    async def test_image_batch_uses_upper_case_resolution_and_one_image_per_node(self):
        run, scene, shot = self.job(model="5.5", resolution="1.5k")
        run.generateNum = 3
        result = await self.generate(run, scene, shot, task_type="text2image")
        creates = [call for call in self.calls() if call[:2] == ["node", "create"]]
        self.assertEqual(len(creates), 3)
        for create in creates:
            self.assertEqual(create[create.index("--model") + 1], "seedream_5.5")
            self.assertIn("resolution=1.5K", create)
            self.assertIn("count=1", create)
            self.assertNotIn("duration=5", create)
        self.assertEqual(len(set(result.files)), 3)
        self.assertTrue(all(Path(file).read_bytes() == b"mock-media" for file in result.files))
        self.assertEqual((shot.providerEstimatedCredits, shot.providerCredits), (45, 45))

    async def test_insufficient_credits_pauses_only_that_account(self):
        run, scene, shot = self.job(prompt="[reject-credit] 海边")
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        self.assertFalse(raised.exception.retryable)
        self.assertIn("积分不足", str(raised.exception))
        self.assertFalse(novel_provider.is_lane_account_available(self.account_id))
        self.assertEqual(novel_provider.novel_lane_status()["pausedAccounts"], [self.account_id])

    async def test_failed_generation_reports_the_moderation_reason(self):
        run, scene, shot = self.job(prompt="[fail-content] 海边")
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        self.assertIn("内容审核", str(raised.exception))
        self.assertFalse(raised.exception.retryable)
        self.assertTrue(novel_provider.is_lane_account_available(self.account_id))

    async def test_video_edit_uses_source_parameters_after_a_settled_rejection_and_restart(self):
        user = self.add_user("edit-user", "edit-user@example.com", balance=10000)
        set_model_availability("novel_seedance2.5_flash", True)
        path = self.data_dir / "original.mp4"
        path.write_bytes(MP4_BYTES)
        reference = main.UploadedReference(
            id="source-video", userId=user.id, name=path.name, path=str(path),
            mediaType="video", durationSeconds=5.135,
        )
        main.uploaded_references[reference.id] = reference
        agent_service.persist_uploaded_reference(reference)
        scheduler = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", scheduler):
            run = await video_service.create_run(main.AgentCreatePayload(
                taskType="multimodal2video", jimengModel="novel_seedance2.5_flash", ratio="16:9", duration=5,
                resolution="720p", idea="[duration-only-edit] 给视频里的人物脸部打马赛克", videoIds=[reference.id],
            ), user)
        task = scheduler.tasks[0]
        with self.assertRaises(novel_provider.NovelVideoEditParametersRequired) as raised:
            await agent_service.execute_generation_task(task, self.lane_account)
        self.assertTrue(agent_service.is_retryable_generation_error(raised.exception))
        await agent_service.handle_generation_failure(task, self.lane_account, raised.exception, will_retry=True)

        main.agent_runs.pop(run.id)
        main.shots_db.pop(task.scene_id)
        agent_service.load_agent_run_from_store(run.id)
        self.assertTrue(main.shots_db[task.scene_id].novelFollowSourceVideo)
        recovery = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery):
            await agent_service.resume_persistent_tasks()
        retry = recovery.tasks[0]
        self.assertEqual(retry.attempt, 2)
        await agent_service.execute_generation_task(retry, self.lane_account)

        self.assertEqual(main.agent_runs[run.id].status, "completed")
        first, second = [call for call in self.calls() if call[:2] == ["node", "create"]]
        self.assertIn("ratio=16:9", first)
        self.assertIn("duration=5", first)
        self.assertIn("taskType=edit", second)
        self.assertFalse(any(value.startswith(("ratio=", "duration=")) for value in second))
        self.assertIn("node get", self.commands())
        self.assertIn("Seedance_2.5_flash", second)
        self.assertIn(f"视频1=file:{path}", second)
        self.assertEqual(self.commands().count("node run"), 2)
        store = app_config.get_state_store()
        self.assertEqual(store.get_user(user_id=user.id)["creditBalance"], 10000 - run.creditCost)
        self.assertEqual([(t["type"], t["amount"]) for t in store.list_credit_transactions(run_id=run.id)],
                         [("debit", -run.creditCost)])

    async def test_all_novel_video_reference_models_use_the_same_settled_edit_handling(self):
        models = [
            model for model in task_models("multimodal2video")
            if capabilities.provider_for_model(model) == capabilities.NOVEL_PROVIDER
            and capabilities.multimodal_reference_limits(model)["video"]
        ]
        self.assertIn("novel_seedance2.5", models)
        self.assertIn("novel_seedance2.5_flash", models)
        self.assertIn("novel_seedance2.5_draft", models)

        async def reject(_context, _key, build_arguments, **_kwargs):
            calls.append(build_arguments())
            raise novel_provider.NovelVideoEditParametersRequired("视频编辑的比例和时长须跟随原视频")

        for model in models:
            with self.subTest(model=model), patch.object(novel_provider, "_generate_novel_node", side_effect=reject):
                calls = []
                run, scene, shot = self.job(model=model)
                refs = dict(task_type="multimodal2video", video_paths=[Path("source.mp4")])
                with self.assertRaises(novel_provider.NovelVideoEditParametersRequired) as first:
                    await self.generate(run, scene, shot, **refs)
                self.assertIn("ratio=16:9", calls[0])
                self.assertIn("duration=5", calls[0])
                self.assertTrue(first.exception.retryable)

                shot.novelFollowSourceVideo = True
                with self.assertRaises(novel_provider.NovelVideoEditParametersRequired) as repeated:
                    await self.generate(run, scene, shot, **refs)
                self.assertIn("taskType=edit", calls[1])
                self.assertFalse(any(value.startswith(("ratio=", "duration=")) for value in calls[1]))
                self.assertFalse(repeated.exception.retryable)

    async def test_edit_retry_requires_a_verified_saved_edit_node_before_submission(self):
        run, scene, shot = self.job()
        shot.novelFollowSourceVideo = True
        key = novel_provider.node_key(run.id, scene.id, 1)
        task_ref = novel_provider.encode_task_ref("900001", key)
        shot.novelPreparedNode = shot.externalTaskId = task_ref
        self.set_node(key, status="idle", params={"taskType": "edit", "duration": 5})
        with self.assertRaises(novel_provider.NovelVideoEditParametersRequired) as caught:
            await self.generate(run, scene, shot, task_type="multimodal2video", video_paths=[Path("source.mp4")])
        self.assertFalse(caught.exception.retryable)
        self.assertNotIn("node run", self.commands())

    async def test_unaccepted_edit_parameter_rejection_can_switch_modes(self):
        run, scene, shot = self.job(prompt="[edit-rejected-before-submit] 给视频打码")
        with self.assertRaises(novel_provider.NovelVideoEditParametersRequired) as caught:
            await self.generate(run, scene, shot, task_type="multimodal2video", video_paths=[Path("source.mp4")])
        self.assertTrue(caught.exception.retryable)
        self.assertIsNone(shot.novelNodeReceipt)

    async def test_video_edit_does_not_resubmit_while_upstream_credits_are_reserved(self):
        run, scene, shot = self.job(prompt="[unsettled-video-edit] 给视频打码")
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot, task_type="multimodal2video", video_paths=[Path("source.mp4")])
        self.assertFalse(agent_service.is_retryable_generation_error(raised.exception))
        self.assertEqual(self.commands().count("node run"), 1)

    async def test_seedream_busy_retries_remaining_images_after_restart(self):
        user = self.add_user("image-user", "image-user@example.com", balance=30)
        set_model_availability("5.5", True)
        scheduler = AcceptingScheduler()
        request = main.AgentCreatePayload(
            taskType="text2image", jimengModel="5.5", resolution="2k", generateNum=3,
            idea="[fail-busy-second-image] 海边",
        )
        with patch.object(agent_service, "generation_scheduler", scheduler):
            run = await video_service.create_run(request, user)
        task = scheduler.tasks[0]
        shot = main.shots_db[task.scene_id]

        with self.assertRaises(ExternalProviderError) as raised:
            await agent_service.execute_generation_task(task, self.lane_account)

        failure = raised.exception
        self.assertIn("服务器繁忙，请稍后重试", failure.reason)
        self.assertTrue(agent_service.is_retryable_generation_error(failure))
        self.assertGreaterEqual(failure.retry_delay_seconds, 20)
        self.assertTrue(shot.externalTaskId.endswith("-image-2-a1"))
        await agent_service.handle_generation_failure(task, self.lane_account, failure, will_retry=True)
        self.assertIsNone(shot.externalTaskId)
        self.assertEqual(main.agent_runs[run.id].stage, "provider_retrying")
        self.assertEqual(len(shot.novelImageParts), 1)

        main.agent_runs.pop(run.id)
        main.shots_db.pop(task.scene_id)
        agent_service.load_agent_run_from_store(run.id)
        recovery_scheduler = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery_scheduler):
            await agent_service.resume_persistent_tasks()
        retry = recovery_scheduler.tasks[0]
        self.assertEqual(retry.attempt, 2)

        await agent_service.execute_generation_task(retry, self.lane_account)
        shot = main.shots_db[retry.scene_id]
        self.assertEqual(main.agent_runs[run.id].status, "completed")
        submits = [call[call.index("--key") + 1].rsplit("-image-", 1)[1]
                   for call in self.calls() if call[:2] == ["node", "run"]]
        self.assertEqual(submits, ["1-a1", "2-a1", "2-a2", "3-a2"])
        self.assertEqual(len(shot.mediaUrls), 3)
        for url in shot.mediaUrls:
            self.assertEqual(agent_service.output_url_to_local_path(url).read_bytes(), b"mock-media")
        self.assertEqual(shot.providerCredits, 45)
        self.assertEqual(app_config.get_state_store().get_user(user_id=user.id)["creditBalance"], 12)

    async def test_expired_login_requeues_new_work_but_keeps_submitted_work_bound(self):
        token = self.home_dir / ".local" / "share" / "dreamina_novel_cli" / "byted_cli_user_token.json"
        token.unlink()
        run, scene, shot = self.job()
        with self.assertRaises(ExternalProviderBusy):
            await self.generate(run, scene, shot)
        self.assertEqual(self.record_now()["novelLoginState"], "expired")
        self.assertFalse(novel_provider.is_lane_account_available(self.account_id))

        task_ref = novel_provider.encode_task_ref("900001", "ds/agent-1/agent-1-scene-1-a1")
        run, scene, shot = self.job(task_ref=task_ref)
        with self.assertRaises(ExternalTaskPending) as raised:
            await self.generate(run, scene, shot)
        self.assertEqual(raised.exception.submit_id, task_ref)

    async def test_missing_cli_is_reported_without_touching_the_account(self):
        with patch.object(novel_provider, "resolve_novel_command", return_value=None):
            self.assertFalse(novel_provider.is_lane_account_available(self.account_id))
            run, scene, shot = self.job()
            with self.assertRaises(ExternalProviderError) as raised:
                await self.generate(run, scene, shot)
        self.assertIn("jimeng-novel", str(raised.exception))
        self.assertEqual(self.record_now()["novelLoginState"], "logged_in")

    async def test_sample_is_finalized_on_its_own_node(self):
        draft_key = "ds/agent-1/agent-1-scene-1-a1"
        self.set_node(draft_key, status="succeeded", prompt="海边")
        shot = SimpleNamespace(externalTaskId=None, providerCredits=None, providerEstimatedCredits=None)
        submitted = []

        async def on_submit(task_ref):
            submitted.append(task_ref)
            shot.externalTaskId = task_ref

        result = await novel_provider.finalize_novel_draft(
            shot=shot, account=self.lane_account,
            source_task_ref=novel_provider.encode_task_ref("900001", draft_key),
            output_dir=self.output_dir, on_submit=on_submit, timeout_seconds=60,
        )
        self.assertEqual(submitted, [f"novel:900001:{draft_key}.final"])
        self.assertEqual(self.commands()[:4], ["node finalize", "node result", "credit estimate", "node run"])
        self.assertTrue(Path(result.files[0]).is_file())

        unfinished = SimpleNamespace(externalTaskId=None, providerCredits=None, providerEstimatedCredits=None)
        self.set_node("ds/other", status="running")
        with self.assertRaises(ExternalProviderError) as raised:
            await novel_provider.finalize_novel_draft(
                shot=unfinished, account=self.lane_account,
                source_task_ref=novel_provider.encode_task_ref("900001", "ds/other"),
                output_dir=self.output_dir, timeout_seconds=60,
            )
        self.assertIn("无法转为正片", str(raised.exception))

    async def test_upscale_never_delivers_a_different_receipt_or_file(self):
        source = self.data_dir / "source.mp4"
        source.write_bytes(b"video")
        for problem in ("run", "thread", "missing", "outside", "empty", "not_found", "truncated"):
            with self.subTest(problem=problem):
                _, _, shot = self.job()
                shot.externalTaskId = "novel-upscale:ut1:ur1"

                async def reply(command, **kwargs):
                    target = Path(command[command.index("--out") + 1])
                    if problem == "outside":
                        target = self.data_dir / "other-file.mp4"
                    target.write_bytes({"empty": b"", "truncated": MP4_BYTES[:-1]}.get(problem, MP4_BYTES))
                    data = {"path": str(target), "threadId": "ut1", "runId": "ur1"}
                    if problem == "run":
                        data["runId"] = "ur2"
                    if problem == "thread":
                        data["threadId"] = "ut2"
                    if problem == "missing":
                        data.pop("runId")
                    if problem == "not_found":
                        return novel_provider.NovelEnvelope(1, {"status": "error", "error": {"code": "TARGET_NOT_FOUND"}}, "", "")
                    return novel_provider.NovelEnvelope(0, {"status": "success", "data": data}, "", "")

                with patch.object(novel_provider, "run_novel", side_effect=reply):
                    with self.assertRaises(ExternalTaskPending) as raised:
                        await novel_provider.upscale_novel_video(
                            shot=shot, account=self.lane_account, source_path=source, target="1080p",
                            output_dir=self.output_dir, timeout_seconds=1,
                        )
                self.assertEqual(raised.exception.submit_id, "novel-upscale:ut1:ur1")
                self.assertEqual(list(self.output_dir.rglob("*.mp4")), [])

    async def test_paid_cli_interrupted_after_receipt_preserves_ids_without_delivering(self):
        original_wait = asyncio.wait_for

        async def deadline(aw, timeout):
            return await original_wait(aw, timeout=min(timeout, 0.05))

        source = self.data_dir / "source.mp4"
        source.write_bytes(b"video")
        ref = "novel:900001:ds/original"
        context = novel_provider.account_context(self.lane_account)
        for kind in ("node", "upscale", "conflict", "upscale-pipe", "node-pipe"):
            with self.subTest(kind=kind):
                _, _, shot = self.job()
                drained = asyncio.Event()
                process = SimpleNamespace(returncode=None, kill=drained.set)
                update = AsyncMock()
                accept = AsyncMock()

                async def communicate():
                    if kind.endswith("-pipe"):
                        raise BrokenPipeError()
                    await drained.wait()
                    response = {"status": "success", "data": {"threadId": "t1", "runId": "r1"}}
                    if kind == "node":
                        response["data"]["key"] = "ds/original"
                    if kind == "conflict":
                        response["error"] = {"runId": "other", "submitted": False}
                    return json.dumps(response).encode(), b""

                process.communicate = AsyncMock(side_effect=communicate)
                expected = JimengCliSubmissionUncertain if kind in ("conflict", "upscale-pipe") else ExternalTaskPending
                with (
                    patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as launch,
                    patch.object(asyncio, "wait_for", deadline),
                    self.assertRaises(expected) as raised,
                ):
                    if kind.startswith("node"):
                        await novel_provider._submit_node(context, ref, shot=shot, on_update=update)
                    else:
                        await novel_provider.upscale_novel_video(
                            shot=shot, account=self.lane_account, source_path=source, target="1080p",
                            output_dir=self.output_dir, on_submit=accept, timeout_seconds=1,
                        )
                self.assertEqual(launch.await_count, 1)
                self.assertEqual(process.communicate.await_count, 1)
                self.assertTrue(drained.is_set())
                if kind == "node":
                    update.assert_awaited_once()
                    self.assertEqual(raised.exception.submit_id, ref)
                    self.assertEqual((shot.novelNodeReceipt.threadId, shot.novelNodeReceipt.runId), ("t1", "r1"))
                if kind == "upscale":
                    accept.assert_awaited_once_with("novel-upscale:t1:r1")
                    self.assertEqual(raised.exception.submit_id, "novel-upscale:t1:r1")
                else:
                    accept.assert_not_awaited()
                self.assertEqual(list(self.output_dir.rglob("*.mp4")), [])

    async def test_partial_or_duplicate_identity_never_binds_inner_upscale_receipt(self):
        for raw in (
            b'{"status":"ok","data":{"runId":"A","runId":"B","threadId":"t"}}',
            b'{"runId":"A","parent":{"status":"ok","data":{"runId":"B","threadId":"t"}}',
        ):
            with self.subTest(raw=raw):
                _, _, shot = self.job()
                source = self.data_dir / "clip.mp4"
                source.write_bytes(b"video")
                accept = AsyncMock()
                process = SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(raw, b"")))
                with (
                    patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as launch,
                    self.assertRaises(JimengCliSubmissionUncertain),
                ):
                    await novel_provider.upscale_novel_video(
                        shot=shot, account=self.lane_account, source_path=source, target="1080p",
                        output_dir=self.output_dir, on_submit=accept, timeout_seconds=1,
                    )
                accept.assert_not_awaited()
                self.assertEqual(launch.await_count, 1)

    async def test_upscale_rejects_conflicting_generation_ids_before_on_submit(self):
        _, _, shot = self.job()
        source = self.data_dir / "source.mp4"
        source.write_bytes(b"video")
        accept = AsyncMock()
        reply = novel_provider.NovelEnvelope(1, {
            "status": "error", "data": {"threadId": "t1", "runId": "r1"},
            "error": {"runId": "r2", "code": "SUBMIT_REJECTED", "submitted": False},
        }, "", "")
        with (
            patch.object(novel_provider, "run_novel", return_value=reply),
            self.assertRaises(JimengCliSubmissionUncertain),
        ):
            await novel_provider.upscale_novel_video(
                shot=shot, account=self.lane_account, source_path=source, target="1080p",
                output_dir=self.output_dir, on_submit=accept, timeout_seconds=1,
            )
        accept.assert_not_awaited()

    async def test_upscale_receipt_survives_a_conflicting_error(self):
        _, _, shot = self.job()
        source = self.data_dir / "source.mp4"
        source.write_bytes(b"video")
        submitted = []

        async def accept(ref):
            submitted.append(ref)

        reply = novel_provider.NovelEnvelope(1, {
            "status": "error", "data": {"threadId": "t1", "runId": "r1"},
            "error": {"code": "SUBMIT_REJECTED", "submitted": False},
        }, "", "")
        with patch.object(novel_provider, "run_novel", return_value=reply):
            with self.assertRaises(ExternalTaskPending) as raised:
                await novel_provider.upscale_novel_video(
                    shot=shot, account=self.lane_account, source_path=source, target="1080p",
                    output_dir=self.output_dir, on_submit=accept, timeout_seconds=1,
                )
        self.assertEqual(submitted, ["novel-upscale:t1:r1"])
        self.assertEqual(raised.exception.submit_id, submitted[0])

    async def test_invalid_saved_references_cannot_start_another_paid_command(self):
        for is_upscale, ref in ((False, "novel:incomplete"), (True, "novel-upscale::")):
            with self.subTest(ref=ref):
                run, scene, shot = self.job()
                shot.externalTaskId = ref
                source = self.data_dir / "source.mp4"
                source.write_bytes(b"video")
                with patch.object(novel_provider, "run_novel", side_effect=AssertionError("must not send a command")):
                    with self.assertRaises(ExternalTaskPending) as raised:
                        if is_upscale:
                            await novel_provider.upscale_novel_video(
                                shot=shot, account=self.lane_account, source_path=source, target="1080p",
                                output_dir=self.output_dir, timeout_seconds=1,
                            )
                        else:
                            await self.generate(run, scene, shot)
                self.assertEqual(raised.exception.submit_id, ref)

    async def test_unknown_upscale_does_not_return_to_the_unbound_queue(self):
        _, _, shot = self.job()
        source = self.data_dir / "source.mp4"
        source.write_bytes(b"video")
        with patch.object(novel_provider, "run_novel", side_effect=novel_provider.NovelCommandTimeout("timeout")):
            with self.assertRaises(JimengCliSubmissionUncertain):
                await novel_provider.upscale_novel_video(
                    shot=shot, account=self.lane_account, source_path=source, target="1080p",
                    output_dir=self.output_dir, timeout_seconds=1,
                )

    async def test_upscale_resumes_the_same_command_until_the_file_arrives(self):
        source = self.data_dir / "clip.mp4"
        source.write_bytes(b"source-video")
        shot = SimpleNamespace(externalTaskId=None, providerCredits=None, providerEstimatedCredits=None)
        submitted = []

        async def on_submit(task_ref):
            submitted.append(task_ref)

        result = await novel_provider.upscale_novel_video(
            shot=shot, account=self.lane_account, source_path=source, target="1080p", mode="fast",
            output_dir=self.output_dir, on_submit=on_submit, timeout_seconds=60,
        )
        upscale_calls = [call for call in self.calls() if call[:1] == ["upscale"]]
        self.assertEqual(len(upscale_calls), 2)
        self.assertEqual(upscale_calls[0], upscale_calls[1])
        self.assertEqual(submitted, ["novel-upscale:ut1:ur1"])
        self.assertEqual(Path(result.files[0]).name, "clip.1080p.mp4")
        self.assertEqual(Path(result.files[0]).read_bytes(), MP4_BYTES)
        self.assertEqual(shot.providerCredits, 5)


class NovelArgumentTest(unittest.TestCase):
    def test_novel_profile_tracks_the_account_home_even_on_windows(self):
        home = Path("synthetic") / "user-a"
        env = novel_provider.novel_account_env(home, {"HOME": "other", "USERPROFILE": "other", "XDG_DATA_HOME": "other"})
        self.assertEqual(env["HOME"], str(home))
        self.assertEqual(env["USERPROFILE"], str(home))
        self.assertEqual(env["XDG_DATA_HOME"], str(home / ".local" / "share"))

    def build(self, **overrides):
        values = dict(task_type="text2video", model="novel_seedance2.5", prompt="海边", ratio="16:9",
                      resolution="720p", duration=6)
        values.update(overrides)
        return novel_provider.build_node_arguments(**values)

    def test_reference_modes_map_to_the_documented_flags(self):
        first, last = Path("first.png"), Path("last.png")
        argv = self.build(task_type="image2video", image_paths=[first], ratio="")
        self.assertEqual(argv[argv.index("--first-frame") + 1], f"file:{first}")
        self.assertNotIn("--last-frame", argv)
        self.assertFalse(any(value.startswith("ratio=") for value in argv))

        argv = self.build(task_type="frames2video", image_paths=[first, last], ratio="")
        self.assertEqual(argv[argv.index("--last-frame") + 1], f"file:{last}")

        argv = self.build(
            task_type="multimodal2video", prompt="小明@image_file_1 和小红@image_file_2 走路",
            image_paths=[first, last], video_paths=[Path("ref.mp4")], audio_paths=[Path("voice.mp3")],
            image_labels=["小明", "小红"],
        )
        references = [argv[index + 1] for index, value in enumerate(argv) if value == "--ref"]
        self.assertEqual(
            references,
            [f"图片1=file:{first}", f"图片2=file:{last}", "视频1=file:ref.mp4", "音频1=file:voice.mp3"],
        )
        prompt = argv[argv.index("--prompt") + 1]
        self.assertIn("小明{{图片1}} 和小红{{图片2}} 走路", prompt)
        self.assertIn("小明={{图片1}}、小红={{图片2}}", prompt)
        self.assertNotIn("@image_file", prompt)

    def test_image_to_image_explicitly_binds_every_alias(self):
        argv = self.build(task_type="image2image", model="5.5", prompt="处理{{图片2}}",
                          image_paths=[Path("cup.png"), Path("table.png")])
        prompt = argv[argv.index("--prompt") + 1]
        self.assertEqual(prompt.count("{{图片1}}"), 1)
        self.assertEqual(prompt.count("{{图片2}}"), 1)

    def test_sample_model_never_sends_a_resolution(self):
        argv = self.build(model=NOVEL_DRAFT_MODEL, resolution="480p")
        self.assertEqual(argv[argv.index("--model") + 1], "Seedance_2.5_draft")
        self.assertFalse(any(value.startswith("resolution=") for value in argv))
        self.assertIn("duration=6", argv)

    def test_third_party_models_use_the_official_keys(self):
        for model, key in (
            ("novel_happywan", "happywan"), ("novel_happywan_prime", "happywan_prime"), ("novel_kling4.5", "kling_4.5_preview"),
            ("novel_kling4.0", "kling_4.0"), ("novel_pixverse_v7", "pixverse_v7"),
        ):
            argv = self.build(model=model, resolution="1080p", duration=20)
            self.assertEqual(argv[argv.index("--model") + 1], key)
            self.assertIn("resolution=1080p", argv)
        argv = self.build(model="novel_kling4.5_draft", resolution="480p")
        self.assertEqual(argv[argv.index("--model") + 1], "kling_4.5_preview_draft")
        self.assertFalse(any(value.startswith("resolution=") for value in argv))

    def test_wrong_reference_counts_are_refused_before_any_upload(self):
        with self.assertRaises(ExternalProviderError):
            self.build(task_type="frames2video", image_paths=[Path("only.png")])
        with self.assertRaises(ExternalProviderError):
            self.build(task_type="text2video", image_paths=[Path("stray.png")])

    def test_task_references_round_trip_and_keys_are_stable(self):
        key = novel_provider.node_key("agent-1 7/x", "scene:1", 3)
        self.assertEqual(key, "ds/agent-1-7-x/scene-1-a3")
        self.assertEqual(novel_provider.decode_task_ref(novel_provider.encode_task_ref("900001", key)), ("900001", key))
        self.assertIsNone(novel_provider.decode_task_ref("novel-upscale:t:r"))
        self.assertIsNone(novel_provider.decode_task_ref("12345"))
        self.assertEqual(novel_provider.pool_account_id(novel_provider.lane_account_id("jimeng-ab")), "jimeng-ab")

    def test_login_output_is_parsed_into_link_and_code(self):
        material = novel_provider.parse_login_material(
            "请在即梦网页确认授权（如未自动打开，请手动访问）：\nhttps://jimeng.jianying.com/ai-tool/cli-auth?a=1\n用户验证码：abc123\n"
        )
        self.assertEqual(material, {"verificationUri": "https://jimeng.jianying.com/ai-tool/cli-auth?a=1", "userCode": "abc123"})


class NovelCapabilityAndPricingTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()

    def tearDown(self):
        self.stop_isolated_data()

    def request(self, **overrides):
        values = dict(task_type="text2video", prompt="海边", model="novel_seedance2.5", ratio="16:9",
                      resolution="720p", duration=5)
        values.update(overrides)
        return GenerationRequest(**values)

    def test_verified_novel_reference_video_duration_limits(self):
        for model, seconds, reason in (
            ("novel_wan3.0", (15.117,), "总时长不能超过 15 秒"),
            ("novel_wan3.0", (8.0, 8.0), "总时长不能超过 15 秒"),
            ("novel_seedance2.0fast_vip", (1.79,), "1.8-15.2 秒"),
            ("novel_seedance2.0fast_vip", (15.25,), "1.8-15.2 秒"),
        ):
            with self.subTest(model=model, seconds=seconds), self.assertRaisesRegex(CapabilityError, reason):
                validate_generation_request_params(self.request(
                    task_type="multimodal2video", model=model, video_count=len(seconds),
                    reference_video_durations=seconds,
                ))

        for model, seconds in (
            ("novel_wan3.0", (7.5, 7.5)),
            ("novel_seedance2.0fast_vip", (1.8, 15.2)),
            ("novel_wan3.0", (0,)),
            ("novel_seedance2.5_flash", (5.135,)),
        ):
            with self.subTest(model=model, seconds=seconds):
                request = validate_generation_request_params(self.request(
                    task_type="multimodal2video", model=model, video_count=len(seconds),
                    reference_video_durations=seconds,
                ))
                self.assertEqual(request.reference_video_durations, seconds)

    def test_models_only_appear_on_the_task_types_they_support(self):
        self.assertIn("novel_seedance2.5_flash", task_models("frames2video"))
        for model in ("novel_seedance2.0mini", "novel_happyhorse1.1"):
            self.assertIn(model, task_models("text2video"))
            self.assertIn(model, task_models("multimodal2video"))
            self.assertNotIn(model, task_models("image2video"))
            self.assertNotIn(model, task_models("frames2video"))

    def test_live_limits_are_enforced(self):
        validate_generation_request_params(self.request(resolution="4k", duration=30))
        validate_generation_request_params(self.request(model="novel_happyhorse1.1", duration=3))
        rejected = (
            self.request(model="novel_seedance2.5_flash", resolution="1080p"),
            self.request(model="novel_seedance2.5_draft", resolution="720p"),
            self.request(model="novel_wan3.0", ratio="21:9"),
            self.request(model="novel_happyhorse1.1", ratio=""),
            self.request(model="novel_happyhorse1.1", resolution="480p"),
            self.request(model="novel_seedance2.0_vip", duration=16),
            self.request(task_type="multimodal2video", model="novel_seedance2.5_draft", audio_count=1, image_count=1),
            self.request(task_type="multimodal2video", model="novel_happyhorse1.1", video_count=1),
        )
        for request in rejected:
            with self.subTest(model=request.model, resolution=request.resolution, ratio=request.ratio):
                with self.assertRaises(CapabilityError):
                    validate_generation_request_params(request)

    def test_video_is_billed_per_second_from_the_model_table(self):
        cost = billing_service.calculate_generation_credit_cost
        self.assertEqual(cost(validate_generation_request_params(self.request())), 130)
        self.assertEqual(cost(validate_generation_request_params(self.request(duration=6))), 156)
        self.assertEqual(cost(validate_generation_request_params(self.request(duration=4))), 104)
        self.assertEqual(cost(validate_generation_request_params(self.request(resolution="1080p", duration=10))), 840)
        self.assertEqual(billing.calculate_novel_video_credit_cost("novel_seedance2.0fast_vip", "480p", 7), 35)
        self.assertEqual(billing.calculate_video_upscale_credit_cost("fast", "1080p", 5), 10)
        with self.assertRaises(HTTPException):
            billing.calculate_video_upscale_credit_cost("standard", "4k", 5)

    def test_admin_prices_persist_and_incomplete_tables_are_refused(self):
        pricing = billing_service.load_generation_pricing()
        pricing.novelVideoModels["novel_seedance2.5"]["720p"] = 150
        pricing.videoUpscale["fast"]["1080p"] = 3
        billing_service.save_generation_pricing(pricing)
        loaded = billing_service.load_generation_pricing()
        self.assertEqual(loaded.novelVideoModels["novel_seedance2.5"]["720p"], 150)
        self.assertEqual(loaded.videoUpscale["fast"]["1080p"], 3)
        self.assertEqual(
            billing_service.calculate_generation_credit_cost(validate_generation_request_params(self.request())), 150,
        )
        del loaded.novelVideoModels["novel_seedance2.5"]["4k"]
        with self.assertRaises(HTTPException):
            billing_service.save_generation_pricing(loaded)

    def test_prices_saved_before_the_lane_existed_get_the_defaults(self):
        legacy = billing.default_generation_pricing().model_dump()
        legacy.pop("novelVideoModels")
        legacy.pop("videoUpscale")
        legacy["imageModels"]["5.5"]["4k"] = 12
        app_config.get_state_store().set_metadata(billing_service.GENERATION_PRICING_METADATA_KEY, legacy)
        loaded = billing_service.load_generation_pricing()
        self.assertEqual(loaded.novelVideoModels, billing.NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS)
        self.assertEqual(loaded.imageModels["5.5"], {"1.5k": 4, "2k": 6})


class ThirdPartyModelTest(unittest.TestCase):
    def check(self, task_type, model, **changes):
        return validate_generation_request_params(GenerationRequest(task_type=task_type, model=model, prompt="海边", **changes))

    def test_limits_follow_each_model(self):
        self.assertEqual(self.check("text2video", "novel_happywan", resolution="720p", duration=45).duration, 45)
        self.check("multimodal2video", "novel_happywan_prime", resolution="480p", duration=10, image_count=50, video_count=10, audio_count=10)
        self.check("frames2video", "novel_kling4.5", resolution="1080p", duration=45, image_count=2)
        self.check("text2video", "novel_pixverse_v7", resolution="2k", ratio="9:16", duration=30)
        for arguments in (
            ("text2video", "novel_happywan", dict(resolution="4k", duration=5)),
            ("text2video", "novel_happywan", dict(resolution="720p", duration=46)),
            ("text2video", "novel_kling4.5", dict(resolution="720p", duration=5)),
            ("multimodal2video", "novel_kling4.5", dict(resolution="1080p", duration=5, image_count=1)),
            ("text2video", "novel_kling4.0", dict(resolution="1080p", ratio="3:4", duration=5)),
            ("multimodal2video", "novel_kling4.0", dict(resolution="1080p", duration=5, image_count=1, audio_count=1)),
            ("frames2video", "novel_pixverse_v7", dict(resolution="720p", duration=5, image_count=2)),
        ):
            with self.subTest(arguments=arguments), self.assertRaises(CapabilityError):
                self.check(arguments[0], arguments[1], **arguments[2])

    def test_every_model_is_priced_noted_and_unlisted_until_reviewed(self):
        enabled = model_availability._default_enabled()
        for model in (*capabilities.NOVEL_VIDEO_MODELS, *capabilities.NOVEL_DRAFT_FINAL_MODELS.values()):
            with self.subTest(model=model):
                self.assertFalse(enabled[model])
                resolutions = capabilities.TEXT2VIDEO_MODELS.get(model, {"resolutions": ("1080p",)})["resolutions"]
                self.assertEqual(set(billing.NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS[model]), set(resolutions))
                self.assertTrue(model in capabilities.novel_service_models() or model in MODEL_NOTES)


class CatalogCheckTest(NovelLaneTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_lane()

    async def asyncTearDown(self):
        await self.pool.stop()
        self.stop_lane()

    async def test_reports_official_quotes_and_missing_models_without_generating(self):
        lines, complete = await novel_catalog_check.check_models(["novel_happywan"])
        self.assertFalse(complete)
        self.assertIn("短剧 CLI 授权", lines[0])

        self.sign_in()
        commands = []

        async def official(arguments, **_):
            commands.append(tuple(arguments[:2]))
            data = {
                ("model", "list"): {"models": [{"modelId": "happywan"}, {"modelId": "vidu_q4"}]},
                ("model", "describe"): {"durationRange": [2, 45]},
                ("credit", "estimate"): {"items": [{"estimatedCredits": 51}]},
            }[tuple(arguments[:2])]
            return novel_provider.NovelEnvelope(0, {"status": "success", "data": data}, "", "")

        with patch.object(novel_provider, "run_novel", official):
            lines, complete = await novel_catalog_check.check_models(["novel_happywan", "novel_kling4.5"])
        report = "\n".join(lines)
        self.assertFalse(complete)
        self.assertIn("720p: 官方报价 51 即梦积分 / 5 秒，站内 65 积分，按 1.3 倍建议 70", report)
        self.assertIn("官方目录里没有这个模型", report)
        self.assertIn("vidu_q4", report)
        self.assertEqual(set(commands), {("model", "list"), ("model", "describe"), ("credit", "estimate")})


class FollowUpFixture(NovelLaneTestBase):
    async def asyncSetUp(self):
        self.start_lane()
        self.sign_in()
        self.scheduler = AcceptingScheduler()
        self.follow_patches = [patch.object(agent_service, "generation_scheduler", self.scheduler)]
        for active in self.follow_patches:
            active.start()
        self.user = self.add_user("follow-user", "follow@example.com", balance=5000)
        self.other = self.add_user("follow-other", "other@example.com", balance=5000)
        for model in (NOVEL_FINALIZE_MODEL, NOVEL_UPSCALE_MODEL):
            set_model_availability(model, True)

    async def asyncTearDown(self):
        for active in reversed(self.follow_patches):
            active.stop()
        await self.pool.stop()
        self.stop_lane()

    def finished_run(self, run_id="agent-src", *, model=NOVEL_DRAFT_MODEL, resolution="480p", created_at=None, owner=None):
        owner = owner or self.user
        now = time.time()
        video = app_config.OUTPUTS_DIR / run_id / f"{run_id}-scene-1" / "result.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"video")
        url = f"/api/outputs/{run_id}/{run_id}-scene-1/result.mp4"
        scene = main.AgentRunScene(
            id=f"{run_id}-scene-1", number="01", time="00:00 - 00:05", title="文生视频", prompt="海边",
            duration=5, status="completed", videoUrl=url,
        )
        run = main.AgentRun(
            id=run_id, userId=owner.id, userEmail=owner.email, status="completed", stage="completed",
            creationMode="single", taskType="text2video", idea="海边", duration=5, style="电影感", ratio="16:9",
            jimengModel=model, resolution=resolution, mediaType="video", scenes=[scene], finalVideoUrl=url,
            createdAt=created_at or now, updatedAt=now,
        )
        shot = main.Shot(
            id=scene.id, prompt="海边", duration=5, engine="novel", status="completed", progress=100, videoUrl=url,
            accountId=self.lane_account.id,
            externalTaskId=novel_provider.encode_task_ref("900001", f"ds/{run_id}/{run_id}-scene-1-a1"),
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot
        agent_service.persist_runtime_state(run)
        return run, shot

    def balance(self, user):
        return app_config.get_state_store().get_user(user_id=user.id)["creditBalance"]


class FollowUpServiceTest(FollowUpFixture, unittest.IsolatedAsyncioTestCase):
    async def test_same_source_follow_up_keys_cannot_return_another_users_upscale(self):
        source, _ = self.finished_run()
        other = self.other.model_copy(update={"id": self.user.id + ":extra", "email": "scoped@example.test"})
        main.save_users({other.email: other})
        other_source, _ = self.finished_run("other-src", owner=other)
        first = await follow_up_service.create_follow_up_run(
            source.id, "upscale", self.user, resolution="2k", mode="cinema", idempotency_key="extra:up",
        )
        second = await follow_up_service.create_follow_up_run(
            other_source.id, "upscale", other, resolution="2k", mode="cinema", idempotency_key="up",
        )
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(second.userId, other.id)
        self.assertEqual(second.sourceRunId, other_source.id)
        self.assertEqual(self.balance(self.user), 4920)
        self.assertEqual(self.balance(other), 4920)

    async def test_sample_becomes_a_separately_charged_final_run_on_the_same_account(self):
        source, _ = self.finished_run()
        run = await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)

        self.assertEqual((run.taskType, run.jimengModel, run.resolution), ("video_finalize", NOVEL_FINALIZE_MODEL, "1080p"))
        self.assertEqual(run.sourceRunId, source.id)
        self.assertEqual(run.creditCost, 420)
        self.assertEqual(self.balance(self.user), 5000 - 420)
        self.assertEqual(run.stage, "jimeng_queued")
        task = self.scheduler.tasks[0]
        self.assertEqual((task.provider, task.bypass_queue), ("novel", True))

        # Only the account that owns the sample's canvas may run it.
        self.assertTrue(agent_service.can_account_run_generation_task(task, self.lane_account))
        stranger = agent_service.novel_lane_account("jimeng-else")
        self.assertFalse(agent_service.can_account_run_generation_task(task, stranger))
        self.assertFalse(agent_service.can_account_run_generation_task(
            task, agent_service.GenerationAccount(id="ark", backend="ark"),
        ))

        with self.assertRaises(HTTPException) as raised:
            await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(self.balance(self.user), 5000 - 420)

    async def test_kling_sample_is_listed_and_priced_apart_from_seedance(self):
        source, _ = self.finished_run("agent-kling", model="novel_kling4.5_draft")
        with self.assertRaises(HTTPException) as raised:
            await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)
        self.assertEqual(raised.exception.status_code, 409)
        set_model_availability("novel_kling4.5_final", True)
        run = await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)
        self.assertEqual((run.jimengModel, run.resolution, run.creditCost), ("novel_kling4.5_final", "1080p", 295))

    async def test_finalization_ignores_another_generation_on_the_same_node(self):
        source, sample = self.finished_run()
        self.set_node(novel_provider.decode_task_ref(sample.externalTaskId)[1], status="succeeded")
        order = await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)
        task = self.scheduler.tasks[0]
        store = app_config.get_state_store()
        query = novel_provider._query_node

        async def foreign(context, project_id, key, **kwargs):
            if not kwargs.get("output_dir"):
                return await query(context, project_id, key, **kwargs)
            item = {"key": key, "threadId": "t1", "runId": "r2", "status": status}
            if status == "succeeded":
                path = kwargs["output_dir"] / "foreign.mp4"
                path.write_bytes(b"foreign")
                item["localPath"] = str(path)
            return novel_provider.NovelEnvelope(0, {"status": "success", "data": {"items": [item]}}, "", "")

        for status in ("failed", "succeeded"):
            with patch.object(novel_provider, "_query_node", side_effect=foreign):
                with self.assertRaises(ExternalTaskPending) as pending:
                    await agent_service.execute_generation_task(task, self.lane_account)
            await agent_service.handle_generation_failure(task, self.lane_account, pending.exception, True)
            self.assertEqual(self.balance(self.user), 4580)
            self.assertEqual(len(store.list_credit_transactions()), 1)
            self.assertFalse(list((app_config.OUTPUTS_DIR / order.id).rglob("*.mp4")))
            self.assertEqual(self.commands().count("node run"), 1)
            self.assertEqual(store.get_shot(task.scene_id)["novelNodeReceipt"]["runId"], "r1")
            agent_service.restore_persistent_state()
        # CLI 1.0.6 can omit both IDs from subsequent responses.
        await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(store.get_agent_run(order.id)["status"], "completed")
        self.assertEqual(self.commands().count("node run"), 1)
        self.assertEqual(self.balance(self.user), 4580)

    async def test_finalize_is_limited_to_recent_samples_of_the_owner(self):
        normal, _ = self.finished_run("agent-normal", model="novel_seedance2.5", resolution="720p")
        expired, _ = self.finished_run("agent-old", created_at=time.time() - 8 * 24 * 3600)
        foreign, _ = self.finished_run("agent-foreign", owner=self.other)
        for run_id, status in ((normal.id, 409), (expired.id, 409), (foreign.id, 403), ("agent-missing", 404)):
            with self.subTest(run=run_id):
                with self.assertRaises(HTTPException) as raised:
                    await follow_up_service.create_follow_up_run(run_id, "finalize", self.user)
                self.assertEqual(raised.exception.status_code, status)
        self.assertEqual(self.scheduler.tasks, [])
        self.assertEqual(self.balance(self.user), 5000)

    async def test_follow_up_price_increase_needs_new_confirmation(self):
        source, _ = self.finished_run()
        for kind, options in (("finalize", {}), ("upscale", {"resolution": "2k", "mode": "cinema"})):
            with self.subTest(kind=kind):
                quote = follow_up_service.quote_follow_up(source, kind, **options)
                with self.assertRaises(HTTPException) as raised:
                    await follow_up_service.create_follow_up_run(
                        source.id, kind, self.user, max_credit_cost=quote["credits"] - 1, **options,
                    )
                self.assertEqual(raised.exception.status_code, 409)
                self.assertEqual(raised.exception.headers["X-Required-Credits"], str(quote["credits"]))
        self.assertEqual(self.scheduler.tasks, [])
        self.assertEqual(self.balance(self.user), 5000)

    async def test_upscale_requires_a_higher_target_and_bills_per_second(self):
        source, _ = self.finished_run("agent-clip", model="seedance2.0fast", resolution="720p")
        self.assertEqual(
            follow_up_service.quote_follow_up(source, "upscale", resolution="1080p", mode="fast")["credits"], 10,
        )
        for resolution, mode in (("720p", "fast"), ("4k", "standard"), ("8k", "fast"), ("1080p", "turbo")):
            with self.subTest(resolution=resolution, mode=mode):
                with self.assertRaises(HTTPException) as raised:
                    await follow_up_service.create_follow_up_run(
                        source.id, "upscale", self.user, resolution=resolution, mode=mode,
                    )
                self.assertEqual(raised.exception.status_code, 400)

        run = await follow_up_service.create_follow_up_run(
            source.id, "upscale", self.user, resolution="2k", mode="cinema", idempotency_key="up-1",
        )
        self.assertEqual((run.taskType, run.resolution, run.upscaleMode, run.creditCost), ("video_upscale", "2k", "cinema", 80))
        again = await follow_up_service.create_follow_up_run(
            source.id, "upscale", self.user, resolution="2k", mode="cinema", idempotency_key="up-1",
            max_credit_cost=0,
        )
        self.assertEqual(again.id, run.id)
        self.assertEqual(self.balance(self.user), 5000 - 80)
        # A new upscale has no node yet: any signed-in account may take it.
        task = self.scheduler.tasks[0]
        self.assertTrue(agent_service.can_account_run_generation_task(task, agent_service.novel_lane_account("jimeng-else")))

    async def test_unlisted_service_or_missing_account_blocks_before_charging(self):
        source, _ = self.finished_run()
        set_model_availability(NOVEL_FINALIZE_MODEL, False)
        with self.assertRaises(HTTPException) as raised:
            await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)
        self.assertEqual(raised.exception.status_code, 409)

        set_model_availability(NOVEL_FINALIZE_MODEL, True)
        app_config.get_state_store().update_jimeng_account(self.account_id, {"novelLoginState": "expired"})
        with self.assertRaises(HTTPException) as raised:
            await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)
        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(self.balance(self.user), 5000)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_submitted_upscale_never_moves_to_another_account_even_without_owner_metadata(self):
        source, _ = self.finished_run("agent-clip", model="seedance2.0fast", resolution="720p")
        order = await follow_up_service.create_follow_up_run(source.id, "upscale", self.user, resolution="1080p")
        task = self.scheduler.tasks[0]
        run = main.agent_runs[order.id]
        shot = main.shots_db[task.scene_id]
        run.status = "generating"
        run.generationStartedAt = time.time()
        shot.externalTaskId = "novel-upscale:t1:r1"
        for owner in (None, "old-invalid-account", "novel:other"):
            with self.subTest(owner=owner):
                shot.accountId = owner
                agent_service.persist_runtime_state(run)
                self.assertFalse(agent_service.can_account_run_generation_task(task, self.lane_account))
                with patch.object(novel_provider, "upscale_novel_video", side_effect=AssertionError("wrong account")):
                    with self.assertRaises(JimengCliTaskPending) as raised:
                        await agent_service.execute_generation_task(task, self.lane_account)
                await agent_service.handle_generation_failure(task, self.lane_account, raised.exception, True)
                self.assertEqual(shot.accountId, owner)
                self.assertEqual(shot.externalTaskId, "novel-upscale:t1:r1")
                self.assertEqual(app_config.get_state_store().get_shot(task.scene_id)["accountId"], owner)
                self.assertEqual(self.balance(self.user), 4990)

    async def test_finalize_rechecks_canvas_owner_after_dispatch(self):
        source, sample = self.finished_run()
        await follow_up_service.create_follow_up_run(source.id, "finalize", self.user)
        task = self.scheduler.tasks[0]
        self.assertTrue(agent_service.can_account_run_generation_task(task, self.lane_account))
        sample.accountId = "novel:other"
        with patch.object(novel_provider, "finalize_novel_draft", side_effect=AssertionError("wrong canvas")):
            with self.assertRaises(JimengAccountUnavailable):
                await agent_service.execute_generation_task(task, self.lane_account)

    async def test_upscale_interruption_before_receipt_survives_restart_without_recharging(self):
        source, _ = self.finished_run("agent-clip", model="seedance2.0fast", resolution="720p")
        run = await follow_up_service.create_follow_up_run(
            source.id, "upscale", self.user, resolution="1080p", idempotency_key="upscale-ack",
        )
        task = self.scheduler.tasks[0]
        store = app_config.get_state_store()
        saved = []

        async def interrupt(*args, **kwargs):
            saved.append(store.get_shot(task.scene_id))
            raise asyncio.CancelledError()

        with patch.object(novel_provider, "run_novel", side_effect=interrupt):
            with self.assertRaises(asyncio.CancelledError):
                await agent_service.execute_generation_task(
                    GenerationTask(run_id=task.run_id, scene_id=task.scene_id, owner_id=task.owner_id, provider="novel"),
                    self.lane_account,
                )
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0]["externalSubmissionUncertain"])
        self.assertEqual(saved[0]["accountId"], self.lane_account.id)
        agent_service.restore_persistent_state()
        recovery = AcceptingScheduler()
        with patch.object(agent_service, "generation_scheduler", recovery):
            await agent_service.resume_persistent_tasks()
            await agent_service.resume_persistent_tasks()
            replay = await follow_up_service.create_follow_up_run(
                source.id, "upscale", self.user, resolution="1080p", idempotency_key="upscale-ack",
            )
        self.assertEqual((replay.id, replay.stage), (run.id, "manual_reconciliation"))
        self.assertFalse(recovery.tasks)
        self.assertEqual(self.balance(self.user), 4990)
        self.assertEqual(len(store.list_credit_transactions()), 1)

    async def test_missing_upscale_file_is_neither_published_nor_purchased_again(self):
        source, _ = self.finished_run("agent-clip", model="seedance2.0fast", resolution="720p")
        order = await follow_up_service.create_follow_up_run(source.id, "upscale", self.user, resolution="1080p")
        task = self.scheduler.tasks[0]
        store = app_config.get_state_store()
        with patch.object(store, "upsert_agent_run", side_effect=fail_final_commit(store.upsert_agent_run)):
            await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(store.get_agent_run(order.id)["stage"], "result_ready")
        clip = agent_service.output_url_to_local_path(store.get_shot(task.scene_id)["videoUrl"])
        clip.rename(clip.with_suffix(".offline"))
        commands = self.commands()
        agent_service.restore_persistent_state()
        await agent_service.resume_persistent_tasks()
        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(store.get_agent_run(order.id)["stage"], "result_ready")
        self.assertIn("本地文件缺失", store.get_agent_run(order.id)["error"])
        self.assertEqual(self.commands(), commands)
        self.assertEqual([t["type"] for t in store.list_credit_transactions(run_id=order.id)], ["debit"])
        clip.with_suffix(".offline").rename(clip)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(store.get_agent_run(order.id)["status"], "completed")

    async def test_lane_execution_delivers_the_upscaled_file_to_the_history(self):
        source, _ = self.finished_run("agent-clip", model="seedance2.0fast", resolution="720p")
        run = await follow_up_service.create_follow_up_run(source.id, "upscale", self.user, resolution="1080p")
        task = self.scheduler.tasks[0]
        stored = main.agent_runs[run.id]

        await agent_service.execute_generation_task(
            GenerationTask(run_id=task.run_id, scene_id=task.scene_id, owner_id=task.owner_id, provider="novel"),
            self.lane_account,
        )

        shot = main.shots_db[stored.scenes[0].id]
        self.assertEqual(stored.status, "completed")
        self.assertEqual(shot.accountId, self.lane_account.id)
        self.assertEqual(shot.providerCredits, 5)
        self.assertTrue(shot.videoUrl.startswith(f"/api/outputs/{run.id}/"))
        self.assertTrue(shot.videoUrl.endswith("result.1080p.mp4"))
        self.assertEqual(agent_service.output_url_to_local_path(shot.videoUrl).read_bytes(), MP4_BYTES)


if __name__ == "__main__":
    unittest.main()

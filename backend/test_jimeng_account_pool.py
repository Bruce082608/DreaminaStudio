import asyncio
import json
import os
import socket
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from backend import jimeng_login
from backend.generation_scheduler import GenerationAccount, GenerationScheduler, GenerationTask
from backend.jimeng_account_pool import JimengAccountPoolError, JimengAccountPoolService
from backend.jimeng_cli import JimengCliOfficialLoginRequired
from backend.state_store import StateStore


# A stand-in for the official dreamina CLI that implements the verified
# v1.4.17 device-flow surface: `login --headless`, `login checklogin
# --device_code=... --poll=...`, `relogin --headless` and `user_credit`.
# It honors $HOME isolation exactly like the real binary (token file under
# $HOME/.local/share/dreamina/) so the tests cover the real subprocess path.
MOCK_DREAMINA_SCRIPT = """\
import json
import os
import sys
from pathlib import Path

home = Path(os.environ["HOME"])
token_file = home / ".local" / "share" / "dreamina" / "byted_cli_user_token.json"
args = sys.argv[1:]


def read_token():
    try:
        return json.loads(token_file.read_text(encoding="utf-8"))
    except Exception:
        return {}


if args[:2] == ["login", "checklogin"]:
    if (home / "deny.flag").exists():
        sys.stderr.write("授权失败：device_code=mock-device-secret 已被拒绝\\n")
        sys.exit(1)
    if (home / "approve.flag").exists():
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(json.dumps({"access_token": "mock-access-token"}))
        print("login success")
        sys.exit(0)
    sys.stderr.write("授权尚未完成\\n")
    sys.exit(1)

if args and args[0] in {"login", "relogin"}:
    if args[0] == "login" and read_token().get("access_token"):
        print("Existing login state is still valid; reused it.")
        sys.exit(0)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(json.dumps({"device_code": "mock-device-secret"}))
    print("verification_uri: https://www.capcut.com/activate")
    print("user_code: MOCK-1234")
    print("device_code: mock-device-secret")
    print("poll_interval: 5")
    print("expires_at: 2999-01-01T00:00:00Z")
    sys.exit(0)

if args[:1] == ["user_credit"]:
    if read_token().get("access_token"):
        print(json.dumps({"credit": 4321}))
        sys.exit(0)
    sys.stderr.write("未检测到有效登录态，请先执行 dreamina login\\n")
    sys.exit(1)

sys.exit(2)
"""


class JimengLoginHelperTest(unittest.TestCase):
    def test_browser_cookie_context_is_domain_scoped_and_allowlisted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_file = Path(temp_dir) / "private" / "browser-cookies.json"
            client = MagicMock()
            client.call.return_value = {
                "cookies": [
                    {"name": "_tea_web_id", "domain": ".jianying.com", "value": "device-1"},
                    {"name": "ttwid", "domain": "jimeng.jianying.com", "value": "trusted"},
                    {"name": "sessionid", "domain": ".jianying.com", "value": "must-not-save"},
                    {"name": "uifid", "domain": ".example.com", "value": "wrong-domain"},
                    {"name": "fpk1", "domain": "fakejianying.com", "value": "lookalike-domain"},
                ]
            }

            names = jimeng_login.save_browser_cookie_context(client, output_file)

            self.assertEqual(names, ["_tea_web_id", "ttwid"])
            self.assertEqual(
                json.loads(output_file.read_text(encoding="utf-8")),
                {"cookies": {"_tea_web_id": "device-1", "ttwid": "trusted"}},
            )

    @unittest.skipUnless(os.name == "posix", "Owner-only mode bits require POSIX")
    def test_browser_cookie_context_has_owner_only_mode(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_file = Path(temp_dir) / "browser-cookies.json"
            client = MagicMock()
            client.call.return_value = {
                "cookies": [{"name": "ttwid", "domain": "jimeng.jianying.com", "value": "trusted"}]
            }

            jimeng_login.save_browser_cookie_context(client, output_file)

            self.assertEqual(stat.S_IMODE(output_file.stat().st_mode), 0o600)

    def test_profile_lock_owner_must_be_on_this_host_and_alive(self):
        live_target = f"{socket.gethostname()}-4321"
        with patch("backend.jimeng_login.os.kill") as kill:
            self.assertTrue(jimeng_login._profile_lock_target_is_live(live_target))
            kill.assert_called_once_with(4321, 0)

        self.assertFalse(jimeng_login._profile_lock_target_is_live("old-container-4321"))

    def test_stale_profile_lock_files_are_removed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            profile_dir = Path(temp_dir) / "chrome-profile"
            profile_dir.mkdir()
            for name in jimeng_login.CHROME_PROFILE_LOCKS:
                (profile_dir / name).write_text("stale", encoding="utf-8")

            jimeng_login.clear_stale_profile_locks(profile_dir)

            self.assertTrue(
                all(
                    not (profile_dir / name).exists()
                    for name in jimeng_login.CHROME_PROFILE_LOCKS
                )
            )

    def test_chrome_error_tail_returns_last_non_empty_line(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            log_file = Path(temp_dir) / "chrome.log"
            log_file.write_text("first error\n\nfinal error\n", encoding="utf-8")

            self.assertEqual(jimeng_login.chrome_error_tail(log_file), "final error")

    def test_oauth_popup_is_preferred_over_jimeng_home(self):
        targets = [
            {
                "id": "home",
                "type": "page",
                "url": "https://jimeng.jianying.com/ai-tool/home/",
                "webSocketDebuggerUrl": "ws://127.0.0.1/home",
            },
            {
                "id": "oauth",
                "type": "page",
                "url": "https://open.douyin.com/platform/oauth/pc/auth?client_key=test",
                "webSocketDebuggerUrl": "ws://127.0.0.1/oauth",
            },
        ]
        with patch("backend.jimeng_login.http_json", return_value=targets):
            selected = jimeng_login.find_page_target(9333)

        self.assertEqual(selected["id"], "oauth")

    def test_login_entry_uses_trusted_mouse_events(self):
        client = MagicMock()
        client.call.side_effect = [
            {"result": {"value": {"x": 42, "y": 84, "area": 1536}}},
            {},
            {},
            {},
        ]

        self.assertTrue(jimeng_login.trigger_login(client))
        event_types = [
            call.args[1]["type"]
            for call in client.call.call_args_list[1:]
        ]
        self.assertEqual(event_types, ["mouseMoved", "mousePressed", "mouseReleased"])

    def test_login_flow_accepts_consent_before_other_visible_steps(self):
        client = MagicMock()
        with patch(
            "backend.jimeng_login.click_visible_text",
            return_value=True,
        ) as click:
            step = jimeng_login.advance_login_flow(client)

        self.assertEqual(step, "同意")
        click.assert_called_once_with(client, "同意")

    def test_screenshot_is_not_written_until_a_real_qr_is_found(self):
        client = MagicMock()
        client.call.return_value = {"result": {"value": None}}
        with tempfile.TemporaryDirectory() as temp_dir:
            screenshot = Path(temp_dir) / "login-qr.png"
            saved = jimeng_login.save_screenshot(client, screenshot)

        self.assertFalse(saved)
        self.assertFalse(screenshot.exists())
        self.assertEqual(client.call.call_count, 1)


class JimengAccountPoolServiceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = StateStore(self.root / "state.sqlite3")
        self.service = JimengAccountPoolService(
            store_factory=lambda: self.store,
            accounts_dir=self.root / "accounts",
            configured_accounts=[],
            login_headless=True,
            login_timeout_seconds=60,
        )

    async def asyncTearDown(self):
        await self.service.stop()
        self.temp_dir.cleanup()

    async def test_shared_profiles_stop_initialization_before_any_account_is_probed(self):
        shared = self.root / "private-folder"
        for label, accounts in (
            ("normalized", [GenerationAccount(id="group/a"), GenerationAccount(id="group a")]),
            ("home", [GenerationAccount(id=i, env={"HOME": str(shared)}) for i in ("left", "right")]),
            ("token", [GenerationAccount(id=i, env={"TOKEN_POOL_FILE": str(shared / "pool")})
                       for i in ("left", "right")]),
        ):
            with self.subTest(label=label):
                store = StateStore(self.root / (label + ".sqlite3"))
                pool = JimengAccountPoolService(
                    store_factory=lambda: store, accounts_dir=self.root / label, configured_accounts=accounts,
                )
                with patch.object(pool, "refresh_account", AsyncMock()) as refresh:
                    with self.assertRaises(JimengAccountPoolError) as failure:
                        await pool.initialize()
                    refresh.assert_not_awaited()
                self.assertNotIn(str(shared), str(failure.exception))
                self.assertFalse(store.list_jimeng_accounts())
                self.assertFalse(shared.exists())

    async def test_environment_account_cannot_silently_adopt_an_admin_profile(self):
        existing = self.service.create_account(display_name="old", region="cn", actor="admin@example.test")
        configured = GenerationAccount(id="added", env={"HOME": existing["homeDir"]})
        pool = JimengAccountPoolService(
            store_factory=lambda: self.store, accounts_dir=self.service.accounts_dir, configured_accounts=[configured],
        )
        with patch.object(pool, "refresh_account", AsyncMock()) as refresh:
            with self.assertRaises(JimengAccountPoolError):
                await pool.initialize()
            refresh.assert_not_awaited()
        self.assertEqual(self.store.list_jimeng_accounts(), [existing])

    async def test_implicit_primary_account_reuses_authenticated_cli_home(self):
        runtime_home = self.root / "runtime-home"
        token_pool = runtime_home / ".jimeng" / "token-pool.json"
        primary = GenerationAccount(id="primary")
        service = JimengAccountPoolService(
            store_factory=lambda: self.store,
            accounts_dir=self.root / "accounts",
            configured_accounts=[primary],
            login_headless=True,
            login_timeout_seconds=60,
        )

        with patch.dict(
            os.environ,
            {
                "HOME": str(runtime_home),
                "TOKEN_POOL_FILE": str(token_pool),
            },
            clear=False,
        ):
            home_dir, pool_file = service._configured_paths(
                primary,
                configured_count=1,
            )

        self.assertEqual(home_dir, runtime_home.resolve())
        self.assertEqual(pool_file, token_pool.resolve())

        self.store.create_jimeng_account(
            {
                "id": "primary",
                "displayName": "主账号",
                "homeDir": str(self.root / "stale-isolated-home"),
                "tokenPoolFile": str(token_pool),
                "source": "environment",
            }
        )
        with (
            patch.dict(
                os.environ,
                {
                    "HOME": str(runtime_home),
                    "TOKEN_POOL_FILE": str(token_pool),
                },
                clear=False,
            ),
            patch.object(
                service,
                "refresh_account",
                new=AsyncMock(side_effect=lambda account_id, **_: service.store.get_jimeng_account(account_id)),
            ),
        ):
            await service.initialize()

        migrated = self.store.get_jimeng_account("primary")
        self.assertEqual(migrated["homeDir"], str(runtime_home.resolve()))
        runtime = service.runtime_accounts()[0]
        self.assertEqual(runtime.env["HOME"], str(runtime_home.resolve()))
        self.assertEqual(runtime.env["USERPROFILE"], str(runtime_home.resolve()))
        self.assertEqual(runtime.env["XDG_DATA_HOME"], str(runtime_home.resolve() / ".local" / "share"))
        self.assertEqual(
            runtime.env["JIMENG_BROWSER_COOKIES_FILE"],
            str((runtime_home / ".jimeng" / "browser-cookies.json").resolve()),
        )

    async def test_admin_account_becomes_available_after_pool_health_check(self):
        with patch(
            "backend.jimeng_account_pool.resolve_legacy_cli_command",
            return_value=["jimeng"],
        ):
            record = self.service.create_account(
                display_name="即梦高级账号 01",
                region="cn",
                actor="admin@example.com",
            )

        pool_result = {
            "data": {
                "summary": {
                    "total": 1,
                    "enabledCount": 1,
                    "liveCount": 1,
                    "lastHealthCheckAt": 1000,
                },
                "items": [{"enabled": True, "live": True, "credit": 2888}],
            }
        }
        with (
            patch(
                "backend.jimeng_account_pool.resolve_legacy_cli_command",
                return_value=["jimeng"],
            ),
            patch(
                "backend.jimeng_account_pool.run_cli_json",
                new=AsyncMock(return_value=pool_result),
            ) as cli,
        ):
            refreshed = await self.service.refresh_account(
                record["id"],
                actor="admin@example.com",
            )

        self.assertEqual(refreshed["loginState"], "logged_in")
        self.assertEqual(refreshed["healthState"], "healthy")
        self.assertEqual(refreshed["tokenCount"], 1)
        self.assertEqual(refreshed["totalCredit"], 2888)
        self.assertTrue(self.service.is_available(record["id"]))
        commands = [call.args[0] for call in cli.await_args_list]
        self.assertIn(["jimeng", "models", "refresh", "--json"], commands)
        for call in cli.await_args_list:
            self.assertEqual(
                call.kwargs["env_overrides"]["TOKEN_POOL_FILE"],
                record["tokenPoolFile"],
            )

        disabled = self.service.set_enabled(
            record["id"],
            enabled=False,
            actor="admin@example.com",
        )
        self.assertFalse(disabled["enabled"])
        self.assertFalse(self.service.is_available(record["id"]))
        self.assertGreaterEqual(len(self.store.list_jimeng_account_events(account_id=record["id"])), 3)

    async def test_login_runs_python_helper_directly_then_registers_session(self):
        with patch(
            "backend.jimeng_account_pool.resolve_legacy_cli_command",
            return_value=["jimeng"],
        ):
            record = self.service.create_account(
                display_name="即梦高级账号 02",
                region="cn",
                actor="admin@example.com",
            )

        process = MagicMock()
        process.returncode = 0
        process.communicate = AsyncMock(return_value=(b"sessionid: secret-login-token\n", b""))
        pool_result = {
            "data": {
                "summary": {"total": 1, "enabledCount": 1, "liveCount": 1},
                "items": [{"enabled": True, "live": True}],
            }
        }
        cli = AsyncMock(
            side_effect=[
                {"data": {"added": True}},
                pool_result,
                {"data": [{"videoModels": 7}]},
            ]
        )
        create_process = AsyncMock(return_value=process)

        with (
            patch(
                "backend.jimeng_account_pool.resolve_legacy_cli_command",
                return_value=["jimeng"],
            ),
            patch("backend.novel_provider.novel_cli_available", return_value=False),
            patch(
                "backend.jimeng_account_pool.asyncio.create_subprocess_exec",
                new=create_process,
            ),
            patch("backend.jimeng_account_pool.run_cli_json", new=cli),
        ):
            await self.service._run_login(record, actor="admin@example.com")

        helper_command = create_process.await_args.args
        self.assertEqual(helper_command[0], sys.executable)
        self.assertTrue(str(helper_command[1]).endswith("jimeng_login.py"))
        self.assertIn("--headless", helper_command)

        registration_command = cli.await_args_list[0].args[0]
        self.assertEqual(registration_command[:2], ["jimeng", "login"])
        self.assertEqual(
            registration_command[registration_command.index("--sessionid") + 1],
            "secret-login-token",
        )
        self.assertEqual(
            cli.await_args_list[2].args[0],
            ["jimeng", "models", "refresh", "--json"],
        )
        refreshed = self.store.get_jimeng_account(record["id"])
        self.assertEqual(refreshed["loginState"], "logged_in")
        self.assertEqual(refreshed["healthState"], "healthy")
        self.assertIsNone(refreshed["lastError"])
        self.assertIsNotNone(refreshed["lastLoginAt"])

    async def test_login_helper_failure_preserves_real_error(self):
        with patch(
            "backend.jimeng_account_pool.resolve_legacy_cli_command",
            return_value=["jimeng"],
        ):
            record = self.service.create_account(
                display_name="即梦高级账号 03",
                region="cn",
                actor="admin@example.com",
            )

        process = MagicMock()
        process.returncode = 2
        process.communicate = AsyncMock(
            return_value=(b"", b"Chrome or Chromium was not found\n")
        )
        with patch(
            "backend.jimeng_account_pool.asyncio.create_subprocess_exec",
            new=AsyncMock(return_value=process),
        ):
            await self.service._run_login(record, actor="admin@example.com")

        failed = self.store.get_jimeng_account(record["id"])
        self.assertEqual(failed["loginState"], "login_failed")
        self.assertEqual(failed["lastError"], "Chrome or Chromium was not found")

    async def test_refresh_reports_dual_states_and_detects_expired_official_login(self):
        """A legacy token pool must not masquerade as an official OAuth login,
        and a locally-present but server-rejected token must show as expired."""
        record = self.service.create_account(
            display_name="双状态账号",
            region="cn",
            actor="admin@example.com",
        )
        token_file = (
            Path(record["homeDir"])
            / ".local" / "share" / "dreamina" / "byted_cli_user_token.json"
        )
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text('{"access_token": "stale-token"}', encoding="utf-8")

        pool_result = {
            "data": {
                "summary": {"total": 1, "enabledCount": 1, "liveCount": 1},
                "items": [{"enabled": True, "live": True, "credit": 500}],
            }
        }

        async def fake_cli(command, **_kwargs):
            if "user_credit" in command:
                raise JimengCliOfficialLoginRequired("未检测到有效登录态")
            if "pool" in command:
                return pool_result
            return {"data": {}}

        with (
            patch(
                "backend.jimeng_account_pool.resolve_legacy_cli_command",
                return_value=["jimeng"],
            ),
            patch(
                "backend.jimeng_account_pool.resolve_dreamina_command",
                return_value=["dreamina"],
            ),
            patch(
                "backend.jimeng_account_pool.run_cli_json",
                new=AsyncMock(side_effect=fake_cli),
            ),
        ):
            refreshed = await self.service.refresh_account(
                record["id"], actor="admin@example.com"
            )

        self.assertEqual(refreshed["loginState"], "logged_in")
        self.assertEqual(refreshed["officialLoginState"], "expired")
        self.assertEqual(refreshed["healthState"], "healthy")

        # Legacy-only login serves legacy-compatible (video) tasks but must
        # never satisfy an official-CLI-only (image) task.
        self.assertTrue(self.service.is_available(record["id"]))
        self.assertTrue(self.service.can_run_task(record["id"], requires_official=False))
        self.assertFalse(self.service.can_run_task(record["id"], requires_official=True))
        self.assertTrue(self.service.has_account_for_task(requires_official=False))
        self.assertFalse(self.service.has_account_for_task(requires_official=True))

        # Once the admin completes official OAuth, the same account can run
        # image tasks without any reconfiguration.
        self.store.update_jimeng_account(record["id"], {"officialLoginState": "logged_in"})
        self.assertTrue(self.service.can_run_task(record["id"], requires_official=True))
        self.assertTrue(self.service.has_account_for_task(requires_official=True))

    async def test_running_login_can_be_restarted(self):
        with patch(
            "backend.jimeng_account_pool.resolve_legacy_cli_command",
            return_value=["jimeng"],
        ):
            record = self.service.create_account(
                display_name="即梦高级账号 04",
                region="cn",
                actor="admin@example.com",
            )

        starts = 0
        started = asyncio.Event()

        async def hold_login(_record, *, actor):
            nonlocal starts
            starts += 1
            started.set()
            await asyncio.Event().wait()

        with patch.object(self.service, "_run_login", new=hold_login):
            await self.service.start_login(record["id"], actor="admin@example.com")
            await started.wait()
            first_task = self.service._login_tasks[record["id"]]
            started.clear()

            await self.service.start_login(
                record["id"],
                actor="admin@example.com",
                restart=True,
            )
            await started.wait()
            second_task = self.service._login_tasks[record["id"]]

        self.assertTrue(first_task.cancelled())
        self.assertIsNot(first_task, second_task)
        self.assertFalse(second_task.done())
        self.assertEqual(starts, 2)


class JimengOfficialLoginFlowTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = StateStore(self.root / "state.sqlite3")
        self.service = JimengAccountPoolService(
            store_factory=lambda: self.store,
            accounts_dir=self.root / "accounts",
            configured_accounts=[],
            login_headless=True,
            login_timeout_seconds=60,
        )
        script = self.root / "mock_dreamina.py"
        script.write_text(MOCK_DREAMINA_SCRIPT, encoding="utf-8")
        self.mock_cli = [sys.executable, str(script)]
        self.cli_patches = [
            patch(
                "backend.jimeng_account_pool.resolve_dreamina_command",
                return_value=self.mock_cli,
            ),
            patch(
                "backend.jimeng_account_pool.resolve_legacy_cli_command",
                return_value=None,
            ),
        ]
        for active in self.cli_patches:
            active.start()
        self.record = self.service.create_account(
            display_name="官方账号",
            region="cn",
            actor="admin@example.com",
        )
        self.home_dir = Path(self.record["homeDir"])
        self.token_file = (
            self.home_dir / ".local" / "share" / "dreamina" / "byted_cli_user_token.json"
        )

    async def asyncTearDown(self):
        await self.service.stop()
        for active in reversed(self.cli_patches):
            active.stop()
        self.temp_dir.cleanup()

    async def test_device_flow_completes_and_persists_login_in_account_home(self):
        started = await self.service.start_official_login(
            self.record["id"], actor="admin@example.com"
        )
        self.assertEqual(started["officialLoginState"], "authorizing")

        # The admin UI gets the public device-flow material, but the secret
        # device_code must never appear in the session or the pool snapshot.
        session = self.service.official_login_session(self.record["id"])
        self.assertEqual(session["verificationUri"], "https://www.capcut.com/activate")
        self.assertEqual(session["userCode"], "MOCK-1234")
        serialized_session = json.dumps(session)
        self.assertNotIn("mock-device-secret", serialized_session)
        snapshot = self.service.snapshot(
            {"accounts": [], "availableConcurrency": 0, "active": 0, "queued": 0}
        )
        self.assertNotIn("mock-device-secret", json.dumps(snapshot, default=str))
        self.assertFalse(
            self.service.is_available(self.record["id"], require_official=True)
        )

        # Simulate the admin approving the authorization in their browser.
        (self.home_dir / "approve.flag").write_text("ok", encoding="utf-8")
        poll_task = self.service._official_login_tasks[self.record["id"]]
        await asyncio.wait_for(poll_task, timeout=30)

        refreshed = self.store.get_jimeng_account(self.record["id"])
        self.assertEqual(refreshed["officialLoginState"], "logged_in")
        self.assertIsNone(refreshed["lastError"])
        self.assertEqual(refreshed["officialCredit"], 4321)
        self.assertTrue(
            self.service.is_available(self.record["id"], require_official=True)
        )
        token_data = json.loads(self.token_file.read_text(encoding="utf-8"))
        self.assertEqual(token_data["access_token"], "mock-access-token")
        event_types = [
            event["eventType"]
            for event in self.store.list_jimeng_account_events(account_id=self.record["id"])
        ]
        self.assertIn("official_login_started", event_types)
        self.assertIn("official_login_succeeded", event_types)

    async def test_denied_authorization_fails_terminally_and_redacts_device_code(self):
        (self.home_dir / "deny.flag").write_text("no", encoding="utf-8")

        await self.service.start_official_login(
            self.record["id"], actor="admin@example.com"
        )
        poll_task = self.service._official_login_tasks[self.record["id"]]
        await asyncio.wait_for(poll_task, timeout=30)

        failed = self.store.get_jimeng_account(self.record["id"])
        self.assertEqual(failed["officialLoginState"], "not_logged_in")
        self.assertIn("官方 CLI 授权失败", failed["lastError"])
        self.assertNotIn("mock-device-secret", failed["lastError"])
        self.assertFalse(
            self.service.is_available(self.record["id"], require_official=True)
        )

    async def test_still_valid_local_login_is_reused_without_new_device_flow(self):
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        self.token_file.write_text('{"access_token": "existing-token"}', encoding="utf-8")

        result = await self.service.start_official_login(
            self.record["id"], actor="admin@example.com"
        )

        self.assertEqual(result["officialLoginState"], "logged_in")
        self.assertFalse(self.service.official_login_running(self.record["id"]))
        self.assertTrue(
            self.service.is_available(self.record["id"], require_official=True)
        )


class DynamicGenerationSchedulerTest(unittest.IsolatedAsyncioTestCase):
    async def test_unavailable_account_waits_then_resumes_and_new_account_registers(self):
        available = {"account-a": False, "account-b": True}
        executed: list[str] = []

        async def executor(task, account):
            executed.append(f"{account.id}:{task.scene_id}")

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="account-a")],
            executor=executor,
            max_pending=10,
            availability_predicate=lambda account: available.get(account.id, False),
        )
        try:
            await scheduler.submit_many([GenerationTask(run_id="run-1", scene_id="scene-1")])
            await asyncio.sleep(0.08)
            self.assertEqual(executed, [])
            self.assertEqual(scheduler.snapshot()["availableConcurrency"], 0)

            available["account-a"] = True
            await scheduler.wait_idle(timeout=3)
            self.assertEqual(executed, ["account-a:scene-1"])

            self.assertTrue(scheduler.register_account(GenerationAccount(id="account-b")))
            snapshot = scheduler.snapshot()
            self.assertEqual(snapshot["accountCount"], 2)
            self.assertEqual(snapshot["availableConcurrency"], 2)
        finally:
            await scheduler.stop()

    async def test_official_only_task_waits_for_officially_authorized_account(self):
        executed: list[tuple[str, str]] = []
        official_ready = {"account-a": False}

        async def executor(task, account):
            executed.append((account.id, task.scene_id))

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="account-a")],
            executor=executor,
            max_pending=10,
            task_availability_predicate=lambda task, account: (
                not task.requires_official or official_ready.get(account.id, False)
            ),
        )
        try:
            await scheduler.submit_many(
                [GenerationTask(run_id="run-1", scene_id="image-1", requires_official=True)]
            )
            await asyncio.sleep(0.2)
            # The only account holds a legacy-only login: the official-CLI
            # image task must wait instead of failing on that account.
            self.assertEqual(executed, [])

            official_ready["account-a"] = True
            await scheduler.wait_idle(timeout=5)
            self.assertEqual(executed, [("account-a", "image-1")])
        finally:
            await scheduler.stop()


if __name__ == "__main__":
    unittest.main()

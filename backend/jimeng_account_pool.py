from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

try:
    from .generation_scheduler import GenerationAccount
    from .jimeng_cli import (
        JimengCliError,
        build_process_env,
        resolve_legacy_cli_command,
        run_cli_json,
    )
    from .state_store import IdempotencyConflictError, RecordNotFoundError, StateStore
except ImportError:
    from generation_scheduler import GenerationAccount
    from jimeng_cli import (
        JimengCliError,
        build_process_env,
        resolve_legacy_cli_command,
        run_cli_json,
    )
    from state_store import IdempotencyConflictError, RecordNotFoundError, StateStore


class JimengAccountPoolError(RuntimeError):
    pass


class JimengLoginAlreadyRunning(JimengAccountPoolError):
    pass


def _safe_directory_name(account_id: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", account_id).strip(".-")[:48]
    return normalized or f"account-{secrets.token_hex(4)}"


def _find_numeric_credit(value: Any) -> Optional[int]:
    if isinstance(value, dict):
        for key in ("totalCredit", "total_credit", "credit", "points", "balance"):
            candidate = value.get(key)
            if isinstance(candidate, (int, float)):
                return int(candidate)
        for nested in value.values():
            found = _find_numeric_credit(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        credits = [credit for item in value if (credit := _find_numeric_credit(item)) is not None]
        return sum(credits) if credits else None
    return None


class JimengAccountPoolService:
    def __init__(
        self,
        *,
        store_factory: Callable[[], StateStore],
        accounts_dir: Path,
        configured_accounts: Iterable[GenerationAccount],
        login_headless: bool = False,
        login_timeout_seconds: int = 300,
    ) -> None:
        self.store_factory = store_factory
        self.accounts_dir = accounts_dir.expanduser().resolve()
        self.accounts_dir.mkdir(parents=True, exist_ok=True)
        self.configured_accounts = {account.id: account for account in configured_accounts}
        self.login_headless = bool(login_headless)
        self.login_timeout_seconds = max(60, int(login_timeout_seconds))
        self._runtime_accounts: dict[str, GenerationAccount] = dict(self.configured_accounts)
        self._login_tasks: dict[str, asyncio.Task] = {}
        self._login_processes: dict[str, asyncio.subprocess.Process] = {}
        self._login_started_at: dict[str, float] = {}
        self._account_locks: dict[str, asyncio.Lock] = {}

    @property
    def store(self) -> StateStore:
        return self.store_factory()

    def _paths_for(self, account_id: str) -> tuple[Path, Path]:
        home_dir = (self.accounts_dir / _safe_directory_name(account_id)).resolve()
        home_dir.relative_to(self.accounts_dir)
        return home_dir, home_dir / ".jimeng" / "token-pool.json"

    def _append_event(
        self,
        account_id: str,
        event_type: str,
        message: str,
        *,
        actor: Optional[str] = None,
    ) -> None:
        self.store.append_jimeng_account_event(
            {
                "id": f"jimeng-event-{secrets.token_hex(10)}",
                "accountId": account_id,
                "eventType": event_type,
                "actor": actor,
                "message": message,
                "createdAt": time.time(),
            }
        )

    def _configured_paths(
        self,
        account: GenerationAccount,
        *,
        configured_count: int,
    ) -> tuple[Path, Path]:
        isolated_home, isolated_pool = self._paths_for(account.id)
        configured_home = account.env.get("HOME", "").strip()
        configured_pool = account.env.get("TOKEN_POOL_FILE", "").strip()
        if configured_home:
            home_dir = Path(configured_home).expanduser().resolve()
        elif configured_count == 1 and account.id == "primary":
            # The implicit primary account must use the same HOME as the
            # already-authenticated official CLI. Pointing it at the isolated
            # admin-login directory makes generation/result recovery report
            # that no valid login session exists even when TOKEN_POOL_FILE is
            # configured correctly.
            home_dir = Path(os.getenv("HOME", str(isolated_home))).expanduser().resolve()
        else:
            home_dir = isolated_home
        if configured_pool:
            pool_file = Path(configured_pool).expanduser().resolve()
        elif configured_count == 1 and account.id == "primary":
            pool_file = Path(
                os.getenv("TOKEN_POOL_FILE", str(Path.home() / ".jimeng" / "token-pool.json"))
            ).expanduser().resolve()
        else:
            pool_file = isolated_pool
        return home_dir, pool_file

    def runtime_account(self, record: dict[str, Any]) -> GenerationAccount:
        configured = self.configured_accounts.get(record["id"])
        home_dir = Path(record["homeDir"]).expanduser().resolve()
        token_pool_file = Path(record["tokenPoolFile"]).expanduser().resolve()
        env = dict(configured.env) if configured else {}
        env.update(
            {
                "HOME": str(home_dir),
                "XDG_CONFIG_HOME": str(home_dir / ".config"),
                "TOKEN_POOL_FILE": str(token_pool_file),
                "JIMENG_BROWSER_COOKIES_FILE": str(
                    home_dir / ".jimeng" / "browser-cookies.json"
                ),
            }
        )
        command = configured.command if configured else tuple(resolve_legacy_cli_command() or ())
        account = GenerationAccount(
            id=record["id"],
            backend=configured.backend if configured else record.get("backend", "legacy"),
            max_concurrency=int(record.get("maxConcurrency") or 1),
            command=tuple(command),
            env=env,
        )
        self._runtime_accounts[account.id] = account
        return account

    def runtime_accounts(self) -> list[GenerationAccount]:
        return list(self._runtime_accounts.values())

    async def initialize(self) -> list[GenerationAccount]:
        configured = list(self.configured_accounts.values())
        for account in configured:
            home_dir, pool_file = self._configured_paths(account, configured_count=len(configured))
            home_dir.mkdir(parents=True, exist_ok=True)
            pool_file.parent.mkdir(parents=True, exist_ok=True)
            record = self.store.ensure_jimeng_account(
                {
                    "id": account.id,
                    "displayName": "主账号" if account.id == "primary" else account.id,
                    "enabled": True,
                    "loginState": "not_logged_in",
                    "healthState": "offline",
                    "region": account.env.get("JIMENG_REGION", "cn"),
                    "backend": account.backend,
                    "maxConcurrency": account.max_concurrency,
                    "tokenPoolFile": str(pool_file),
                    "homeDir": str(home_dir),
                    "source": "environment",
                }
            )
            expected_paths = {
                "homeDir": str(home_dir),
                "tokenPoolFile": str(pool_file),
            }
            if any(record.get(key) != value for key, value in expected_paths.items()):
                record = self.store.update_jimeng_account(
                    account.id,
                    expected_paths,
                )
            self.runtime_account(record)

        records = self.store.list_jimeng_accounts()
        for record in records:
            self.runtime_account(record)
        await asyncio.gather(
            *(
                self.refresh_account(record["id"], record_event=False, fetch_credit=False)
                for record in records
            ),
            return_exceptions=True,
        )
        return self.runtime_accounts()

    def create_account(
        self,
        *,
        display_name: str,
        region: str,
        actor: str,
    ) -> dict[str, Any]:
        account_id = f"jimeng-{secrets.token_hex(4)}"
        home_dir, pool_file = self._paths_for(account_id)
        home_dir.mkdir(parents=True, exist_ok=True)
        pool_file.parent.mkdir(parents=True, exist_ok=True)
        record = self.store.create_jimeng_account(
            {
                "id": account_id,
                "displayName": display_name,
                "enabled": True,
                "loginState": "not_logged_in",
                "healthState": "offline",
                "region": region,
                "backend": "legacy",
                "maxConcurrency": 1,
                "tokenPoolFile": str(pool_file),
                "homeDir": str(home_dir),
                "source": "admin",
            }
        )
        self.runtime_account(record)
        self._append_event(account_id, "created", "管理员创建了账号栏位", actor=actor)
        return record

    def get_account(self, account_id: str) -> dict[str, Any]:
        return self.store.get_jimeng_account(account_id)

    def set_enabled(self, account_id: str, *, enabled: bool, actor: str) -> dict[str, Any]:
        record = self.store.update_jimeng_account(account_id, {"enabled": bool(enabled)})
        self._append_event(
            account_id,
            "enabled" if enabled else "disabled",
            "账号已启用并允许接收新任务" if enabled else "账号已停用，不再接收新任务",
            actor=actor,
        )
        return record

    def is_available(self, account_id: str, *, allow_mock: bool = False) -> bool:
        try:
            record = self.store.get_jimeng_account(account_id)
        except RecordNotFoundError:
            return True
        if not record["enabled"]:
            return False
        if allow_mock:
            return True
        return (
            record["loginState"] == "logged_in"
            and record["healthState"] in {"healthy", "checking"}
            and not self.login_running(account_id)
        )

    def login_running(self, account_id: str) -> bool:
        task = self._login_tasks.get(account_id)
        return bool(task and not task.done())

    def _login_command(self) -> list[str]:
        command = resolve_legacy_cli_command()
        if not command:
            raise JimengAccountPoolError("未找到内置即梦 CLI，无法启动扫码登录")
        return command

    @staticmethod
    def _allocate_debug_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            return int(listener.getsockname()[1])

    @staticmethod
    def _sanitize_process_error(stdout: bytes, stderr: bytes) -> str:
        text = (stderr or stdout).decode("utf-8", errors="replace").strip()
        text = re.sub(r"sessionid:\s*\S+", "sessionid: [redacted]", text, flags=re.IGNORECASE)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return (lines[-1] if lines else "即梦 CLI 登录失败")[:400]

    @staticmethod
    def _session_id_from_output(stdout: bytes) -> Optional[str]:
        text = stdout.decode("utf-8", errors="replace")
        matched = re.search(r"sessionid:\s*(\S+)", text, flags=re.IGNORECASE)
        return matched.group(1).strip() if matched else None

    @staticmethod
    def _redact_login_error(error: Exception, session_id: Optional[str]) -> str:
        message = str(error)
        if session_id:
            message = message.replace(session_id, "[redacted]")
        message = re.sub(
            r"sessionid:\s*\S+",
            "sessionid: [redacted]",
            message,
            flags=re.IGNORECASE,
        )
        return (message.strip() or "即梦 CLI 登录失败")[:400]

    def _forget_login_task(self, account_id: str, task: asyncio.Task) -> None:
        if self._login_tasks.get(account_id) is task:
            self._login_tasks.pop(account_id, None)

    async def start_login(
        self,
        account_id: str,
        *,
        actor: str,
        restart: bool = False,
    ) -> dict[str, Any]:
        lock = self._account_locks.setdefault(account_id, asyncio.Lock())
        async with lock:
            record = self.store.get_jimeng_account(account_id)
            if self.login_running(account_id):
                if not restart:
                    raise JimengLoginAlreadyRunning("该账号的登录程序已经在运行")
                running_task = self._login_tasks.get(account_id)
                if running_task:
                    running_task.cancel()
                    await asyncio.gather(running_task, return_exceptions=True)
            (Path(record["homeDir"]).expanduser().resolve() / "login-qr.png").unlink(missing_ok=True)
            self.store.update_jimeng_account(
                account_id,
                {
                    "loginState": "logging_in",
                    "healthState": "checking",
                    "lastError": None,
                },
            )
            self._append_event(
                account_id,
                "login_restarted" if restart else "login_started",
                "已重新启动 CLI 扫码登录" if restart else "已启动 CLI 扫码登录",
                actor=actor,
            )
            self._login_started_at[account_id] = time.time()
            task = asyncio.create_task(
                self._run_login(record, actor=actor),
                name=f"jimeng-login-{account_id}",
            )
            self._login_tasks[account_id] = task
            task.add_done_callback(
                lambda finished, current_id=account_id: self._forget_login_task(current_id, finished)
            )
            return self.store.get_jimeng_account(account_id)

    async def _run_login(self, record: dict[str, Any], *, actor: str) -> None:
        account_id = record["id"]
        home_dir = Path(record["homeDir"]).expanduser().resolve()
        screenshot_file = home_dir / "login-qr.png"
        helper_source = Path(__file__).resolve().parent / "jimeng_login.py"
        helper_target = home_dir / "jimeng_login.py"
        process: Optional[asyncio.subprocess.Process] = None
        session_id: Optional[str] = None
        try:
            home_dir.mkdir(parents=True, exist_ok=True)
            (home_dir / ".config").mkdir(parents=True, exist_ok=True)
            Path(record["tokenPoolFile"]).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(helper_source, helper_target)
            screenshot_file.unlink(missing_ok=True)
            runtime = self.runtime_account(record)
            env = {
                **runtime.env,
                "JIMENG_LOGIN_PROFILE_DIR": str(home_dir / "chrome-profile"),
                "JIMENG_LOGIN_SCREENSHOT_FILE": str(screenshot_file),
                "JIMENG_LOGIN_TIMEOUT_SECONDS": str(self.login_timeout_seconds),
                "JIMENG_BROWSER_COOKIES_FILE": runtime.env[
                    "JIMENG_BROWSER_COOKIES_FILE"
                ],
            }
            # jimeng-cli 0.3.x attempts to discover the helper with a POSIX
            # `which` command. On Windows that can resolve to the literal
            # string "''"; the CLI then swallows the Python failure and exits
            # with status 0. Run the bundled helper ourselves so the login
            # task stays alive until a QR scan succeeds or a real error occurs.
            command = [
                sys.executable,
                str(helper_target),
                "--debug-port",
                str(self._allocate_debug_port()),
            ]
            if self.login_headless:
                command.append("--headless")
            creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=str(home_dir),
                env=build_process_env(env),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creation_flags,
            )
            self._login_processes[account_id] = process
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self.login_timeout_seconds + 45,
                )
            except asyncio.TimeoutError as exc:
                process.kill()
                await process.communicate()
                raise JimengAccountPoolError("扫码登录已超时，请重新发起登录") from exc
            if process.returncode != 0:
                raise JimengAccountPoolError(self._sanitize_process_error(stdout, stderr))

            session_id = self._session_id_from_output(stdout)
            if not session_id:
                raise JimengAccountPoolError(
                    "扫码程序已结束，但没有返回有效登录凭证，请重新发起登录"
                )

            # Let the CLI own token-pool persistence and its region metadata.
            # The raw credential only lives in this coroutine and is redacted
            # from every stored error path below.
            await run_cli_json(
                [
                    *self._login_command(),
                    "login",
                    "--sessionid",
                    session_id,
                    "--region",
                    record["region"],
                    "--json",
                ],
                timeout_seconds=90,
                env_overrides=runtime.env,
            )
            refreshed = await self.refresh_account(
                account_id,
                record_event=False,
                allow_during_login=True,
                fetch_credit=False,
            )
            if refreshed["loginState"] != "logged_in":
                raise JimengAccountPoolError("扫码流程已结束，但没有检测到有效登录态")
            self.store.update_jimeng_account(
                account_id,
                {"lastLoginAt": time.time(), "lastError": None},
            )
            self._append_event(account_id, "login_succeeded", "扫码成功，账号已进入号池", actor=actor)
        except asyncio.CancelledError:
            if process and process.returncode is None:
                process.kill()
                await process.communicate()
            raise
        except Exception as exc:
            error_message = self._redact_login_error(exc, session_id)
            self.store.update_jimeng_account(
                account_id,
                {
                    "loginState": "login_failed",
                    "healthState": "unhealthy",
                    "lastError": error_message,
                    "lastHealthAt": time.time(),
                },
            )
            self._append_event(
                account_id,
                "login_failed",
                f"登录失败：{error_message[:300]}",
                actor=actor,
            )
        finally:
            self._login_processes.pop(account_id, None)
            self._login_started_at.pop(account_id, None)

    async def refresh_account(
        self,
        account_id: str,
        *,
        actor: Optional[str] = None,
        record_event: bool = True,
        allow_during_login: bool = False,
        fetch_credit: bool = True,
    ) -> dict[str, Any]:
        record = self.store.get_jimeng_account(account_id)
        if self.login_running(account_id) and not allow_during_login:
            return record
        self.store.update_jimeng_account(account_id, {"healthState": "checking"})
        runtime = self.runtime_account(record)
        command = list(runtime.command) or self._login_command()
        try:
            result = await run_cli_json(
                [*command, "token", "pool", "--json"],
                timeout_seconds=30,
                env_overrides=runtime.env,
            )
            data = result.get("data", result) if isinstance(result, dict) else {}
            summary = data.get("summary", {}) if isinstance(data, dict) else {}
            items = data.get("items", []) if isinstance(data, dict) else []
            token_count = int(summary.get("total") or (len(items) if isinstance(items, list) else 0))
            enabled_count = int(summary.get("enabledCount") or 0)
            live_count = int(summary.get("liveCount") or 0)
            if token_count > 0 and enabled_count == 0 and isinstance(items, list):
                enabled_count = len([item for item in items if item.get("enabled", True)])
            logged_in = token_count > 0 and enabled_count > 0
            healthy = logged_in and (live_count > 0 or not summary.get("lastHealthCheckAt"))
            total_credit = _find_numeric_credit(items)
            if total_credit is None:
                total_credit = record.get("totalCredit")
            if logged_in:
                try:
                    await run_cli_json(
                        [*command, "models", "refresh", "--json"],
                        timeout_seconds=60,
                        env_overrides=runtime.env,
                    )
                except JimengCliError:
                    # Keep a valid login available during a temporary config
                    # outage. Generation performs the same bounded refresh
                    # before retrying a cache-miss rejection.
                    pass
            if logged_in and fetch_credit:
                try:
                    points_result = await run_cli_json(
                        [*command, "token", "points", "--json"],
                        timeout_seconds=60,
                        env_overrides=runtime.env,
                    )
                    refreshed_credit = _find_numeric_credit(points_result)
                    if refreshed_credit is not None:
                        total_credit = refreshed_credit
                except JimengCliError:
                    # The local token-pool state remains useful during a brief
                    # upstream points outage; task execution has its own retry
                    # and circuit-breaker path.
                    pass
            updates = {
                "loginState": "logged_in" if logged_in else "not_logged_in",
                "healthState": "healthy" if healthy else "unhealthy" if token_count else "offline",
                "tokenCount": token_count,
                "totalCredit": total_credit,
                "lastError": None if logged_in else "未检测到可用登录令牌",
                "lastHealthAt": time.time(),
            }
            refreshed = self.store.update_jimeng_account(account_id, updates)
            if record_event and actor:
                self._append_event(account_id, "health_checked", "已完成登录态健康检查", actor=actor)
            return refreshed
        except (JimengCliError, JimengAccountPoolError, OSError, ValueError) as exc:
            refreshed = self.store.update_jimeng_account(
                account_id,
                {
                    "healthState": "unhealthy",
                    "lastError": str(exc)[:400],
                    "lastHealthAt": time.time(),
                },
            )
            if record_event and actor:
                self._append_event(account_id, "health_failed", f"健康检查失败：{str(exc)[:300]}", actor=actor)
            return refreshed

    def login_qr_path(self, account_id: str) -> Optional[Path]:
        record = self.store.get_jimeng_account(account_id)
        path = (Path(record["homeDir"]).expanduser().resolve() / "login-qr.png").resolve()
        return path if path.is_file() else None

    def snapshot(self, scheduler_snapshot: dict[str, Any]) -> dict[str, Any]:
        runtime_by_id = {
            item["id"]: item for item in scheduler_snapshot.get("accounts", [])
        }
        leases = self.store.list_jimeng_account_leases()
        lease_counts: dict[str, int] = {}
        for lease in leases:
            lease_counts[lease["accountId"]] = lease_counts.get(lease["accountId"], 0) + 1
        accounts: list[dict[str, Any]] = []
        for record in self.store.list_jimeng_accounts():
            runtime = runtime_by_id.get(record["id"], {})
            active = max(int(runtime.get("active") or 0), lease_counts.get(record["id"], 0))
            available = self.is_available(record["id"])
            account = {
                **record,
                "available": available,
                "dispatchState": (
                    "disabled"
                    if not record["enabled"]
                    else "logging_in"
                    if self.login_running(record["id"])
                    else "busy"
                    if active > 0
                    else "idle"
                    if available
                    else "offline"
                ),
                "active": active,
                "completed": int(runtime.get("completed") or 0),
                "failed": int(runtime.get("failed") or 0),
                "consecutiveFailures": int(runtime.get("consecutiveFailures") or 0),
                "cooldownSeconds": float(runtime.get("cooldownSeconds") or 0),
                "login": {
                    "running": self.login_running(record["id"]),
                    "startedAt": self._login_started_at.get(record["id"]),
                    "qrAvailable": self.login_qr_path(record["id"]) is not None,
                },
            }
            accounts.append(account)
        summary = {
            "total": len(accounts),
            "enabled": len([account for account in accounts if account["enabled"]]),
            "available": len([account for account in accounts if account["available"]]),
            "busy": len([account for account in accounts if account["active"] > 0]),
            "loggingIn": len([account for account in accounts if account["login"]["running"]]),
            "offline": len([
                account for account in accounts
                if account["enabled"] and not account["available"] and not account["login"]["running"]
            ]),
            "totalConcurrency": sum(int(account["maxConcurrency"]) for account in accounts if account["enabled"]),
            "availableConcurrency": scheduler_snapshot.get("availableConcurrency", 0),
            "active": scheduler_snapshot.get("active", 0),
            "queued": scheduler_snapshot.get("queued", 0),
        }
        return {"summary": summary, "accounts": accounts, "events": self.store.list_jimeng_account_events(limit=30)}

    async def stop(self) -> None:
        for task in list(self._login_tasks.values()):
            task.cancel()
        if self._login_tasks:
            await asyncio.gather(*self._login_tasks.values(), return_exceptions=True)
        self._login_tasks.clear()
        self._login_processes.clear()
        self._login_started_at.clear()


__all__ = [
    "IdempotencyConflictError",
    "JimengAccountPoolError",
    "JimengAccountPoolService",
    "JimengLoginAlreadyRunning",
    "RecordNotFoundError",
]

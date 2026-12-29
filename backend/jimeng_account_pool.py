from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

try:
    from .generation_scheduler import GenerationAccount
    from .jimeng_cli import (
        JimengCliError,
        JimengCliOfficialLoginRequired,
        build_process_env,
        official_login_state,
        resolve_dreamina_command,
        resolve_legacy_cli_command,
        run_cli_json,
    )
    from .state_store import IdempotencyConflictError, RecordNotFoundError, StateStore
    from . import novel_provider, provider_health
except ImportError:
    from generation_scheduler import GenerationAccount
    from jimeng_cli import (
        JimengCliError,
        JimengCliOfficialLoginRequired,
        build_process_env,
        official_login_state,
        resolve_dreamina_command,
        resolve_legacy_cli_command,
        run_cli_json,
    )
    from state_store import IdempotencyConflictError, RecordNotFoundError, StateStore
    import novel_provider
    import provider_health


logger = logging.getLogger(__name__)
AccountAuthorization = Callable[[StateStore, sqlite3.Connection], object]


class JimengAccountPoolError(RuntimeError):
    pass


class JimengLoginAlreadyRunning(JimengAccountPoolError):
    pass


class JimengAccountInUse(JimengAccountPoolError):
    """The account still has work or a login in progress."""


def _safe_directory_name(account_id: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", account_id).strip(".-")[:48]
    return normalized or f"account-{secrets.token_hex(4)}"


def _parse_rfc3339_timestamp(value: str) -> Optional[float]:
    """Epoch seconds for an RFC3339 timestamp such as the CLI's expires_at."""
    from datetime import datetime

    normalized = (value or "").strip()
    if not normalized:
        return None
    # Python 3.10 fromisoformat rejects "Z" and >6 fractional digits.
    normalized = re.sub(r"(\.\d{6})\d+", r"\1", normalized).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized).timestamp()
    except ValueError:
        return None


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
        novel_login_timeout_seconds: int = 600,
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
        self._official_login_tasks: dict[str, asyncio.Task] = {}
        # Public device-flow material only (verification_uri / user_code);
        # the device_code secret never leaves the polling coroutine.
        self._official_login_sessions: dict[str, dict[str, Any]] = {}
        # jimeng-novel web authorization: background task per account plus the
        # public link / user code shown on the admin page.
        self.novel_login_timeout_seconds = max(120, int(novel_login_timeout_seconds))
        self._novel_login_tasks: dict[str, asyncio.Task] = {}
        self._novel_login_sessions: dict[str, dict[str, Any]] = {}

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
        connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        self.store.append_jimeng_account_event(
            {
                "id": f"jimeng-event-{secrets.token_hex(10)}",
                "accountId": account_id,
                "eventType": event_type,
                "actor": actor,
                "message": message,
                "createdAt": time.time(),
            },
            connection=connection,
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
                "USERPROFILE": str(home_dir),
                "XDG_CONFIG_HOME": str(home_dir / ".config"),
                "XDG_DATA_HOME": str(home_dir / ".local" / "share"),
                "TOKEN_POOL_FILE": str(token_pool_file),
                "JIMENG_BROWSER_COOKIES_FILE": str(
                    home_dir / ".jimeng" / "browser-cookies.json"
                ),
            }
        )
        # Only an explicitly configured command sticks to the account. The
        # generation layer resolves the right binary (official dreamina or
        # legacy npm CLI) per task; pinning the legacy CLI here used to force
        # every admin-created account onto the legacy backend and broke all
        # official-CLI-only task types.
        command = tuple(configured.command) if configured else ()
        account = GenerationAccount(
            id=record["id"],
            backend=configured.backend if configured else (record.get("backend") or "auto"),
            max_concurrency=int(record.get("maxConcurrency") or 1),
            command=command,
            env=env,
        )
        self._runtime_accounts[account.id] = account
        return account

    def runtime_accounts(self) -> list[GenerationAccount]:
        return list(self._runtime_accounts.values())

    def _initialize_records(self) -> list[dict[str, Any]]:
        """Validate final profile ownership before probing or updating any slot."""
        store = self.store
        configured = self.configured_accounts
        profiles = {
            account.id: self._configured_paths(account, configured_count=len(configured))
            for account in configured.values()
        }
        with store.transaction() as connection:
            existing = store.list_jimeng_accounts(connection=connection)
            for record in existing:
                slot = record["id"]
                previous = tuple(Path(record[key]).expanduser().resolve() for key in ("homeDir", "tokenPoolFile"))
                if profiles.setdefault(slot, previous) != previous and store.jimeng_account_in_use(
                    slot, novel_provider.lane_account_id(slot), connection=connection,
                ):
                    raise JimengAccountInUse(f"账号 {slot} 仍有未结订单，请恢复原登录目录和令牌文件后再启动")
            owners: dict[Path, str] = {}
            for slot, (home, token_file) in profiles.items():
                for location in (home, token_file):
                    other = owners.setdefault(location, slot)
                    if other != slot:
                        raise JimengAccountPoolError(f"账号 {other} 和 {slot} 共用登录目录或令牌文件，请分开配置")

            for account in configured.values():
                home_dir, pool_file = profiles[account.id]
                home_dir.mkdir(parents=True, exist_ok=True)
                pool_file.parent.mkdir(parents=True, exist_ok=True)
                expected = {"homeDir": str(home_dir), "tokenPoolFile": str(pool_file)}
                record = store.ensure_jimeng_account({
                    "id": account.id,
                    "displayName": "主账号" if account.id == "primary" else account.id,
                    "enabled": True,
                    "loginState": "not_logged_in",
                    "healthState": "offline",
                    "region": account.env.get("JIMENG_REGION", "cn"),
                    "backend": account.backend,
                    "maxConcurrency": account.max_concurrency,
                    "source": "environment",
                    **expected,
                }, connection=connection)
                if any(record.get(key) != value for key, value in expected.items()):
                    store.update_jimeng_account(account.id, expected, connection=connection)

            # Migrate admin-created slots that used to pin the legacy CLI.
            for record in existing:
                if record["id"] not in configured and record.get("backend") == "legacy":
                    store.update_jimeng_account(record["id"], {"backend": "auto"}, connection=connection)
            records = store.list_jimeng_accounts(connection=connection)
            owner = novel_provider.bind_windows_login(store, records, connection)
        store.windows_novel_owner = owner
        novel_provider.reset_ready_cache()
        return records

    async def initialize(self) -> list[GenerationAccount]:
        records = self._initialize_records()
        # Preserve explicit configuration order, but drop stale in-memory
        # slots on a later startup in the same process.
        self._runtime_accounts = dict(self.configured_accounts)
        for record in records:
            self.runtime_account(record)
        # One at a time: every check starts a Node.js CLI of ~90 MB, and a burst
        # of them at startup was the highest memory use of the whole service.
        for record in records:
            try:
                await self.refresh_account(record["id"], record_event=False, fetch_credit=False)
            except Exception:
                logger.warning("Startup check of Jimeng account %s failed.", record["id"], exc_info=True)
        return self.runtime_accounts()

    @staticmethod
    def _shared_directory(store: StateStore, connection: sqlite3.Connection, account_id: str, directory: Path) -> bool:
        for other in store.list_jimeng_accounts(connection=connection):
            if other["id"] == account_id:
                continue
            for field in ("homeDir", "tokenPoolFile"):
                path = Path(other[field]).expanduser()
                if path.absolute().is_relative_to(directory) or path.resolve().is_relative_to(directory):
                    return True
        return False

    def create_account(
        self,
        *,
        display_name: str,
        region: str,
        actor: str,
        authorize: Optional[AccountAuthorization] = None,
    ) -> dict[str, Any]:
        account_id = f"jimeng-{secrets.token_hex(4)}"
        home_dir = self.accounts_dir / account_id
        pool_file = home_dir / ".jimeng" / "token-pool.json"
        store = self.store
        with store.transaction() as connection:
            if authorize:
                authorize(store, connection)
            if self._shared_directory(store, connection, account_id, home_dir):
                raise IdempotencyConflictError("账号目录已被占用，请重新创建")
            record = store.create_jimeng_account({
                "id": account_id,
                "displayName": display_name,
                "enabled": True,
                "loginState": "not_logged_in",
                "officialLoginState": "not_logged_in",
                "healthState": "offline",
                "region": region,
                "backend": "auto",
                "maxConcurrency": 1,
                "tokenPoolFile": str(pool_file),
                "homeDir": str(home_dir),
                "source": "admin",
            }, connection=connection)
            self._append_event(account_id, "created", "管理员创建了账号栏位", actor=actor, connection=connection)
            try:
                # A previous cleanup may have left a logged-in directory.
                home_dir.mkdir(parents=True, exist_ok=False)
                pool_file.parent.mkdir()
            except FileExistsError as exc:
                raise IdempotencyConflictError("账号目录已存在，请重新创建") from exc
        self.runtime_account(record)
        return record

    def set_enabled(
        self, account_id: str, *, enabled: bool, actor: str, authorize: Optional[AccountAuthorization] = None,
    ) -> dict[str, Any]:
        store = self.store
        with store.transaction() as connection:
            if authorize:
                authorize(store, connection)
            record = store.update_jimeng_account(account_id, {"enabled": bool(enabled)}, connection=connection)
            self._append_event(
                account_id,
                "enabled" if enabled else "disabled",
                "账号已启用并允许接收新任务" if enabled else "账号已停用，暂停接收新任务和后台回收",
                actor=actor, connection=connection,
            )
        novel_provider.reset_ready_cache()
        return record

    def check_deletable(self, account_id: str) -> dict[str, Any]:
        """Raise unless an administrator may delete this account now."""
        record = self.store.get_jimeng_account(account_id)
        if account_id in self.configured_accounts or record.get("source") == "environment":
            raise JimengAccountPoolError(
                "该账号由服务器配置提供（DREAMINA_ACCOUNTS_JSON 或默认主账号），无法在后台删除，"
                "否则重启后会重新出现；可以停用它"
            )
        if record.get("enabled"):
            raise JimengAccountInUse("请先停用该账号，等它的任务全部结束后再删除")
        if (
            self.login_running(account_id)
            or self.official_login_running(account_id)
            or self.novel_login_running(account_id)
        ):
            raise JimengAccountInUse("该账号正在登录或授权，请等待完成后再删除")
        if self.store.list_jimeng_account_leases(account_id=account_id):
            raise JimengAccountInUse("该账号还有正在执行的任务，请等任务结束后再删除")
        return record

    def account_change_running(self, account_id: str) -> bool:
        lock = self._account_locks.get(account_id)
        return bool(lock and lock.locked())

    @asynccontextmanager
    async def deletion_guard(self, account_id: str):
        # Login setup can already be awaiting the CLI before any of the
        # background login tasks exists. Serialize that gap with removal.
        lock = self._account_locks.setdefault(account_id, asyncio.Lock())
        if lock.locked():
            raise JimengAccountInUse("该账号正在登录或变更，请稍后再试")
        async with lock:
            yield

    def delete_account(
        self, account_id: str, *, actor: str, authorize: Optional[AccountAuthorization] = None,
    ) -> None:
        """Delete a disabled, idle account together with its saved logins.

        The account's directory holds the official CLI, jimeng-novel and
        legacy logins; it is removed only when it lies inside the pool's own
        accounts directory.
        """
        record = self.check_deletable(account_id)
        expected = self.accounts_dir / _safe_directory_name(account_id)

        def check_removal(store, connection):
            if authorize:
                authorize(store, connection)
            if (Path(record["homeDir"]).absolute() != expected or expected.resolve() != expected
                    or self._shared_directory(store, connection, account_id, expected)):
                raise JimengAccountInUse("账号目录与登记信息不符或仍被其他账号使用，请先核对配置")

        if not self.store.delete_jimeng_account(
            account_id, expected_updated_at=record["updatedAt"],
            novel_account_id=novel_provider.lane_account_id(account_id), authorize=check_removal,
        ):
            raise JimengAccountInUse("账号状态已变化，或仍有执行、交付或待核对的订单，请刷新后检查")
        novel_provider.reset_ready_cache()
        self._runtime_accounts.pop(account_id, None)
        for state in (
            self._login_tasks,
            self._login_processes,
            self._login_started_at,
            self._account_locks,
            self._official_login_tasks,
            self._official_login_sessions,
            self._novel_login_tasks,
            self._novel_login_sessions,
        ):
            state.pop(account_id, None)
        removed_files = False
        try:
            if expected.resolve() == expected:
                if expected.exists():
                    shutil.rmtree(expected)
                removed_files = True
        except (OSError, RuntimeError) as exc:
            logger.warning("Could not remove the directory of deleted Jimeng account %s (%s).", account_id, type(exc).__name__)
        # The account's events are removed with it (ON DELETE CASCADE), so the
        # deletion itself is recorded in the server log.
        logger.warning(
            "Jimeng account %s (%s) deleted by %s; saved logins removed: %s.",
            account_id,
            record.get("displayName") or account_id,
            actor,
            removed_files,
        )

    def mark_official_login_expired(self, account_id: str, detail: str = "") -> bool:
        """Take an account out of rotation after the server rejected its login.

        Reading the local token file cannot detect a login the server revoked,
        so generation reports it here. Returns True only when this call changed
        the state, so callers alert administrators once.
        """
        try:
            record = self.store.get_jimeng_account(account_id)
        except RecordNotFoundError:
            return False
        if record.get("officialLoginState") == "expired" and record.get("healthState") == "unhealthy":
            return False
        self.store.update_jimeng_account(
            account_id,
            {
                "officialLoginState": "expired",
                "healthState": "unhealthy",
                "lastError": "官方 CLI 授权已过期，请重新完成官方授权",
                "lastHealthAt": time.time(),
            },
        )
        self._append_event(
            account_id,
            "official_login_expired",
            f"生成时发现官方 CLI 授权已失效，已停止派发新任务：{(detail or '')[:200]}",
            actor="system",
        )
        return True

    def is_available(
        self,
        account_id: str,
        *,
        allow_mock: bool = False,
        require_official: bool = False,
    ) -> bool:
        """Whether the account can accept new work.

        ``require_official`` narrows the check to accounts whose official
        ``dreamina`` OAuth login is actually completed; a legacy npm-CLI token
        pool never satisfies an official-CLI-only task.
        """
        try:
            record = self.store.get_jimeng_account(account_id)
        except RecordNotFoundError:
            return False
        if not record["enabled"] or self.account_change_running(account_id):
            return False
        if allow_mock:
            return True
        if self.login_running(account_id) or self.official_login_running(account_id):
            return False
        official_ready = record.get("officialLoginState") == "logged_in"
        if require_official:
            return official_ready
        legacy_ready = (
            record["loginState"] == "logged_in"
            and record["healthState"] in {"healthy", "checking"}
        )
        return official_ready or legacy_ready

    def can_run_task(
        self,
        account_id: str,
        *,
        requires_official: bool,
        allow_mock: bool = False,
    ) -> bool:
        return self.is_available(
            account_id,
            allow_mock=allow_mock,
            require_official=requires_official,
        )

    def has_account_for_task(self, *, requires_official: bool) -> bool:
        return any(
            self.is_available(record["id"], require_official=requires_official)
            for record in self.store.list_jimeng_accounts()
        )

    def login_running(self, account_id: str) -> bool:
        task = self._login_tasks.get(account_id)
        return bool(task and not task.done())

    def official_login_running(self, account_id: str) -> bool:
        task = self._official_login_tasks.get(account_id)
        return bool(task and not task.done())

    def official_login_session(self, account_id: str) -> Optional[dict[str, Any]]:
        session = self._official_login_sessions.get(account_id)
        if not session or not self.official_login_running(account_id):
            return None
        return dict(session)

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

    def _official_command(self) -> list[str]:
        command = resolve_dreamina_command()
        if not command:
            raise JimengAccountPoolError(
                "未找到官方 dreamina CLI（dreamina 命令），请先在服务器安装官方 CLI"
            )
        return command

    async def _run_cli_process(
        self,
        command: list[str],
        *,
        env: dict[str, str],
        cwd: str,
        timeout_seconds: int,
    ) -> tuple[int, str, str]:
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=cwd,
            env=build_process_env(env),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creation_flags,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout_seconds,
            )
        except asyncio.CancelledError:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            raise
        except asyncio.TimeoutError as exc:
            process.kill()
            await process.communicate()
            raise JimengAccountPoolError("官方 dreamina CLI 命令超时") from exc
        return (
            process.returncode or 0,
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )

    @staticmethod
    def _parse_device_flow_output(stdout_text: str) -> dict[str, str]:
        """Parse the plain-text device-flow material of ``login --headless``.

        Verified CLI output lines: ``verification_uri:`` / ``user_code:`` /
        ``device_code:`` / ``poll_interval:`` / ``expires_at:``.
        """
        fields: dict[str, str] = {}
        for line in stdout_text.splitlines():
            stripped = line.strip()
            for key in ("verification_uri", "user_code", "device_code", "poll_interval", "expires_at"):
                prefix = f"{key}:"
                if stripped.lower().startswith(prefix):
                    fields[key] = stripped[len(prefix):].strip()
        return fields

    @staticmethod
    def _redact_secret(text: str, secret: Optional[str]) -> str:
        message = text or ""
        if secret:
            message = message.replace(secret, "[redacted]")
        message = re.sub(
            r"device_code\s*[:=]\s*\S+",
            "device_code=[redacted]",
            message,
            flags=re.IGNORECASE,
        )
        return message.strip()

    def _forget_official_login_task(self, account_id: str, task: asyncio.Task) -> None:
        if self._official_login_tasks.get(account_id) is task:
            self._official_login_tasks.pop(account_id, None)

    async def start_official_login(
        self,
        account_id: str,
        *,
        actor: str,
        restart: bool = False,
    ) -> dict[str, Any]:
        """Begin the official dreamina OAuth Device Flow for one account.

        Runs ``dreamina login --headless`` (or ``relogin --headless`` when the
        admin forces a fresh authorization) inside the account's isolated
        HOME, keeps the device_code in memory only, and polls
        ``login checklogin`` in the background until authorization completes.
        """
        lock = self._account_locks.setdefault(account_id, asyncio.Lock())
        async with lock:
            record = self.store.get_jimeng_account(account_id)
            if self.login_running(account_id):
                raise JimengAccountPoolError(
                    "该账号正在进行旧版 CLI 扫码登录，请等待其结束后再发起官方授权"
                )
            if self.official_login_running(account_id):
                if not restart:
                    raise JimengLoginAlreadyRunning("该账号的官方 CLI 授权已经在进行中")
                running_task = self._official_login_tasks.get(account_id)
                if running_task:
                    running_task.cancel()
                    await asyncio.gather(running_task, return_exceptions=True)
            command = self._official_command()
            home_dir = Path(record["homeDir"]).expanduser().resolve()
            home_dir.mkdir(parents=True, exist_ok=True)
            (home_dir / ".config").mkdir(parents=True, exist_ok=True)
            runtime = self.runtime_account(record)

            # "relogin" clears any stale local OAuth state first; a plain
            # "login" reuses a still-valid login instead of a new device flow.
            force_fresh = restart or record.get("officialLoginState") == "logged_in"
            login_arguments = (
                [*command, "relogin", "--headless"]
                if force_fresh
                else [*command, "login", "--headless"]
            )
            returncode, stdout_text, stderr_text = await self._run_cli_process(
                login_arguments,
                env=runtime.env,
                cwd=str(home_dir),
                timeout_seconds=90,
            )
            if returncode != 0:
                detail = self._redact_secret(stderr_text or stdout_text, None)[:300]
                raise JimengAccountPoolError(f"官方 CLI 授权启动失败：{detail or '未知错误'}")

            fields = self._parse_device_flow_output(stdout_text)
            device_code = fields.get("device_code", "")
            if not device_code:
                # No device flow was started: the CLI reused a valid local
                # login state. Confirm from the token file and finish.
                if official_login_state(home_dir) == "logged_in":
                    self.store.update_jimeng_account(
                        account_id,
                        {
                            "officialLoginState": "logged_in",
                            "officialLastLoginAt": time.time(),
                            "lastError": None,
                        },
                    )
                    self._append_event(
                        account_id,
                        "official_login_succeeded",
                        "官方 CLI 登录态仍然有效，已直接复用",
                        actor=actor,
                    )
                    return self.store.get_jimeng_account(account_id)
                raise JimengAccountPoolError(
                    "官方 CLI 未返回授权链接，请稍后重试或检查服务器网络"
                )

            expires_at = _parse_rfc3339_timestamp(fields.get("expires_at", ""))
            if expires_at is None:
                expires_at = time.time() + 300
            session = {
                "verificationUri": fields.get("verification_uri", ""),
                "userCode": fields.get("user_code", ""),
                "startedAt": time.time(),
                "expiresAt": expires_at,
            }
            self._official_login_sessions[account_id] = session
            self.store.update_jimeng_account(
                account_id,
                {"officialLoginState": "authorizing", "lastError": None},
            )
            self._append_event(
                account_id,
                "official_login_started",
                "已生成官方 CLI 授权链接，请在已登录即梦的浏览器中打开完成授权",
                actor=actor,
            )
            task = asyncio.create_task(
                self._poll_official_login(
                    account_id,
                    device_code=device_code,
                    expires_at=expires_at,
                    actor=actor,
                ),
                name=f"dreamina-official-login-{account_id}",
            )
            self._official_login_tasks[account_id] = task
            task.add_done_callback(
                lambda finished, current_id=account_id: self._forget_official_login_task(
                    current_id, finished
                )
            )
            return self.store.get_jimeng_account(account_id)

    async def _poll_official_login(
        self,
        account_id: str,
        *,
        device_code: str,
        expires_at: float,
        actor: str,
    ) -> None:
        try:
            command = self._official_command()
            record = self.store.get_jimeng_account(account_id)
            runtime = self.runtime_account(record)
            home_dir = Path(record["homeDir"]).expanduser().resolve()
            while True:
                remaining = expires_at - time.time()
                if remaining <= 0:
                    raise JimengAccountPoolError("官方 CLI 授权已超时，请重新发起授权")
                poll_seconds = max(5, min(30, int(remaining)))
                returncode, stdout_text, stderr_text = await self._run_cli_process(
                    [
                        *command,
                        "login",
                        "checklogin",
                        f"--device_code={device_code}",
                        f"--poll={poll_seconds}",
                    ],
                    env=runtime.env,
                    cwd=str(home_dir),
                    timeout_seconds=poll_seconds + 60,
                )
                if returncode == 0:
                    break
                detail = self._redact_secret(stderr_text or stdout_text, device_code)
                pending_markers = ("尚未完成", "authorization_pending", "slow_down", "pending")
                if any(marker in detail for marker in pending_markers):
                    await asyncio.sleep(1)
                    continue
                raise JimengAccountPoolError(f"官方 CLI 授权失败：{detail[:300] or '未知错误'}")

            if official_login_state(home_dir) != "logged_in":
                raise JimengAccountPoolError(
                    "授权程序已结束，但没有在账号目录中检测到有效官方登录态"
                )
            self.store.update_jimeng_account(
                account_id,
                {
                    "officialLoginState": "logged_in",
                    "officialLastLoginAt": time.time(),
                    "lastError": None,
                },
            )
            self._append_event(
                account_id,
                "official_login_succeeded",
                "官方 CLI 授权成功，该账号现在可以执行全部官方任务类型",
                actor=actor,
            )
            self._official_login_sessions.pop(account_id, None)
            await self.refresh_account(
                account_id,
                record_event=False,
                allow_during_login=True,
            )
        except asyncio.CancelledError:
            self._official_login_sessions.pop(account_id, None)
            raise
        except Exception as exc:
            self._official_login_sessions.pop(account_id, None)
            error_message = self._redact_secret(str(exc), device_code)[:400]
            record_state = "not_logged_in"
            try:
                record = self.store.get_jimeng_account(account_id)
                file_state = official_login_state(
                    Path(record["homeDir"]).expanduser().resolve()
                )
                record_state = "logged_in" if file_state == "logged_in" else "not_logged_in"
                self.store.update_jimeng_account(
                    account_id,
                    {
                        "officialLoginState": record_state,
                        "lastError": error_message,
                    },
                )
                self._append_event(
                    account_id,
                    "official_login_failed",
                    f"官方 CLI 授权未完成：{error_message[:300]}",
                    actor=actor,
                )
            except RecordNotFoundError:
                pass

    # ------------------------------------------------------------------
    # jimeng-novel (即梦短剧 CLI) login
    # ------------------------------------------------------------------

    def novel_login_running(self, account_id: str) -> bool:
        task = self._novel_login_tasks.get(account_id)
        return bool(task and not task.done())

    def novel_login_session(self, account_id: str) -> Optional[dict[str, Any]]:
        session = self._novel_login_sessions.get(account_id)
        if not session or not self.novel_login_running(account_id):
            return None
        return dict(session)

    def _novel_command(self) -> list[str]:
        command = novel_provider.resolve_novel_command()
        if not command:
            raise JimengAccountPoolError(
                "未找到即梦短剧 CLI（jimeng-novel 命令），请先在服务器安装"
            )
        return command

    def _forget_novel_login_task(self, account_id: str, task: asyncio.Task) -> None:
        if self._novel_login_tasks.get(account_id) is task:
            self._novel_login_tasks.pop(account_id, None)

    async def start_novel_login(
        self,
        account_id: str,
        *,
        actor: str,
        restart: bool = False,
    ) -> dict[str, Any]:
        """Begin the jimeng-novel web authorization for one account.

        ``jimeng-novel login`` prints an authorization link and a user code,
        then blocks until the link is confirmed in a browser that is signed in
        to Jimeng. The process runs inside the account's isolated HOME; only
        the public link and code are kept (in memory) for the admin page.
        """
        lock = self._account_locks.setdefault(account_id, asyncio.Lock())
        async with lock:
            record = self.store.get_jimeng_account(account_id)
            if not novel_provider.login_allowed(account_id, store=self.store):
                raise JimengAccountPoolError(novel_provider.WINDOWS_LOGIN_MESSAGE)
            if self.novel_login_running(account_id):
                if not restart:
                    raise JimengLoginAlreadyRunning("该账号的短剧 CLI 授权已经在进行中")
                running_task = self._novel_login_tasks.get(account_id)
                if running_task:
                    running_task.cancel()
                    await asyncio.gather(running_task, return_exceptions=True)
            command = self._novel_command()
            home_dir = Path(record["homeDir"]).expanduser().resolve()
            home_dir.mkdir(parents=True, exist_ok=True)
            configured = self.configured_accounts.get(account_id)
            env = novel_provider.novel_account_env(home_dir, configured.env if configured else None)
            cwd = str(novel_provider.novel_work_directory(home_dir))

            if restart or record.get("novelLoginState") in {"logged_in", "expired"}:
                # Drop the stale local login first so the CLI starts a new
                # authorization instead of reusing it.
                try:
                    await self._run_cli_process(
                        [*command, "logout"], env=env, cwd=cwd, timeout_seconds=60,
                    )
                except JimengAccountPoolError:
                    pass

            creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            timeout_seconds = self.novel_login_timeout_seconds
            process = await asyncio.create_subprocess_exec(
                *command, "login", "--timeout", f"{timeout_seconds}s",
                cwd=cwd,
                env=build_process_env(env),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                creationflags=creation_flags,
            )
            material_ready = asyncio.Event()
            session: dict[str, Any] = {
                "verificationUri": "",
                "userCode": "",
                "startedAt": time.time(),
                "expiresAt": time.time() + timeout_seconds,
            }
            self._novel_login_sessions[account_id] = session
            self.store.update_jimeng_account(
                account_id,
                {"novelLoginState": "authorizing", "novelLastError": None},
            )
            novel_provider.reset_ready_cache()
            task = asyncio.create_task(
                self._run_novel_login(
                    account_id,
                    process=process,
                    session=session,
                    material_ready=material_ready,
                    timeout_seconds=timeout_seconds,
                    actor=actor,
                ),
                name=f"jimeng-novel-login-{account_id}",
            )
            self._novel_login_tasks[account_id] = task
            task.add_done_callback(
                lambda finished, current_id=account_id: self._forget_novel_login_task(
                    current_id, finished
                )
            )
            # Wait for the link (or for the process to finish on its own, as
            # when a still-valid login is reused) before answering the admin.
            waiter = asyncio.create_task(material_ready.wait())
            try:
                await asyncio.wait({waiter, task}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
            finally:
                waiter.cancel()
            refreshed = self.store.get_jimeng_account(account_id)
            if task.done() and refreshed.get("novelLoginState") != "logged_in":
                raise JimengAccountPoolError(
                    f"短剧 CLI 授权启动失败：{refreshed.get('novelLastError') or '未知错误'}"
                )
            if not task.done() and not session["verificationUri"]:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise JimengAccountPoolError("短剧 CLI 未返回授权链接，请稍后重试或检查服务器网络")
            if not task.done():
                self._append_event(
                    account_id,
                    "novel_login_started",
                    "已生成短剧 CLI 授权链接，请在已登录即梦的浏览器中打开完成授权",
                    actor=actor,
                )
            return refreshed

    async def _run_novel_login(
        self,
        account_id: str,
        *,
        process: asyncio.subprocess.Process,
        session: dict[str, Any],
        material_ready: asyncio.Event,
        timeout_seconds: int,
        actor: str,
    ) -> None:
        output = ""
        user_code = ""
        reader: Optional[asyncio.Task] = None
        try:
            async def read_output() -> None:
                nonlocal output, user_code
                assert process.stdout is not None
                while True:
                    chunk = await process.stdout.read(4096)
                    if not chunk:
                        return
                    output += chunk.decode("utf-8", errors="replace")
                    material = novel_provider.parse_login_material(output)
                    if material.get("verificationUri") and material.get("userCode"):
                        user_code = material["userCode"]
                        session.update(material)
                        material_ready.set()

            reader = asyncio.create_task(read_output())
            await asyncio.wait_for(process.wait(), timeout=timeout_seconds + 60)
            await reader
            record = self.store.get_jimeng_account(account_id)
            home_dir = Path(record["homeDir"]).expanduser().resolve()
            configured = self.configured_accounts.get(account_id)
            base_env = configured.env if configured else None
            state, expires_at = await novel_provider.probe_login(home_dir, base_env)
            if process.returncode != 0 or state != "logged_in":
                detail = self._redact_novel_login_output(output, user_code)[-300:]
                raise JimengAccountPoolError(
                    "授权已超时，请重新发起" if "超时" in detail else (detail or "授权程序已结束，但没有检测到有效登录态")
                )
            credit = record.get("novelCredit")
            try:
                refreshed_credit = await novel_provider.fetch_credit_balance(home_dir, base_env)
                if refreshed_credit is not None:
                    credit = refreshed_credit
            except Exception:
                # The login itself succeeded; the balance is refreshed later.
                pass
            self.store.update_jimeng_account(
                account_id,
                {
                    "novelLoginState": "logged_in",
                    "novelLastLoginAt": time.time(),
                    "novelCheckedAt": time.time(),
                    "novelExpiresAt": expires_at,
                    "novelCredit": credit,
                    "novelLastError": None,
                },
            )
            novel_provider.resume_account(account_id)
            self._append_event(
                account_id,
                "novel_login_succeeded",
                "短剧 CLI 授权成功，该账号现在可以执行即梦短剧 CLI 通道的任务",
                actor=actor,
            )
        except asyncio.CancelledError:
            if process.returncode is None:
                process.kill()
                await process.wait()
            try:
                self.store.update_jimeng_account(account_id, {"novelLoginState": "not_logged_in"})
            except RecordNotFoundError:
                pass
            raise
        except Exception as exc:
            if process.returncode is None:
                process.kill()
                await process.wait()
            message = (
                "授权已超时，请重新发起"
                if isinstance(exc, asyncio.TimeoutError)
                else self._redact_novel_login_output(str(exc), user_code)[:300]
            )
            try:
                self.store.update_jimeng_account(
                    account_id,
                    {"novelLoginState": "not_logged_in", "novelLastError": message or "授权未完成"},
                )
                self._append_event(
                    account_id,
                    "novel_login_failed",
                    f"短剧 CLI 授权未完成：{message}",
                    actor=actor,
                )
            except RecordNotFoundError:
                pass
        finally:
            if reader is not None and not reader.done():
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
            self._novel_login_sessions.pop(account_id, None)
            novel_provider.reset_ready_cache()
            material_ready.set()

    @staticmethod
    def _redact_novel_login_output(text: str, user_code: str) -> str:
        """Login output without the authorization link or user code."""
        message = re.sub(r"https?://\S+", "[link]", text or "")
        if user_code:
            message = message.replace(user_code, "[code]")
        return message.strip()

    @staticmethod
    def _unbound_novel_login() -> dict[str, Any]:
        return {
            "novelLoginState": "not_logged_in", "novelCredit": None, "novelExpiresAt": None,
            "novelLastLoginAt": None, "novelLastError": novel_provider.WINDOWS_LOGIN_MESSAGE,
        }

    async def _refresh_novel_state(
        self,
        account_id: str,
        record: dict[str, Any],
        *,
        fetch_credit: bool,
    ) -> dict[str, Any]:
        """jimeng-novel login state (and balance) of one account, as updates."""
        if not novel_provider.login_allowed(account_id, store=self.store):
            return {**self._unbound_novel_login(), "novelCheckedAt": time.time()}
        if not novel_provider.novel_cli_available():
            return {}
        if self.novel_login_running(account_id):
            return {"novelLoginState": "authorizing"}
        home_dir = Path(record["homeDir"]).expanduser().resolve()
        configured = self.configured_accounts.get(account_id)
        base_env = configured.env if configured else None
        updates: dict[str, Any] = {"novelCheckedAt": time.time()}
        try:
            state, expires_at = await novel_provider.probe_login(home_dir, base_env)
            updates["novelLoginState"] = state
            updates["novelExpiresAt"] = expires_at
            if state == "logged_in":
                updates["novelLastError"] = None
                if fetch_credit:
                    credit = await novel_provider.fetch_credit_balance(home_dir, base_env)
                    if credit is not None:
                        updates["novelCredit"] = credit
        except novel_provider.NovelLoginExpired:
            updates["novelLoginState"] = "expired"
            updates["novelLastError"] = "短剧 CLI 登录已失效，请重新授权"
        except Exception as exc:
            # A transient probe failure must not flip a valid login.
            updates = {"novelCheckedAt": time.time(), "novelLastError": f"短剧 CLI 检查失败：{str(exc)[:200]}"}
        return updates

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
        if (
            self.login_running(account_id) or self.official_login_running(account_id)
        ) and not allow_during_login:
            return record
        self.store.update_jimeng_account(account_id, {"healthState": "checking"})
        runtime = self.runtime_account(record)
        home_dir = Path(record["homeDir"]).expanduser().resolve()
        probe_errors: list[str] = []

        try:
            # --- Legacy npm jimeng-cli token pool -------------------------
            configured = self.configured_accounts.get(account_id)
            legacy_command: Optional[list[str]] = None
            if configured and configured.backend == "legacy" and configured.command:
                legacy_command = list(configured.command)
            else:
                legacy_command = resolve_legacy_cli_command()
            legacy_logged_in = False
            legacy_healthy = False
            token_count = 0
            total_credit = record.get("totalCredit")
            if legacy_command:
                try:
                    result = await run_cli_json(
                        [*legacy_command, "token", "pool", "--json"],
                        timeout_seconds=30,
                        env_overrides=runtime.env,
                    )
                    data = result.get("data", result) if isinstance(result, dict) else {}
                    summary = data.get("summary", {}) if isinstance(data, dict) else {}
                    items = data.get("items", []) if isinstance(data, dict) else []
                    token_count = int(
                        summary.get("total") or (len(items) if isinstance(items, list) else 0)
                    )
                    enabled_count = int(summary.get("enabledCount") or 0)
                    live_count = int(summary.get("liveCount") or 0)
                    if token_count > 0 and enabled_count == 0 and isinstance(items, list):
                        enabled_count = len([item for item in items if item.get("enabled", True)])
                    legacy_logged_in = token_count > 0 and enabled_count > 0
                    legacy_healthy = legacy_logged_in and (
                        live_count > 0 or not summary.get("lastHealthCheckAt")
                    )
                    item_credit = _find_numeric_credit(items)
                    if item_credit is not None:
                        total_credit = item_credit
                    if legacy_logged_in:
                        try:
                            await run_cli_json(
                                [*legacy_command, "models", "refresh", "--json"],
                                timeout_seconds=60,
                                env_overrides=runtime.env,
                            )
                        except JimengCliError:
                            # Keep a valid login available during a temporary
                            # config outage. Generation performs the same
                            # bounded refresh before retrying a cache miss.
                            pass
                    if legacy_logged_in and fetch_credit:
                        try:
                            points_result = await run_cli_json(
                                [*legacy_command, "token", "points", "--json"],
                                timeout_seconds=60,
                                env_overrides=runtime.env,
                            )
                            refreshed_credit = _find_numeric_credit(points_result)
                            if refreshed_credit is not None:
                                total_credit = refreshed_credit
                        except JimengCliError:
                            # The local token-pool state remains useful during
                            # a brief upstream points outage.
                            pass
                except (JimengCliError, OSError, ValueError) as exc:
                    probe_errors.append(f"旧版 CLI：{str(exc)[:200]}")

            # --- Official dreamina CLI OAuth state ------------------------
            official_command = resolve_dreamina_command()
            official_state = official_login_state(home_dir)
            official_credit = record.get("officialCredit")
            # A running device-flow poll shows as authorizing only until the
            # CLI persists a real access_token (the poll task itself refreshes
            # this account right after the token lands on disk).
            if self.official_login_running(account_id) and official_state != "logged_in":
                official_state = "authorizing"
            elif official_command and official_state == "logged_in" and fetch_credit:
                try:
                    credit_result = await run_cli_json(
                        [*official_command, "user_credit"],
                        timeout_seconds=60,
                        env_overrides=runtime.env,
                    )
                    refreshed_official_credit = _find_numeric_credit(credit_result)
                    if refreshed_official_credit is not None:
                        official_credit = refreshed_official_credit
                except JimengCliOfficialLoginRequired:
                    # The token file exists but the server rejected it: the
                    # OAuth login is expired and must be re-authorized.
                    official_state = "expired"
                except JimengCliError as exc:
                    # A transient credit outage must not flip a valid login.
                    probe_errors.append(f"官方 CLI：{str(exc)[:200]}")

            # --- jimeng-novel (即梦短剧 CLI) login --------------------------
            novel_updates = await self._refresh_novel_state(
                account_id, record, fetch_credit=fetch_credit,
            )
            novel_ready = novel_updates.get(
                "novelLoginState", record.get("novelLoginState")
            ) == "logged_in"

            official_ready = official_state == "logged_in"
            logged_in_any = legacy_logged_in or official_ready
            if logged_in_any or novel_ready:
                last_error = None
            elif official_state == "expired":
                last_error = "官方 CLI 授权已过期，请重新完成官方授权"
            elif probe_errors:
                last_error = "；".join(probe_errors)[:400]
            else:
                last_error = "未检测到可用登录凭证：旧版 CLI 与官方 CLI 均未登录"
            updates = {
                "loginState": "logged_in" if legacy_logged_in else "not_logged_in",
                "officialLoginState": official_state,
                "healthState": (
                    "healthy"
                    if (legacy_healthy or official_ready or novel_ready)
                    else "unhealthy"
                    if (token_count or official_state in {"expired", "authorizing"} or probe_errors)
                    else "offline"
                ),
                "tokenCount": token_count,
                "totalCredit": total_credit,
                "officialCredit": official_credit,
                "officialCheckedAt": time.time(),
                "lastError": last_error,
                "lastHealthAt": time.time(),
                **novel_updates,
            }
            refreshed = self.store.update_jimeng_account(account_id, updates)
            if refreshed.get("novelLoginState") != record.get("novelLoginState"):
                novel_provider.reset_ready_cache()
            if fetch_credit:
                if novel_ready:
                    provider_health.observe_balance("novel", account_id, novel_updates.get("novelCredit"))
                if official_ready:
                    provider_health.observe_balance("jimeng", account_id, official_credit)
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
        serial_lease_counts: dict[str, int] = {}
        parallel_lease_counts: dict[str, int] = {}
        for lease in leases:
            lease_counts[lease["accountId"]] = lease_counts.get(lease["accountId"], 0) + 1
            counts = parallel_lease_counts if lease.get("bypassQueue") else serial_lease_counts
            counts[lease["accountId"]] = counts.get(lease["accountId"], 0) + 1
        accounts: list[dict[str, Any]] = []
        for record in self.store.list_jimeng_accounts():
            runtime = runtime_by_id.get(record["id"], {})
            active = max(int(runtime.get("active") or 0), lease_counts.get(record["id"], 0))
            available = self.is_available(record["id"])
            official_ready = self.is_available(record["id"], require_official=True)
            official_session = self.official_login_session(record["id"])
            # A failed startup probe can leave old login and credit fields
            # in storage. Never display them on a different credential slot.
            if not novel_provider.login_allowed(record["id"], store=self.store):
                record = {**record, **self._unbound_novel_login()}
            novel_session = self.novel_login_session(record["id"])
            novel_runtime = runtime_by_id.get(novel_provider.lane_account_id(record["id"]), {})
            novel_ready = (
                not self.novel_login_running(record["id"])
                and novel_provider.record_available(record, store=self.store)
            )
            novel_active = int(novel_runtime.get("active") or 0)
            any_login_running = (
                self.login_running(record["id"]) or self.official_login_running(record["id"])
                or self.novel_login_running(record["id"])
            )
            account = {
                **record,
                "officialLoginState": record.get("officialLoginState") or "not_logged_in",
                "available": available,
                "officialReady": official_ready,
                "dispatchState": (
                    "disabled"
                    if not record["enabled"]
                    else "logging_in"
                    if any_login_running
                    else "busy"
                    if active > 0 or novel_active > 0
                    else "idle"
                    if available or novel_ready
                    else "offline"
                ),
                "active": active,
                "maxConcurrency": 1,
                "serialActive": max(
                    int(runtime.get("serialActive") or 0), serial_lease_counts.get(record["id"], 0)
                ),
                "parallelActive": max(
                    int(runtime.get("parallelActive") or 0), parallel_lease_counts.get(record["id"], 0)
                ),
                # VIP / image limit per capacity group (None = unlimited) and
                # any lower limit learned from upstream 1310 answers.
                "parallelLimit": runtime.get("parallelLimit"),
                "parallelLimits": dict(runtime.get("parallelLimits") or {}),
                "completed": int(runtime.get("completed") or 0),
                "failed": int(runtime.get("failed") or 0),
                "consecutiveFailures": int(runtime.get("consecutiveFailures") or 0),
                "cooldownSeconds": float(runtime.get("cooldownSeconds") or 0),
                "login": {
                    "running": self.login_running(record["id"]),
                    "startedAt": self._login_started_at.get(record["id"]),
                    "qrAvailable": self.login_qr_path(record["id"]) is not None,
                },
                "officialLogin": {
                    "running": self.official_login_running(record["id"]),
                    "verificationUri": (official_session or {}).get("verificationUri"),
                    "userCode": (official_session or {}).get("userCode"),
                    "startedAt": (official_session or {}).get("startedAt"),
                    "expiresAt": (official_session or {}).get("expiresAt"),
                },
                "novelLoginState": record.get("novelLoginState") or "not_logged_in",
                "novelReady": novel_ready,
                "novelActive": novel_active,
                "novelMaxConcurrency": int(novel_runtime.get("maxConcurrency") or 0),
                "novelCompleted": int(novel_runtime.get("completed") or 0),
                "novelFailed": int(novel_runtime.get("failed") or 0),
                "novelLogin": {
                    "running": self.novel_login_running(record["id"]),
                    "verificationUri": (novel_session or {}).get("verificationUri"),
                    "userCode": (novel_session or {}).get("userCode"),
                    "startedAt": (novel_session or {}).get("startedAt"),
                    "expiresAt": (novel_session or {}).get("expiresAt"),
                },
            }
            accounts.append(account)
        # Readiness probes require a regular CLI login. The pool dashboard
        # separately counts accounts ready for at least one of the two lanes.
        summary = {
            "total": len(accounts),
            "enabled": len([account for account in accounts if account["enabled"]]),
            "available": len([account for account in accounts if account["available"]]),
            "dispatchable": sum(bool(account["available"] or account["novelReady"]) for account in accounts),
            "officialReady": len([account for account in accounts if account["officialReady"]]),
            "officialCliAvailable": bool(resolve_dreamina_command()),
            "novelReady": len([account for account in accounts if account["novelReady"]]),
            "novelCliAvailable": novel_provider.novel_cli_available(),
            "novelActive": sum(int(account["novelActive"]) for account in accounts),
            "busy": sum(account["active"] + account["novelActive"] > 0 for account in accounts),
            "loggingIn": len([
                account for account in accounts
                if account["login"]["running"] or account["officialLogin"]["running"] or account["novelLogin"]["running"]
            ]),
            "offline": len([
                account for account in accounts
                if account["dispatchState"] == "offline"
            ]),
            "totalConcurrency": sum(int(account["maxConcurrency"]) for account in accounts if account["enabled"]),
            "availableConcurrency": scheduler_snapshot.get("availableConcurrency", 0),
            "active": sum(account["active"] + account["novelActive"] for account in accounts),
            "serialActive": sum(account["serialActive"] for account in accounts),
            "parallelActive": sum(account["parallelActive"] for account in accounts),
            "queued": scheduler_snapshot.get("queued", 0),
        }
        return {"summary": summary, "accounts": accounts, "events": self.store.list_jimeng_account_events(limit=30)}

    async def stop(self) -> None:
        for task in list(self._login_tasks.values()):
            task.cancel()
        for task in list(self._official_login_tasks.values()):
            task.cancel()
        for task in list(self._novel_login_tasks.values()):
            task.cancel()
        pending_tasks = (
            list(self._login_tasks.values())
            + list(self._official_login_tasks.values())
            + list(self._novel_login_tasks.values())
        )
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)
        self._novel_login_tasks.clear()
        self._novel_login_sessions.clear()
        self._login_tasks.clear()
        self._login_processes.clear()
        self._login_started_at.clear()
        self._official_login_tasks.clear()
        self._official_login_sessions.clear()


__all__ = [
    "IdempotencyConflictError",
    "JimengAccountPoolError",
    "JimengAccountPoolService",
    "JimengLoginAlreadyRunning",
    "RecordNotFoundError",
]

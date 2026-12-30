from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import stat
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, NamedTuple, Optional, Sequence
try:
    from .performance import observe
    from .studio_intent import DirectorConflict, DirectorReplay, DirectorTurn
except ImportError:  # pragma: no cover
    from performance import observe
    from studio_intent import DirectorConflict, DirectorReplay, DirectorTurn


ACTIVE_RUN_STATUSES = ("queued", "generating", "reconciling")
PLAN_RUN_KEY = re.compile(r'^studio-(?:plan|single):([A-Za-z0-9_-]+):(\d+)(?::r(\d+))?$')
HISTORY_FOLDER_KEY = re.compile(r'^folder:[A-Za-z0-9_-]{1,64}$')
UNFILED_FOLDER_KEY = 'folder:unfiled'


def upload_digest(path: str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def upload_file_available(path: str, expected_size: int, expected_digest: Optional[str] = None) -> bool:
    """Reject missing, truncated or replaced files, including during deduplication."""
    try:
        info = Path(path).stat()
        if not stat.S_ISREG(info.st_mode) or not info.st_size or (expected_size and info.st_size != expected_size):
            return False
        return not expected_digest or upload_digest(path) == expected_digest
    except OSError:
        return False


class ReadyRetry(NamedTuple):
    run_id: str
    revision: int
    max_credit_cost: Optional[int]
    payload: Optional[Dict[str, Any]]


class StateStoreError(RuntimeError):
    """Base error raised by the persistence layer."""


class RecordNotFoundError(StateStoreError):
    pass


class IdempotencyConflictError(StateStoreError):
    pass


class RetiredRunKeyError(IdempotencyConflictError):
    """The original order was deleted. Replaying it must never charge again."""


def _owner_key_digest(user_id: str, key: str) -> bytes:
    # Only this digest survives deletion. Encode the pair unambiguously even
    # when the caller's key and the imported user identifier share delimiters.
    identity = json.dumps([user_id, key], separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(identity).digest()


def _check_retired_key(connection: sqlite3.Connection, user_id: str, key: str) -> None:
    if connection.execute(
        "SELECT 1 FROM retired_run_keys WHERE digest = ?", (_owner_key_digest(user_id, key),),
    ).fetchone():
        raise RetiredRunKeyError("Deleted generation order")


def _check_conversation_available(connection: sqlite3.Connection, user_id: str, conversation_id: str) -> None:
    if connection.execute(
        "SELECT 1 FROM retired_studio_conversations WHERE digest = ?",
        (_owner_key_digest(user_id, conversation_id),),
    ).fetchone():
        raise DirectorConflict("该对话已删除，请新建对话后再发送。")


class InsufficientBalanceError(StateStoreError):
    pass


class UserUpdateConflictError(StateStoreError):
    pass


class UploadQuotaError(StateStoreError):
    """``kind`` is ``reference_count``, ``library_count``, ``bytes`` or ``library_bytes``."""

    def __init__(self, message: str, *, kind: str = "bytes"):
        super().__init__(message)
        self.kind = kind


def _pick(payload: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in payload:
            return payload[key]
    return default


def _required_text(payload: Mapping[str, Any], *keys: str) -> str:
    value = _pick(payload, *keys)
    text = str(value).strip() if value is not None else ""
    if not text:
        raise ValueError(f"Missing required field: {keys[0]}")
    return text


def _optional_text(payload: Mapping[str, Any], *keys: str) -> Optional[str]:
    value = _pick(payload, *keys)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _json_dump(payload: Mapping[str, Any]) -> str:
    return json.dumps(dict(payload), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _json_load(value: str) -> Dict[str, Any]:
    payload = json.loads(value)
    if not isinstance(payload, dict):
        raise StateStoreError("Stored payload is not a JSON object")
    return payload


class StateStore:
    """SQLite-backed application state without dependencies on API model classes.

    Connections are intentionally short-lived and never shared between threads.
    SQLite WAL plus ``busy_timeout`` coordinates concurrent readers and writers,
    while ``BEGIN IMMEDIATE`` serializes state transitions that must be atomic.
    """

    def __init__(self, database_path: Path | str, *, busy_timeout_ms: int = 5000) -> None:
        self.database_path = Path(database_path).expanduser().resolve()
        self.busy_timeout_ms = max(1, int(busy_timeout_ms))
        # The pool sets this once per startup. Empty means the Windows
        # credential owner is ambiguous and no slot may use the novel CLI.
        self.windows_novel_owner: Optional[str] = None
        # The single-worker event bus can outlive an HTTP authentication
        # check. Bound memory independently of user count. A hash collision
        # only causes a redundant authorization lookup for a different user.
        self._session_revisions = [object() for _ in range(1024)]
        self._session_writes: Dict[sqlite3.Connection, set[int]] = {}
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            str(self.database_path),
            timeout=self.busy_timeout_ms / 1000,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA secure_delete = ON")
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self, *, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        with self.connection() as connection:
            started = time.perf_counter()
            try:
                connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            finally:
                observe('sqlite_write_lock' if immediate else 'sqlite_read_begin', time.perf_counter() - started)
            started = time.perf_counter()
            changed_sessions = self._session_writes[connection] = set()
            try:
                yield connection
            except BaseException:
                connection.rollback()
                raise
            else:
                connection.commit()
                for index in changed_sessions:
                    self._session_revisions[index] = object()
            finally:
                self._session_writes.pop(connection, None)
                observe('sqlite_write_transaction' if immediate else 'sqlite_read_transaction', time.perf_counter() - started)

    def session_revision(self, user_id: str) -> object:
        return self._session_revisions[hash(user_id) % len(self._session_revisions)]

    def _mark_session_write(self, connection: sqlite3.Connection, user_id: str) -> None:
        index = hash(user_id) % len(self._session_revisions)
        pending = self._session_writes.get(connection)
        if pending is None:
            self._session_revisions[index] = object()
        else:
            pending.add(index)

    @contextmanager
    def _write_scope(
        self,
        connection: Optional[sqlite3.Connection],
    ) -> Iterator[sqlite3.Connection]:
        if connection is not None:
            yield connection
            return
        with self.transaction() as owned_connection:
            yield owned_connection

    def _initialize_schema(self) -> None:
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = FULL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    credit_balance INTEGER NOT NULL DEFAULT 0,
                    role TEXT NOT NULL DEFAULT 'user',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS email_verification_challenges (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL COLLATE NOCASE,
                    purpose TEXT NOT NULL,
                    code_digest TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL,
                    consumed_at REAL,
                    created_at REAL NOT NULL,
                    last_sent_at REAL NOT NULL,
                    request_ip_hash TEXT NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_email_verification_email_purpose_created
                    ON email_verification_challenges(email, purpose, created_at DESC);
                CREATE INDEX IF NOT EXISTS ix_email_verification_ip_created
                    ON email_verification_challenges(request_ip_hash, created_at DESC);
                CREATE INDEX IF NOT EXISTS ix_email_verification_expiry
                    ON email_verification_challenges(expires_at);

                CREATE TABLE IF NOT EXISTS credit_transactions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                    user_email TEXT NOT NULL COLLATE NOCASE,
                    type TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    balance_after INTEGER NOT NULL,
                    run_id TEXT,
                    created_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS ux_credit_transactions_run_type
                    ON credit_transactions(run_id, type)
                    WHERE run_id IS NOT NULL;
                CREATE INDEX IF NOT EXISTS ix_credit_transactions_user_created
                    ON credit_transactions(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS agent_runs (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                    user_email TEXT COLLATE NOCASE,
                    idempotency_key TEXT,
                    retry_revision INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS ux_agent_runs_user_idempotency
                    ON agent_runs(user_id, idempotency_key)
                    WHERE idempotency_key IS NOT NULL;
                CREATE TABLE IF NOT EXISTS retired_run_keys (
                    digest BLOB PRIMARY KEY
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS ix_agent_runs_follow_up_source
                    ON agent_runs(json_extract(payload, '$.sourceRunId'), user_id)
                    WHERE json_extract(payload, '$.sourceRunId') IS NOT NULL;
                CREATE TABLE IF NOT EXISTS retired_finalizations (
                    source_run_id TEXT PRIMARY KEY REFERENCES agent_runs(id) ON DELETE CASCADE
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS ix_agent_runs_status_updated
                    ON agent_runs(status, updated_at DESC);
                CREATE INDEX IF NOT EXISTS ix_agent_runs_user_updated
                    ON agent_runs(user_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS ix_agent_runs_user_created
                    ON agent_runs(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS ix_agent_runs_created_id
                    ON agent_runs(created_at DESC, id DESC);

                CREATE TABLE IF NOT EXISTS agent_run_auto_retries (
                    root_run_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL UNIQUE REFERENCES agent_runs(id) ON DELETE CASCADE,
                    enabled INTEGER NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_credit_cost INTEGER,
                    retry_after REAL NOT NULL DEFAULT 0,
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS ix_agent_run_auto_retries_ready
                    ON agent_run_auto_retries(retry_after) WHERE enabled = 1;

                CREATE TABLE IF NOT EXISTS shots (
                    id TEXT PRIMARY KEY,
                    run_id TEXT REFERENCES agent_runs(id) ON DELETE CASCADE,
                    status TEXT NOT NULL,
                    account_id TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_shots_run
                    ON shots(run_id);
                CREATE INDEX IF NOT EXISTS ix_shots_status_updated
                    ON shots(status, updated_at DESC);

                -- Legacy manual review requests. Nothing writes here any more; the table stays
                -- for history and for the paid director tier check in billing_service.
                CREATE TABLE IF NOT EXISTS recharge_requests (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                    user_email TEXT NOT NULL COLLATE NOCASE,
                    package_id TEXT NOT NULL,
                    credits INTEGER NOT NULL,
                    price_cny REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL,
                    handled_at REAL,
                    handled_by TEXT,
                    admin_note TEXT,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_recharge_requests_status_created
                    ON recharge_requests(status, created_at DESC);
                CREATE INDEX IF NOT EXISTS ix_recharge_requests_user_created
                    ON recharge_requests(user_id, created_at DESC);
                CREATE UNIQUE INDEX IF NOT EXISTS ux_recharge_requests_pending_user_package
                    ON recharge_requests(user_id, package_id)
                    WHERE status = 'pending';

                CREATE TABLE IF NOT EXISTS recharge_code_batches (
                    id TEXT PRIMARY KEY,
                    package_id TEXT NOT NULL,
                    package_label TEXT NOT NULL,
                    credits INTEGER NOT NULL CHECK (credits > 0),
                    price_fen INTEGER NOT NULL CHECK (price_fen > 0),
                    created_at REAL NOT NULL,
                    created_by TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS recharge_codes (
                    id TEXT PRIMARY KEY,
                    batch_id TEXT NOT NULL REFERENCES recharge_code_batches(id) ON DELETE RESTRICT,
                    code_digest TEXT NOT NULL UNIQUE,
                    redeemed_at REAL,
                    redeemed_by TEXT,
                    revoked_at REAL,
                    revoked_by TEXT,
                    CHECK (redeemed_at IS NULL OR revoked_at IS NULL)
                );

                CREATE INDEX IF NOT EXISTS ix_recharge_codes_batch ON recharge_codes(batch_id);
                CREATE INDEX IF NOT EXISTS ix_recharge_codes_redeemed_by
                    ON recharge_codes(redeemed_by) WHERE redeemed_at IS NOT NULL;

                CREATE TABLE IF NOT EXISTS first_trial_checkout_slots (
                    code_id TEXT PRIMARY KEY REFERENCES recharge_codes(id) ON DELETE RESTRICT,
                    product_url TEXT NOT NULL UNIQUE,
                    purchase_pass TEXT NOT NULL,
                    user_id TEXT UNIQUE REFERENCES users(id) ON DELETE RESTRICT,
                    active_at REAL,
                    assigned_at REAL
                );

                CREATE TABLE IF NOT EXISTS notifications (
                    id TEXT PRIMARY KEY,
                    event_key TEXT NOT NULL UNIQUE,
                    recipient_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    type TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'info',
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    action_path TEXT,
                    entity_id TEXT,
                    created_at REAL NOT NULL,
                    read_at REAL,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_notifications_recipient_created
                    ON notifications(recipient_user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS ix_notifications_recipient_unread
                    ON notifications(recipient_user_id, read_at, created_at DESC);
                CREATE INDEX IF NOT EXISTS ix_notifications_recipient_banners
                    ON notifications(recipient_user_id, created_at, id)
                    WHERE type = 'admin_banner' AND json_extract(payload, '$.bannerDismissedAt') IS NULL;
                CREATE INDEX IF NOT EXISTS ix_notifications_banner_batch
                    ON notifications(COALESCE(entity_id, id), created_at, id)
                    WHERE type = 'admin_banner';

                CREATE TABLE IF NOT EXISTS notification_deliveries (
                    id TEXT PRIMARY KEY,
                    event_key TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at REAL NOT NULL,
                    last_error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    sent_at REAL,
                    payload TEXT NOT NULL,
                    UNIQUE(event_key, channel)
                );

                CREATE INDEX IF NOT EXISTS ix_notification_deliveries_due
                    ON notification_deliveries(status, next_attempt_at);

                CREATE TABLE IF NOT EXISTS uploaded_references (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    path TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_uploaded_references_user_created
                    ON uploaded_references(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS jimeng_accounts (
                    id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    login_state TEXT NOT NULL DEFAULT 'not_logged_in',
                    health_state TEXT NOT NULL DEFAULT 'offline',
                    region TEXT NOT NULL DEFAULT 'cn',
                    backend TEXT NOT NULL DEFAULT 'legacy',
                    max_concurrency INTEGER NOT NULL DEFAULT 1,
                    token_pool_file TEXT NOT NULL,
                    home_dir TEXT NOT NULL,
                    token_count INTEGER NOT NULL DEFAULT 0,
                    total_credit INTEGER,
                    last_error TEXT,
                    last_login_at REAL,
                    last_health_at REAL,
                    last_used_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_jimeng_accounts_enabled_health
                    ON jimeng_accounts(enabled, login_state, health_state, updated_at DESC);

                CREATE TABLE IF NOT EXISTS jimeng_account_events (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES jimeng_accounts(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL,
                    actor TEXT,
                    message TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_jimeng_account_events_account_created
                    ON jimeng_account_events(account_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS jimeng_account_leases (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES jimeng_accounts(id) ON DELETE CASCADE,
                    run_id TEXT NOT NULL,
                    scene_id TEXT NOT NULL,
                    acquired_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    payload TEXT NOT NULL,
                    UNIQUE(run_id, scene_id)
                );

                CREATE INDEX IF NOT EXISTS ix_jimeng_account_leases_account_expiry
                    ON jimeng_account_leases(account_id, expires_at);

                CREATE TABLE IF NOT EXISTS studio_agent_conversations (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    message_count INTEGER NOT NULL DEFAULT 0,
                    messages TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_studio_agent_conversations_user_updated
                    ON studio_agent_conversations(user_id, updated_at DESC);

                -- Changes the assistant proposes (generation plans, cancel/delete
                -- requests). They only run after the user approves them.
                CREATE TABLE IF NOT EXISTS studio_agent_actions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    conversation_id TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_studio_agent_actions_user_status
                    ON studio_agent_actions(user_id, status);
                CREATE INDEX IF NOT EXISTS ix_studio_agent_actions_status
                    ON studio_agent_actions(status, kind);
                CREATE INDEX IF NOT EXISTS ix_studio_agent_actions_conversation
                    ON studio_agent_actions(user_id, conversation_id, kind, created_at DESC, id DESC);

                CREATE TABLE IF NOT EXISTS studio_director_receipts (
                    request_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    conversation_id TEXT NOT NULL,
                    brief_digest TEXT NOT NULL,
                    message_digest TEXT NOT NULL,
                    action_id TEXT REFERENCES studio_agent_actions(id) ON DELETE CASCADE,
                    run_id TEXT,
                    retry_request_id TEXT,
                    retry_shot INTEGER,
                    response_saved INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS ix_director_receipts_brief
                    ON studio_director_receipts(user_id, conversation_id, brief_digest);
                CREATE INDEX IF NOT EXISTS ix_director_receipts_message
                    ON studio_director_receipts(user_id, conversation_id, message_digest);

                CREATE TABLE IF NOT EXISTS studio_inspiration_reports (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    reference_id TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT '',
                    payload TEXT NOT NULL,
                    result TEXT,
                    error TEXT NOT NULL DEFAULT '',
                    lease_until REAL NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ix_inspiration_user_created
                    ON studio_inspiration_reports(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS ix_inspiration_queue
                    ON studio_inspiration_reports(status, lease_until, created_at);
                CREATE INDEX IF NOT EXISTS ix_inspiration_active_reference
                    ON studio_inspiration_reports(reference_id) WHERE status IN ('queued', 'running');

                CREATE TABLE IF NOT EXISTS schema_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                -- Recent sign-ins shown in the personal centre (newest kept per user).
                CREATE TABLE IF NOT EXISTS user_login_events (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    method TEXT NOT NULL,
                    ip TEXT NOT NULL,
                    user_agent TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ix_user_login_events_user_created
                    ON user_login_events(user_id, created_at DESC);

                """
            )
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(studio_agent_conversations)")}
            if "reasoning_effort" not in columns:
                connection.execute("ALTER TABLE studio_agent_conversations ADD COLUMN reasoning_effort TEXT NOT NULL DEFAULT 'high'")
            if "video_mode" not in columns:
                connection.execute("ALTER TABLE studio_agent_conversations ADD COLUMN video_mode TEXT NOT NULL DEFAULT 'preset'")
            if "model_choice" not in columns:
                connection.execute("ALTER TABLE studio_agent_conversations ADD COLUMN model_choice TEXT NOT NULL DEFAULT 'normal'")
            if "title_customized" not in columns:
                connection.execute("ALTER TABLE studio_agent_conversations ADD COLUMN title_customized INTEGER NOT NULL DEFAULT 0")
            if "pinned_at" not in columns:
                connection.execute("ALTER TABLE studio_agent_conversations ADD COLUMN pinned_at REAL")
            if "execution_mode" not in columns:
                connection.execute("ALTER TABLE studio_agent_conversations ADD COLUMN execution_mode TEXT")
            self._mark_legacy_users_email_verified(connection)
        self._migrate_upload_metadata()
        self._migrate_history_index()
        with self.transaction() as connection:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(agent_runs)")}
            if "retry_revision" not in columns:
                # Keep the switch revision separate from progress snapshots.
                # Previously stopped jobs cannot accept an unversioned replay.
                connection.execute("ALTER TABLE agent_runs ADD COLUMN retry_revision INTEGER NOT NULL DEFAULT 0")
                connection.execute("""UPDATE agent_runs SET retry_revision=1 WHERE id IN (
                    SELECT root_run_id FROM agent_run_auto_retries UNION SELECT run_id FROM agent_run_auto_retries
                )""")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(studio_director_receipts)")}
            if "retry_request_id" not in columns:
                connection.execute("ALTER TABLE studio_director_receipts ADD COLUMN retry_request_id TEXT")
            if "retry_shot" not in columns:
                connection.execute("ALTER TABLE studio_director_receipts ADD COLUMN retry_shot INTEGER")
            connection.execute("""CREATE INDEX IF NOT EXISTS ix_director_receipts_retry
                                  ON studio_director_receipts(retry_request_id) WHERE retry_request_id IS NOT NULL""")
            self._backfill_retired_conversations(connection)
            self._backfill_user_activity(connection)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(studio_inspiration_reports)")}
            if "stage" not in columns:
                connection.execute("ALTER TABLE studio_inspiration_reports ADD COLUMN stage TEXT NOT NULL DEFAULT ''")
            connection.execute('''CREATE TABLE IF NOT EXISTS studio_conversation_views (
                conversation_id TEXT PRIMARY KEY REFERENCES studio_agent_conversations(id) ON DELETE CASCADE,
                source_updated_at REAL NOT NULL, message_count INTEGER NOT NULL, context_usage TEXT NOT NULL
            )''')
            connection.execute('''CREATE TABLE IF NOT EXISTS studio_conversation_ui_messages (
                conversation_id TEXT NOT NULL REFERENCES studio_agent_conversations(id) ON DELETE CASCADE,
                sequence INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(conversation_id,sequence)
            )''')
            if connection.execute('PRAGMA user_version').fetchone()[0] < 12:
                connection.execute('PRAGMA user_version=12')
        with self.transaction() as connection:
            # Jobs handed to external pull-based workers (home-PC ComfyUI).
            connection.execute('''CREATE TABLE IF NOT EXISTS worker_jobs (
                id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                run_id TEXT NOT NULL,
                scene_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                template TEXT NOT NULL,
                status TEXT NOT NULL,
                worker_id TEXT,
                progress INTEGER NOT NULL DEFAULT 0,
                stage TEXT,
                params TEXT NOT NULL,
                inputs TEXT NOT NULL,
                result_path TEXT,
                error TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                claimed_at REAL,
                progress_at REAL
            )''')
            connection.execute(
                'CREATE INDEX IF NOT EXISTS ix_worker_jobs_provider_status ON worker_jobs(provider, status, created_at)'
            )
            connection.execute('CREATE INDEX IF NOT EXISTS ix_worker_jobs_scene ON worker_jobs(run_id, scene_id)')
            connection.execute('''CREATE TABLE IF NOT EXISTS operating_expenses (
                id TEXT PRIMARY KEY,
                expense_date TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                amount_fen INTEGER NOT NULL CHECK (amount_fen > 0),
                created_at REAL NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                voided_at REAL
            )''')
            connection.execute('''CREATE INDEX IF NOT EXISTS ix_operating_expenses_date
                ON operating_expenses(expense_date, created_at) WHERE voided_at IS NULL''')
            connection.execute('''CREATE INDEX IF NOT EXISTS ix_credit_transactions_recharge_created
                ON credit_transactions(created_at) WHERE type = 'recharge' ''')
            connection.execute('''CREATE TABLE IF NOT EXISTS operating_expense_rules (
                id TEXT PRIMARY KEY,
                first_date TEXT NOT NULL,
                next_date TEXT,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                amount_fen INTEGER NOT NULL CHECK (amount_fen > 0),
                stopped_at REAL
            )''')
            connection.execute('''CREATE INDEX IF NOT EXISTS ix_operating_expense_rules_due
                ON operating_expense_rules(next_date) WHERE stopped_at IS NULL''')
            columns = {row['name'] for row in connection.execute('PRAGMA table_info(operating_expenses)')}
            if 'recurring_rule_id' not in columns:
                connection.execute('''ALTER TABLE operating_expenses ADD COLUMN recurring_rule_id TEXT
                    REFERENCES operating_expense_rules(id)''')
            if connection.execute('PRAGMA user_version').fetchone()[0] < 15:
                connection.execute('PRAGMA user_version=15')
            connection.execute('''CREATE TABLE IF NOT EXISTS user_totp_mfa (
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                secret_enc TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0,
                recovery_hashes_json TEXT NOT NULL DEFAULT '[]',
                last_used_step INTEGER,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )''')
            # Computers a user connected for 「我的 agent」. Only the token's hash
            # is kept; conversations stay on the user's computer.
            connection.execute('''CREATE TABLE IF NOT EXISTS local_agent_bridges (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                platform TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL
            )''')

    def _migrate_history_index(self) -> None:
        with self.transaction() as connection:
            # Names for history groups: output folders the user created
            # (``folder:<id>``) and renamed AI 导演 groups.
            connection.execute('''CREATE TABLE IF NOT EXISTS history_folders (
                user_id TEXT NOT NULL, group_key TEXT NOT NULL, name TEXT NOT NULL,
                created_at REAL NOT NULL, updated_at REAL NOT NULL,
                PRIMARY KEY (user_id, group_key)
            )''')
            index_existed = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_run_history'"
            ).fetchone() is not None
            connection.execute('''CREATE TABLE IF NOT EXISTS agent_run_history (
                run_id TEXT PRIMARY KEY REFERENCES agent_runs(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL, group_key TEXT NOT NULL, action_id TEXT,
                shot_index INTEGER NOT NULL DEFAULT 0, attempt INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL, status TEXT NOT NULL, idea TEXT NOT NULL,
                media_type TEXT NOT NULL DEFAULT 'video', retry_root_id TEXT
            )''')
            connection.execute('CREATE INDEX IF NOT EXISTS ix_history_user_group ON agent_run_history(user_id, group_key, created_at DESC, run_id DESC)')
            connection.execute('CREATE INDEX IF NOT EXISTS ix_history_user_created ON agent_run_history(user_id, created_at DESC, run_id DESC)')
            columns = {row['name'] for row in connection.execute('PRAGMA table_info(agent_run_history)')}
            if 'media_type' not in columns:
                connection.execute("ALTER TABLE agent_run_history ADD COLUMN media_type TEXT NOT NULL DEFAULT 'video'")
                connection.execute("DELETE FROM schema_metadata WHERE key='history-index-v2'")
            if 'retry_root_id' not in columns:
                connection.execute("ALTER TABLE agent_run_history ADD COLUMN retry_root_id TEXT")
            # v2: runs made directly in the workspace are grouped by output folder.
            if not index_existed or connection.execute("SELECT 1 FROM schema_metadata WHERE key='history-index-v2'").fetchone() is None:
                connection.execute('DELETE FROM agent_run_history')
                cursor = connection.execute('SELECT * FROM agent_runs')
                while True:
                    batch = cursor.fetchmany(500)
                    if not batch:
                        break
                    for row in batch:
                        self._index_history_run(connection, self._decode_agent_run(row))
                connection.execute("INSERT OR REPLACE INTO schema_metadata(key,value,updated_at) VALUES('history-index-v2','true',?)", (time.time(),))
            elif 'retry_root_id' not in columns:
                connection.execute("""UPDATE agent_run_history SET retry_root_id = (
                    SELECT json_extract(payload, '$.autoRetryRootId') FROM agent_runs
                    WHERE agent_runs.id = agent_run_history.run_id
                ) WHERE action_id IS NULL""")
            if connection.execute('PRAGMA user_version').fetchone()[0] < 11:
                connection.execute('PRAGMA user_version = 11')

    @staticmethod
    def _index_history_run(connection, payload) -> None:
        if payload.get('creationMode', 'single') != 'single':
            connection.execute('DELETE FROM agent_run_history WHERE run_id=?', (payload['id'],))
            return
        match = PLAN_RUN_KEY.fullmatch(payload.get('idempotencyKey') or '')
        action_id, shot_index, attempt = (match[1], int(match[2]), int(match[3] or 0)) if match else (None, 0, 0)
        retry_root = payload.get('autoRetryRootId')
        if match and match[0].startswith("studio-single:"):
            # Direct director tasks still belong to the user's chosen folder.
            # Group all their attempts under the stable tracking action.
            retry_root, action_id = action_id, None
        # Direct runs live in the output folder chosen at submission.
        folder_key = payload.get('folderKey') or ''
        group_key = folder_key if HISTORY_FOLDER_KEY.fullmatch(folder_key) else UNFILED_FOLDER_KEY
        if action_id:
            action = connection.execute('SELECT conversation_id FROM studio_agent_actions WHERE id=? AND user_id=?', (action_id, payload['userId'])).fetchone()
            group_key = 'conversation:' + action['conversation_id'] if action else 'plan:' + action_id
        connection.execute('''INSERT INTO agent_run_history(
            run_id,user_id,group_key,action_id,shot_index,attempt,created_at,status,idea,media_type,retry_root_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET
            group_key=excluded.group_key,action_id=excluded.action_id,shot_index=excluded.shot_index,
            attempt=excluded.attempt,status=excluded.status,idea=excluded.idea,media_type=excluded.media_type,
            retry_root_id=excluded.retry_root_id''',
            (payload['id'], payload['userId'], group_key, action_id, shot_index, attempt,
             payload['createdAt'], payload['status'], payload.get('idea') or '',
             payload.get('mediaType') or ('image' if 'image' in (payload.get('taskType') or '') and 'video' not in payload.get('taskType', '') else 'video'),
             retry_root if not action_id else None))

    def _migrate_upload_metadata(self) -> None:
        with self.transaction() as connection:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(uploaded_references)")}
            for name, spec in {
                "size_bytes": "INTEGER NOT NULL DEFAULT 0",
                "content_sha256": "TEXT", "upload_key": "TEXT", "upload_scope": "TEXT",
            }.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE uploaded_references ADD COLUMN {name} {spec}")
            marker = connection.execute("SELECT value FROM schema_metadata WHERE key = 'upload-size-backfill-v1'").fetchone()
            if marker is None:
                for row in connection.execute("SELECT id, path, payload FROM uploaded_references").fetchall():
                    path = Path(row["path"])
                    size = path.stat().st_size if path.is_file() else 0
                    payload = _json_load(row["payload"])
                    payload["sizeBytes"] = size
                    connection.execute("UPDATE uploaded_references SET size_bytes = ?, payload = ? WHERE id = ?",
                                       (size, _json_dump(payload), row["id"]))
                connection.execute("INSERT INTO schema_metadata(key,value,updated_at) VALUES('upload-size-backfill-v1','true',?)", (time.time(),))
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_upload_idempotency ON uploaded_references(user_id, upload_scope, upload_key) WHERE upload_key IS NOT NULL")
            if connection.execute("PRAGMA user_version").fetchone()[0] < 10:
                connection.execute("PRAGMA user_version = 10")

    @staticmethod
    def _mark_legacy_users_email_verified(connection: sqlite3.Connection) -> None:
        """One-time migration: every account predating email verification is trusted."""
        migration_key = "email-verification-legacy-backfill-v1"
        marker = connection.execute(
            "SELECT value FROM schema_metadata WHERE key = ?",
            (migration_key,),
        ).fetchone()
        if marker is not None:
            return

        for row in connection.execute("SELECT id, created_at, payload FROM users"):
            payload = _json_load(row["payload"])
            if payload.get("emailVerifiedAt") is not None:
                continue
            payload["emailVerifiedAt"] = float(row["created_at"])
            connection.execute(
                "UPDATE users SET payload = ? WHERE id = ?",
                (_json_dump(payload), row["id"]),
            )

        now = time.time()
        connection.execute(
            """
            INSERT INTO schema_metadata(key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (migration_key, _json_dump({"completedAt": now}), now),
        )

    def database_info(self) -> Dict[str, Any]:
        with self.connection() as connection:
            return {
                "journal_mode": connection.execute("PRAGMA journal_mode").fetchone()[0],
                "synchronous": connection.execute("PRAGMA synchronous").fetchone()[0],
                "foreign_keys": connection.execute("PRAGMA foreign_keys").fetchone()[0],
                "busy_timeout": connection.execute("PRAGMA busy_timeout").fetchone()[0],
                "user_version": connection.execute("PRAGMA user_version").fetchone()[0],
            }

    # Users

    def upsert_user(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        user_id = _required_text(normalized, "id")
        email = _required_text(normalized, "email").lower()
        credit_balance = int(_pick(normalized, "creditBalance", "credit_balance", default=0))
        role = _optional_text(normalized, "role") or "user"
        status = _optional_text(normalized, "status") or "active"
        now = time.time()
        created_at = float(_pick(normalized, "createdAt", "created_at", default=now))
        updated_at = float(_pick(normalized, "updatedAt", "updated_at", default=now))
        normalized.update(
            {
                "id": user_id,
                "email": email,
                "creditBalance": credit_balance,
                "role": role,
                "status": status,
                "createdAt": created_at,
                "updatedAt": updated_at,
            }
        )

        with self._write_scope(connection) as active_connection:
            existing_email = active_connection.execute(
                """SELECT id, role, status, COALESCE(json_extract(payload, '$.tokenVersion'), 0) AS tv
                   FROM users WHERE email = ? COLLATE NOCASE""",
                (email,),
            ).fetchone()
            if existing_email is not None and existing_email["id"] != user_id:
                raise IdempotencyConflictError(f"Email {email} already belongs to another user")
            if (not existing_email or existing_email["role"] != role or existing_email["status"] != status
                    or existing_email["tv"] != normalized.get("tokenVersion", 0)):
                self._mark_session_write(active_connection, user_id)
            active_connection.execute(
                """
                INSERT INTO users (
                    id, email, credit_balance, role, status, created_at, updated_at, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    email = excluded.email,
                    credit_balance = excluded.credit_balance,
                    role = excluded.role,
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    payload = excluded.payload
                """,
                (
                    user_id,
                    email,
                    credit_balance,
                    role,
                    status,
                    created_at,
                    updated_at,
                    _json_dump(normalized),
                ),
            )
            return self._get_user_from_connection(active_connection, user_id=user_id)

    def _get_user_from_connection(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: Optional[str] = None,
        email: Optional[str] = None,
    ) -> Dict[str, Any]:
        if user_id:
            row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        elif email:
            row = connection.execute(
                "SELECT * FROM users WHERE email = ? COLLATE NOCASE",
                (email.lower(),),
            ).fetchone()
        else:
            raise ValueError("user_id or email is required")
        if row is None:
            raise RecordNotFoundError("User not found")
        return self._decode_user(row)

    @staticmethod
    def _decode_user(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "email": row["email"],
                "creditBalance": row["credit_balance"],
                "role": row["role"],
                "status": row["status"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
            }
        )
        return payload

    def get_user(
        self,
        *,
        user_id: Optional[str] = None,
        email: Optional[str] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        if connection is not None:
            return self._get_user_from_connection(connection, user_id=user_id, email=email)
        with self.connection() as owned_connection:
            return self._get_user_from_connection(owned_connection, user_id=user_id, email=email)

    @staticmethod
    def _backfill_user_activity(connection: sqlite3.Connection) -> None:
        if connection.execute("SELECT 1 FROM schema_metadata WHERE key = 'user-activity-v1'").fetchone():
            return
        # Direct submissions are evidence of activity. Completion times and
        # automated retries or director plans can advance in the background.
        connection.execute("""
            WITH last_submissions AS MATERIALIZED (
                SELECT id, (
                    SELECT created_at FROM agent_run_history
                    WHERE user_id = users.id AND action_id IS NULL AND retry_root_id IS NULL
                    ORDER BY created_at DESC, run_id DESC LIMIT 1
                ) AS submitted_at
                FROM users
            )
            UPDATE users SET payload = json_set(payload, '$.lastActiveAt', submitted_at)
            FROM last_submissions
            WHERE users.id = last_submissions.id
                AND submitted_at > MAX(
                    COALESCE(CAST(json_extract(payload, '$.lastActiveAt') AS REAL), 0),
                    COALESCE(CAST(json_extract(payload, '$.lastLoginAt') AS REAL), 0)
                )
        """)
        connection.execute(
            "INSERT INTO schema_metadata (key, value, updated_at) VALUES ('user-activity-v1', 'true', ?)",
            (time.time(),),
        )

    def record_user_activity(self, user_id: str, *, observed_at: float, since: float, token_version: int) -> bool:
        """Advance activity once per interval, without overwriting other user data."""
        with self.connection() as connection:
            result = connection.execute("""
                UPDATE users SET payload = json_set(payload, '$.lastActiveAt', ?)
                WHERE id = ? AND status = 'active'
                    AND COALESCE(CAST(json_extract(payload, '$.tokenVersion') AS INTEGER), 0) = ?
                    AND MAX(
                        COALESCE(CAST(json_extract(payload, '$.lastActiveAt') AS REAL), 0),
                        COALESCE(CAST(json_extract(payload, '$.lastLoginAt') AS REAL), 0)
                    ) <= ?
            """, (observed_at, user_id, token_version, since))
            return result.rowcount == 1

    def update_user_metadata(
        self, user_id: str, *, changes: Optional[Mapping[str, Any]] = None,
        increments: Sequence[str] = (), expected_password_hash: Optional[str] = None,
        require_active: bool = False,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        """Patch non-financial fields against the latest row under one write lock."""
        changes = dict(changes or {})
        allowed = {"name", "passwordHash", "lastLoginAt", "avatarUrl", "avatarUpdatedAt", "settings"}
        if set(changes) - allowed or set(increments) - {"loginCount", "tokenVersion"}:
            raise ValueError("User metadata updates cannot modify protected fields")
        with self._write_scope(connection) as active_connection:
            user = self._get_user_from_connection(active_connection, user_id=user_id)
            if require_active and user.get("status") != "active":
                raise UserUpdateConflictError("账号状态已变更，请重新登录")
            if expected_password_hash is not None and user.get("passwordHash") != expected_password_hash:
                raise UserUpdateConflictError("密码已被其他请求更新，请重新验证后重试")
            if changes.get("lastLoginAt") is not None:
                changes["lastLoginAt"] = max(float(user.get("lastLoginAt") or 0), changes["lastLoginAt"])
            user.update(changes)
            for field in set(increments):
                user[field] = int(user.get(field) or 0) + 1
            if "tokenVersion" in increments:
                self._mark_session_write(active_connection, user_id)
            user["updatedAt"] = time.time()
            active_connection.execute(
                "UPDATE users SET payload = ?, updated_at = ? WHERE id = ?",
                (_json_dump(user), user["updatedAt"], user_id),
            )
            return self._get_user_from_connection(active_connection, user_id=user_id)

    def record_login_event(
        self, user_id: str, *, method: str, ip: str, user_agent: str, keep: int = 30,
        logged_in_at: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Store one sign-in and keep only the newest ``keep`` for the user."""
        event = {
            "id": f"login-{uuid.uuid4().hex}", "userId": user_id, "method": method[:16],
            "ip": ip[:64], "userAgent": user_agent[:300],
            "createdAt": time.time() if logged_in_at is None else logged_in_at,
        }
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO user_login_events(id, user_id, method, ip, user_agent, created_at) VALUES (?,?,?,?,?,?)",
                (event["id"], user_id, event["method"], event["ip"], event["userAgent"], event["createdAt"]),
            )
            connection.execute(
                """DELETE FROM user_login_events WHERE user_id = ? AND id NOT IN (
                       SELECT id FROM user_login_events WHERE user_id = ? ORDER BY created_at DESC LIMIT ?)""",
                (user_id, user_id, keep),
            )
        return event

    def list_login_events(self, user_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        with self.connection() as connection:
            return [
                {"id": row["id"], "method": row["method"], "ip": row["ip"],
                 "userAgent": row["user_agent"], "createdAt": row["created_at"]}
                for row in connection.execute(
                    "SELECT * FROM user_login_events WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit),
                )
            ]

    def get_creation_usage(self, user_id: str, since: float) -> Dict[str, Dict[str, int]]:
        """Finished outputs and net credits spent, all time and since ``since``.

        Videos count finished runs; images count delivered pictures (a run can
        return several). Credits are generation debits minus their refunds.
        """
        usage = {"month": {"videos": 0, "images": 0, "creditsSpent": 0},
                 "total": {"videos": 0, "images": 0, "creditsSpent": 0}}
        with self.connection() as connection:
            rows = connection.execute(
                """SELECT created_at,
                          COALESCE(json_extract(payload, '$.mediaType'), 'video') AS media,
                          COALESCE(json_array_length(json_extract(payload, '$.scenes[0].mediaUrls')), 0) AS outputs
                   FROM agent_runs WHERE user_id = ? AND status = 'completed'""",
                (user_id,),
            )
            for row in rows:
                key, amount = ("images", max(int(row["outputs"]), 1)) if row["media"] == "image" else ("videos", 1)
                usage["total"][key] += amount
                if row["created_at"] >= since:
                    usage["month"][key] += amount
            spent = connection.execute(
                """SELECT COALESCE(SUM(amount), 0) AS total,
                          COALESCE(SUM(CASE WHEN created_at >= ? THEN amount ELSE 0 END), 0) AS month
                   FROM credit_transactions WHERE user_id = ? AND type IN ('debit', 'refund')""",
                (since, user_id),
            ).fetchone()
        usage["total"]["creditsSpent"] = max(0, -int(spent["total"]))
        usage["month"]["creditsSpent"] = max(0, -int(spent["month"]))
        return usage

    def get_upload_usage(self, user_id: str) -> Dict[str, int]:
        with self.connection() as connection:
            row = connection.execute(
                """SELECT
                       COALESCE(SUM(CASE WHEN COALESCE(json_extract(payload, '$.inLibrary'),0) = 1 THEN size_bytes END), 0) AS library_bytes,
                       COALESCE(SUM(CASE WHEN COALESCE(json_extract(payload, '$.inLibrary'),0) = 1 THEN 1 ELSE 0 END), 0) AS library_count,
                       COALESCE(SUM(size_bytes), 0) AS total_bytes
                   FROM uploaded_references WHERE user_id = ?""",
                (user_id,),
            ).fetchone()
        return {"libraryBytes": int(row["library_bytes"]), "libraryCount": int(row["library_count"]),
                "totalBytes": int(row["total_bytes"])}

    def update_user_role(
        self,
        user_id: str,
        role: str,
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        """Atomically update a user's role column and JSON payload without touching balances."""
        normalized_role = str(role or "").strip()
        if normalized_role not in {"user", "admin", "super_admin"}:
            raise ValueError(f"Unsupported user role: {role}")
        with self._write_scope(connection) as active_connection:
            user = self._get_user_from_connection(active_connection, user_id=user_id)
            updated_at = time.time()
            user["role"] = normalized_role
            self._mark_session_write(active_connection, user_id)
            user["updatedAt"] = updated_at
            active_connection.execute(
                "UPDATE users SET role = ?, payload = ?, updated_at = ? WHERE id = ?",
                (normalized_role, _json_dump(user), updated_at, user_id),
            )
            return self._get_user_from_connection(active_connection, user_id=user_id)

    def ensure_sole_super_admin(self, email: str) -> Optional[Dict[str, Any]]:
        """Promote ``email`` to ``super_admin`` and demote any other ``super_admin`` to ``admin``."""
        normalized_email = str(email or "").strip().lower()
        if not normalized_email:
            return None
        with self.transaction() as connection:
            now = time.time()
            stray_rows = connection.execute(
                "SELECT * FROM users WHERE role = 'super_admin' AND email != ? COLLATE NOCASE",
                (normalized_email,),
            ).fetchall()
            for row in stray_rows:
                stray_user = self._decode_user(row)
                stray_user["role"] = "admin"
                self._mark_session_write(connection, stray_user["id"])
                stray_user["updatedAt"] = now
                connection.execute(
                    "UPDATE users SET role = 'admin', payload = ?, updated_at = ? WHERE id = ?",
                    (_json_dump(stray_user), now, stray_user["id"]),
                )
            try:
                target = self._get_user_from_connection(connection, email=normalized_email)
            except RecordNotFoundError:
                return None
            if target.get("role") != "super_admin":
                target["role"] = "super_admin"
                self._mark_session_write(connection, target["id"])
                target["updatedAt"] = now
                connection.execute(
                    "UPDATE users SET role = 'super_admin', payload = ?, updated_at = ? WHERE id = ?",
                    (_json_dump(target), now, target["id"]),
                )
                return self._get_user_from_connection(connection, user_id=target["id"])
            return target

    def list_users(
        self,
        *,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        parameters: List[Any] = []
        if status:
            clauses.append("status = ?")
            parameters.append(status)
        sql = "SELECT * FROM users"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(0, int(limit)))
        if connection is not None:
            return [self._decode_user(row) for row in connection.execute(sql, parameters)]
        with self.connection() as owned_connection:
            return [self._decode_user(row) for row in owned_connection.execute(sql, parameters)]

    # Email verification challenges

    @staticmethod
    def _decode_email_verification_challenge(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "email": row["email"],
                "purpose": row["purpose"],
                "codeDigest": row["code_digest"],
                "expiresAt": row["expires_at"],
                "attemptCount": row["attempt_count"],
                "maxAttempts": row["max_attempts"],
                "consumedAt": row["consumed_at"],
                "createdAt": row["created_at"],
                "lastSentAt": row["last_sent_at"],
                "requestIpHash": row["request_ip_hash"],
            }
        )
        return payload

    def create_email_verification_challenge(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        challenge_id = _required_text(normalized, "id")
        email = _required_text(normalized, "email").lower()
        purpose = _required_text(normalized, "purpose")
        code_digest = _required_text(normalized, "codeDigest", "code_digest")
        request_ip_hash = _required_text(normalized, "requestIpHash", "request_ip_hash")
        now = time.time()
        created_at = float(_pick(normalized, "createdAt", "created_at", default=now))
        last_sent_at = float(_pick(normalized, "lastSentAt", "last_sent_at", default=created_at))
        expires_at = float(_pick(normalized, "expiresAt", "expires_at"))
        max_attempts = int(_pick(normalized, "maxAttempts", "max_attempts", default=5))
        normalized.update(
            {
                "id": challenge_id,
                "email": email,
                "purpose": purpose,
                "codeDigest": code_digest,
                "expiresAt": expires_at,
                "attemptCount": 0,
                "maxAttempts": max_attempts,
                "consumedAt": None,
                "createdAt": created_at,
                "lastSentAt": last_sent_at,
                "requestIpHash": request_ip_hash,
            }
        )

        with self._write_scope(connection) as active_connection:
            active_connection.execute(
                """
                UPDATE email_verification_challenges
                SET consumed_at = ?
                WHERE email = ? COLLATE NOCASE
                  AND purpose = ?
                  AND consumed_at IS NULL
                """,
                (created_at, email, purpose),
            )
            active_connection.execute(
                """
                INSERT INTO email_verification_challenges (
                    id, email, purpose, code_digest, expires_at, attempt_count,
                    max_attempts, consumed_at, created_at, last_sent_at,
                    request_ip_hash, payload
                ) VALUES (?, ?, ?, ?, ?, 0, ?, NULL, ?, ?, ?, ?)
                """,
                (
                    challenge_id,
                    email,
                    purpose,
                    code_digest,
                    expires_at,
                    max_attempts,
                    created_at,
                    last_sent_at,
                    request_ip_hash,
                    _json_dump(normalized),
                ),
            )
            row = active_connection.execute(
                "SELECT * FROM email_verification_challenges WHERE id = ?",
                (challenge_id,),
            ).fetchone()
            return self._decode_email_verification_challenge(row)

    def get_email_verification_challenge(
        self,
        challenge_id: str,
        *,
        email: Optional[str] = None,
        purpose: Optional[str] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        clauses = ["id = ?"]
        parameters: List[Any] = [challenge_id]
        if email is not None:
            clauses.append("email = ? COLLATE NOCASE")
            parameters.append(email.lower())
        if purpose is not None:
            clauses.append("purpose = ?")
            parameters.append(purpose)
        sql = "SELECT * FROM email_verification_challenges WHERE " + " AND ".join(clauses)
        if connection is not None:
            row = connection.execute(sql, parameters).fetchone()
        else:
            with self.connection() as owned_connection:
                row = owned_connection.execute(sql, parameters).fetchone()
        return self._decode_email_verification_challenge(row) if row is not None else None

    def latest_email_verification_challenge(
        self,
        *,
        email: str,
        purpose: str,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        sql = """
            SELECT * FROM email_verification_challenges
            WHERE email = ? COLLATE NOCASE
              AND purpose = ?
              AND consumed_at IS NULL
            ORDER BY created_at DESC
            LIMIT 1
        """
        parameters = (email.lower(), purpose)
        if connection is not None:
            row = connection.execute(sql, parameters).fetchone()
        else:
            with self.connection() as owned_connection:
                row = owned_connection.execute(sql, parameters).fetchone()
        return self._decode_email_verification_challenge(row) if row is not None else None

    def count_email_verification_challenges(
        self,
        *,
        created_after: float,
        email: Optional[str] = None,
        request_ip_hash: Optional[str] = None,
        purpose: Optional[str] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> int:
        clauses = ["created_at >= ?"]
        parameters: List[Any] = [float(created_after)]
        if email is not None:
            clauses.append("email = ? COLLATE NOCASE")
            parameters.append(email.lower())
        if request_ip_hash is not None:
            clauses.append("request_ip_hash = ?")
            parameters.append(request_ip_hash)
        if purpose is not None:
            clauses.append("purpose = ?")
            parameters.append(purpose)
        sql = "SELECT COUNT(*) FROM email_verification_challenges WHERE " + " AND ".join(clauses)
        if connection is not None:
            row = connection.execute(sql, parameters).fetchone()
        else:
            with self.connection() as owned_connection:
                row = owned_connection.execute(sql, parameters).fetchone()
        return int(row[0])

    def record_email_verification_attempt(
        self,
        challenge_id: str,
        *,
        consumed_at: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        with self._write_scope(connection) as active_connection:
            active_connection.execute(
                """
                UPDATE email_verification_challenges
                SET attempt_count = attempt_count + 1,
                    consumed_at = COALESCE(?, consumed_at)
                WHERE id = ?
                """,
                (consumed_at, challenge_id),
            )

    def record_email_verification_delivery(
        self,
        challenge_id: str,
        *,
        provider: str,
        message_id: Optional[str] = None,
        request_id: Optional[str] = None,
        delivered_at: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        with self._write_scope(connection) as active_connection:
            row = active_connection.execute(
                "SELECT payload FROM email_verification_challenges WHERE id = ?",
                (challenge_id,),
            ).fetchone()
            if row is None:
                raise RecordNotFoundError(
                    f"Email verification challenge not found: {challenge_id}"
                )
            payload = _json_load(row["payload"])
            payload.update(
                {
                    "deliveryProvider": str(provider).strip(),
                    "providerMessageId": str(message_id).strip() if message_id else None,
                    "providerRequestId": str(request_id).strip() if request_id else None,
                    "deliveredAt": (
                        float(delivered_at) if delivered_at is not None else time.time()
                    ),
                }
            )
            active_connection.execute(
                "UPDATE email_verification_challenges SET payload = ? WHERE id = ?",
                (_json_dump(payload), challenge_id),
            )

    def invalidate_email_verification_challenge(
        self,
        challenge_id: str,
        *,
        consumed_at: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        with self._write_scope(connection) as active_connection:
            active_connection.execute(
                """
                UPDATE email_verification_challenges
                SET consumed_at = COALESCE(consumed_at, ?)
                WHERE id = ?
                """,
                (consumed_at if consumed_at is not None else time.time(), challenge_id),
            )

    # Credit transactions

    @staticmethod
    def _decode_credit_transaction(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "userId": row["user_id"],
                "userEmail": row["user_email"],
                "type": row["type"],
                "amount": row["amount"],
                "balanceAfter": row["balance_after"],
                "runId": row["run_id"],
                "createdAt": row["created_at"],
            }
        )
        return payload

    def _find_credit_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        transaction_id: Optional[str] = None,
        run_id: Optional[str] = None,
        transaction_type: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        row: Optional[sqlite3.Row] = None
        if transaction_id:
            row = connection.execute(
                "SELECT * FROM credit_transactions WHERE id = ?",
                (transaction_id,),
            ).fetchone()
        if row is None and run_id and transaction_type:
            row = connection.execute(
                "SELECT * FROM credit_transactions WHERE run_id = ? AND type = ?",
                (run_id, transaction_type),
            ).fetchone()
        return self._decode_credit_transaction(row) if row is not None else None

    def append_credit_transaction(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        transaction_id = _required_text(normalized, "id")
        user_id = _required_text(normalized, "userId", "user_id")
        user_email = _required_text(normalized, "userEmail", "user_email").lower()
        transaction_type = _required_text(normalized, "type")
        amount = int(_pick(normalized, "amount"))
        balance_after = int(_pick(normalized, "balanceAfter", "balance_after"))
        run_id = _optional_text(normalized, "runId", "run_id")
        created_at = float(_pick(normalized, "createdAt", "created_at", default=time.time()))
        normalized.update(
            {
                "id": transaction_id,
                "userId": user_id,
                "userEmail": user_email,
                "type": transaction_type,
                "amount": amount,
                "balanceAfter": balance_after,
                "runId": run_id,
                "createdAt": created_at,
            }
        )

        with self._write_scope(connection) as active_connection:
            existing = self._find_credit_transaction(
                active_connection,
                transaction_id=transaction_id,
                run_id=run_id,
                transaction_type=transaction_type,
            )
            if existing is not None:
                if (
                    existing["userId"] != user_id
                    or existing["type"] != transaction_type
                    or int(existing["amount"]) != amount
                ):
                    raise IdempotencyConflictError("Credit transaction idempotency key has conflicting data")
                return existing
            active_connection.execute(
                """
                INSERT INTO credit_transactions (
                    id, user_id, user_email, type, amount, balance_after, run_id, created_at, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transaction_id,
                    user_id,
                    user_email,
                    transaction_type,
                    amount,
                    balance_after,
                    run_id,
                    created_at,
                    _json_dump(normalized),
                ),
            )
            return normalized

    def list_credit_transactions(
        self,
        *,
        user_id: Optional[str] = None,
        run_id: Optional[str] = None,
        transaction_type: Optional[str] = None,
        limit: Optional[int] = None,
        before_id: Optional[str] = None,
        funding_only: bool = False,
        connection: Optional[sqlite3.Connection] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        parameters: List[Any] = []
        for column, value in (
            ("user_id", user_id),
            ("run_id", run_id),
            ("type", transaction_type),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                parameters.append(value)
        if funding_only:
            clauses.append("type IN ('admin_grant', 'recharge')")
        if before_id is not None:
            # Resolve the marker inside the same account. Identical timestamps
            # are common on refunds, so use insertion order as the tie breaker.
            if user_id:
                clauses.append(
                    "(created_at, rowid) < (SELECT created_at, rowid FROM credit_transactions "
                    "WHERE user_id = ? AND id = ?)"
                )
                parameters.extend((user_id, before_id))
            elif funding_only:
                clauses.append("(created_at, rowid) < (SELECT created_at, rowid FROM credit_transactions WHERE id = ?)")
                parameters.append(before_id)
            else:
                raise ValueError("A ledger cursor requires a user or the admin funding view")
        sql = "SELECT * FROM credit_transactions"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, rowid DESC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(0, int(limit)))
        if connection is not None:
            return [self._decode_credit_transaction(row) for row in connection.execute(sql, parameters)]
        with self.connection() as read_connection:
            return [self._decode_credit_transaction(row) for row in read_connection.execute(sql, parameters)]


    # Agent runs and shots

    @staticmethod
    def _decode_agent_run(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "userId": row["user_id"],
                "userEmail": row["user_email"],
                "idempotencyKey": row["idempotency_key"],
                "status": row["status"],
                "stage": row["stage"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
            }
        )
        return payload

    def upsert_agent_run(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        run_id = _required_text(normalized, "id")
        user_id = _required_text(normalized, "userId", "user_id")
        user_email = _optional_text(normalized, "userEmail", "user_email")
        idempotency_key = _optional_text(normalized, "idempotencyKey", "idempotency_key")
        status = _optional_text(normalized, "status") or "queued"
        stage = _optional_text(normalized, "stage") or status
        now = time.time()
        created_at = float(_pick(normalized, "createdAt", "created_at", default=now))
        updated_at = float(_pick(normalized, "updatedAt", "updated_at", default=now))
        normalized.update(
            {
                "id": run_id,
                "userId": user_id,
                "userEmail": user_email,
                "idempotencyKey": idempotency_key,
                "status": status,
                "stage": stage,
                "createdAt": created_at,
                "updatedAt": updated_at,
            }
        )

        with self._write_scope(connection) as active_connection:
            if idempotency_key:
                existing = active_connection.execute(
                    "SELECT * FROM agent_runs WHERE user_id = ? AND idempotency_key = ?",
                    (user_id, idempotency_key),
                ).fetchone()
                if existing is not None and existing["id"] != run_id:
                    return self._decode_agent_run(existing)
                if existing is None:
                    # This write scope also owns the caller's debit, so a
                    # delayed POST racing a DELETE cannot commit a new charge.
                    _check_retired_key(active_connection, user_id, idempotency_key)
            existing_id = active_connection.execute(
                "SELECT user_id FROM agent_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if existing_id is not None and existing_id["user_id"] != user_id:
                raise IdempotencyConflictError("Agent run id already belongs to another user")
            active_connection.execute(
                """
                INSERT INTO agent_runs (
                    id, user_id, user_email, idempotency_key, status, stage,
                    created_at, updated_at, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    user_email = excluded.user_email,
                    idempotency_key = excluded.idempotency_key,
                    status = excluded.status,
                    stage = excluded.stage,
                    updated_at = excluded.updated_at,
                    payload = excluded.payload
                """,
                (
                    run_id,
                    user_id,
                    user_email,
                    idempotency_key,
                    status,
                    stage,
                    created_at,
                    updated_at,
                    _json_dump(normalized),
                ),
            )
            row = active_connection.execute("SELECT * FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
            assert row is not None
            decoded = self._decode_agent_run(row)
            self._index_history_run(active_connection, decoded)
            return decoded

    def history_folder_exists(self, user_id: str, group_key: str) -> bool:
        if not HISTORY_FOLDER_KEY.fullmatch(group_key or ''):
            return False
        if group_key == UNFILED_FOLDER_KEY:
            return True
        with self.connection() as connection:
            return connection.execute(
                'SELECT 1 FROM history_folders WHERE user_id=? AND group_key=?', (user_id, group_key),
            ).fetchone() is not None

    def get_agent_run(self, run_id: str, *, connection: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
        if connection is None:
            with self.connection() as connection:
                return self.get_agent_run(run_id, connection=connection)
        row = connection.execute("SELECT * FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise RecordNotFoundError("Agent run not found")
        return self._decode_agent_run(row)

    def list_follow_up_runs(
        self, source_id: str, user_id: str, *, connection: sqlite3.Connection,
    ) -> List[Dict[str, Any]]:
        rows = connection.execute(
            "SELECT * FROM agent_runs WHERE json_extract(payload, '$.sourceRunId') = ? AND user_id = ?",
            (source_id, user_id),
        )
        return [self._decode_agent_run(row) for row in rows]

    def has_retired_finalization(self, source_id: str, *, connection: sqlite3.Connection) -> bool:
        return connection.execute(
            "SELECT 1 FROM retired_finalizations WHERE source_run_id = ?", (source_id,),
        ).fetchone() is not None

    def get_agent_run_retry(self, root_id: str, *, connection: Optional[sqlite3.Connection] = None) -> Optional[dict]:
        if connection is None:
            with self.connection() as connection:
                return self.get_agent_run_retry(root_id, connection=connection)
        row = connection.execute(
            "SELECT * FROM agent_run_auto_retries WHERE root_run_id = ?", (root_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def retry_revision(self, run_id: str, *, connection: sqlite3.Connection) -> int:
        row = connection.execute("SELECT retry_revision FROM agent_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise RecordNotFoundError(run_id)
        return row["retry_revision"]

    def set_agent_run_retry(self, root_id: str, run_id: str, enabled: bool, max_credit_cost: Optional[int], *,
                            connection: sqlite3.Connection) -> None:
        connection.execute(
            """INSERT INTO agent_run_auto_retries(root_run_id, run_id, enabled, max_credit_cost)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(root_run_id) DO UPDATE SET enabled = excluded.enabled, error = NULL, retry_after = 0,
                 max_credit_cost = CASE WHEN excluded.enabled THEN excluded.max_credit_cost
                                        ELSE agent_run_auto_retries.max_credit_cost END""",
            (root_id, run_id, enabled, max_credit_cost),
        )
        connection.execute("UPDATE agent_runs SET retry_revision=retry_revision+1 WHERE id=?", (run_id,))

    def advance_agent_run_retry(
        self, previous_id: str, next_id: str, *, cost: int, expected_revision: int,
        connection: sqlite3.Connection,
    ) -> bool:
        cursor = connection.execute(
            """UPDATE agent_run_auto_retries SET run_id = ?, attempts = attempts + 1, retry_after = 0
               WHERE run_id = ? AND enabled = 1
                 AND retry_after <= ? AND COALESCE(max_credit_cost, 0) >= ?
                 AND EXISTS (SELECT 1 FROM agent_runs
                             WHERE id = ? AND status = 'failed' AND retry_revision = ?)""",
            (next_id, previous_id, time.time(), cost, previous_id, expected_revision),
        )
        if cursor.rowcount:
            connection.execute("UPDATE agent_runs SET retry_revision=retry_revision+1 WHERE id=?", (previous_id,))
        return cursor.rowcount > 0

    def finish_agent_run_retry(
        self, run_id: str, error: Optional[str] = None, *, connection: Optional[sqlite3.Connection] = None,
        expected_revision: Optional[int] = None,
    ) -> bool:
        with self._write_scope(connection) as connection:
            cursor = connection.execute(
                """UPDATE agent_run_auto_retries SET enabled = 0, error = ?
                   WHERE run_id = ? AND enabled = 1
                     AND (? IS NULL OR EXISTS (SELECT 1 FROM agent_runs WHERE id = ? AND retry_revision = ?))""",
                (error, run_id, expected_revision, run_id, expected_revision),
            )
            if cursor.rowcount:
                connection.execute("UPDATE agent_runs SET retry_revision=retry_revision+1 WHERE id=?", (run_id,))
            return cursor.rowcount > 0

    def defer_agent_run_retry(self, run_id: str, retry_after: float, *, expected_revision: Optional[int] = None) -> None:
        with self.transaction() as connection:
            connection.execute(
                """UPDATE agent_run_auto_retries SET retry_after = MAX(retry_after, ?)
                   WHERE run_id = ? AND enabled = 1
                     AND (? IS NULL OR EXISTS (SELECT 1 FROM agent_runs WHERE id = ? AND retry_revision = ?))""",
                (retry_after, run_id, expected_revision, run_id, expected_revision),
            )

    def list_ready_agent_run_retries(self, now: float) -> List[ReadyRetry]:
        with self.connection() as connection:
            ready = []
            for row in connection.execute(
                """SELECT run.*, retry.max_credit_cost
                   FROM agent_run_auto_retries retry JOIN agent_runs run ON run.id = retry.run_id
                   WHERE retry.enabled = 1 AND retry.retry_after <= ?
                     AND run.status IN ('failed', 'completed', 'cancelled')
                   ORDER BY retry.retry_after, run.updated_at""",
                (now,),
            ):
                # Keep the authoritative key and revision even if the saved
                # document is unreadable. One row cannot hold up other users.
                try:
                    payload = self._decode_agent_run(row)
                except (StateStoreError, ValueError, TypeError, RecursionError):
                    payload = None
                ready.append(ReadyRetry(row["id"], row["retry_revision"], row["max_credit_cost"], payload))
            return ready

    def delete_agent_run(self, run_id: str, *, connection: Optional[sqlite3.Connection] = None) -> bool:
        """Delete an agent run and clean up derived worker jobs, task notifications,
        and orphaned studio actions from deleted conversations.

        Credit transactions intentionally keep their dangling ``run_id`` so the
        billing audit trail survives record deletion. Retire the scoped
        idempotency digest and any one-time sample conversion atomically.
        """
        if connection is None:
            with self.transaction() as owned_connection:
                return self.delete_agent_run(run_id, connection=owned_connection)
        original = connection.execute(
            "SELECT user_id, idempotency_key FROM agent_runs WHERE id = ?", (run_id,),
        ).fetchone()
        if original and original["idempotency_key"]:
            connection.execute(
                "INSERT OR IGNORE INTO retired_run_keys(digest) VALUES (?)",
                (_owner_key_digest(original["user_id"], original["idempotency_key"]),),
            )
        # One upstream .final node per sample. Removing its history card
        # cannot make it a new paid conversion. Forget this with the sample.
        connection.execute(
            """INSERT OR IGNORE INTO retired_finalizations(source_run_id)
               SELECT source.id FROM agent_runs AS child
               JOIN agent_runs AS source ON source.id = json_extract(child.payload, '$.sourceRunId')
                   AND source.user_id = child.user_id
               WHERE child.id = ? AND child.status = 'completed'
                   AND json_extract(child.payload, '$.taskType') = 'video_finalize'""",
            (run_id,),
        )
        referenced_actions = [
            row["action_id"]
            for row in connection.execute(
                "SELECT DISTINCT action_id FROM agent_run_history WHERE run_id = ? AND action_id IS NOT NULL",
                (run_id,),
            ).fetchall()
        ]
        connection.execute("DELETE FROM worker_jobs WHERE run_id = ?", (run_id,))
        connection.execute("DELETE FROM notifications WHERE entity_id = ?", (run_id,))
        cursor = connection.execute("DELETE FROM agent_runs WHERE id = ?", (run_id,))
        for action_id in referenced_actions:
            still_referenced = connection.execute(
                "SELECT 1 FROM agent_run_history WHERE action_id = ? LIMIT 1",
                (action_id,),
            ).fetchone()
            if still_referenced is None:
                connection.execute(
                    """
                    DELETE FROM studio_agent_actions
                    WHERE id = ?
                      AND NOT EXISTS (
                          SELECT 1 FROM studio_agent_conversations c
                          WHERE c.id = studio_agent_actions.conversation_id
                            AND c.user_id = studio_agent_actions.user_id
                      )
                    """,
                    (action_id,),
                )
        return cursor.rowcount > 0

    def find_agent_run_by_idempotency(
        self, user_id: str, idempotency_key: str, *, reject_retired: bool = False,
    ) -> Optional[Dict[str, Any]]:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM agent_runs WHERE user_id = ? AND idempotency_key = ?",
                (user_id, idempotency_key),
            ).fetchone()
            if row is None and reject_retired:
                _check_retired_key(connection, user_id, idempotency_key)
            return self._decode_agent_run(row) if row is not None else None

    def list_agent_runs(
        self,
        *,
        user_id: Optional[str] = None,
        statuses: Optional[Sequence[str]] = None,
        limit: Optional[int] = None,
        order_by_created: bool = False,
        before_id: Optional[str] = None,
        search: str = "",
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        parameters: List[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            parameters.append(user_id)
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            clauses.append(f"status IN ({placeholders})")
            parameters.extend(statuses)
        if before_id:
            if not order_by_created:
                raise ValueError("A task cursor requires submission order")
            clauses.append("(created_at, id) < (SELECT created_at, id FROM agent_runs WHERE id = ?)")
            parameters.append(before_id)
        if search.strip():
            # Treat %, _ and backslashes in filenames and prompts literally.
            # Only hydrate the matching page, including when the match is old.
            clauses.append("""(
                instr(lower(id), ?) > 0 OR instr(lower(user_email), ?) > 0
                OR user_id IN (SELECT id FROM users WHERE instr(lower(json_extract(payload, '$.name')), ?) > 0)
                OR instr(lower(json_extract(payload, '$.idea')), ?) > 0
                OR instr(lower(json_extract(payload, '$.jimengModel')), ?) > 0
                OR instr(lower(json_extract(payload, '$.taskType')), ?) > 0
                OR instr(lower(json_extract(payload, '$.imageNames', '$.imageRoles', '$.videoNames',
                                           '$.audioNames', '$.transitionPrompts')), ?) > 0
            )""")
            parameters.extend([search.strip().lower()] * 7)
        sql = "SELECT * FROM agent_runs"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, id DESC" if order_by_created else " ORDER BY updated_at DESC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(0, int(limit)))
        with self.connection() as connection:
            return [self._decode_agent_run(row) for row in connection.execute(sql, parameters)]

    def get_admin_stats_summary(self, *, week_ago: float) -> Dict[str, Any]:
        """Compute global admin overview aggregates in SQLite without loading rows."""
        with self.connection() as connection:
            user_row = connection.execute(
                """
                SELECT
                    COUNT(*) AS total_users,
                    COALESCE(SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END), 0) AS active_users,
                    COALESCE(SUM(CASE WHEN LOWER(TRIM(role)) IN ('admin', 'super_admin') THEN 1 ELSE 0 END), 0) AS admin_users,
                    COALESCE(SUM(credit_balance), 0) AS user_credit_balance,
                    COALESCE(SUM(
                        CASE WHEN COALESCE(CAST(json_extract(payload, '$.lastLoginAt') AS REAL), 0) > ?
                        THEN 1 ELSE 0 END
                    ), 0) AS recent_logins,
                    COALESCE(SUM(
                        CASE WHEN MAX(
                            COALESCE(CAST(json_extract(payload, '$.lastActiveAt') AS REAL), 0),
                            COALESCE(CAST(json_extract(payload, '$.lastLoginAt') AS REAL), 0)
                        ) > ?
                        THEN 1 ELSE 0 END
                    ), 0) AS recent_active_users
                FROM users
                """,
                (week_ago, week_ago),
            ).fetchone()
            tx_row = connection.execute(
                """
                SELECT
                    ROUND(COALESCE(SUM(
                        CASE WHEN type = 'recharge'
                        THEN COALESCE(CAST(json_extract(payload, '$.priceCny') AS REAL), 0)
                        ELSE 0 END
                    ), 0), 2) AS recharge_revenue_cny
                FROM credit_transactions
                """
            ).fetchone()
            run_row = connection.execute(
                """
                SELECT
                    COUNT(*) AS agent_runs,
                    COALESCE(SUM(CASE WHEN status IN ('queued', 'generating', 'reconciling') THEN 1 ELSE 0 END), 0) AS active_agent_runs,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_agent_runs
                FROM agent_runs
                """
            ).fetchone()
            shot_row = connection.execute("SELECT COUNT(*) AS generated_shots FROM shots").fetchone()
            # This compact history index includes one entry per run, regardless
            # of how many pictures or shots a task produced.
            image_runs = connection.execute(
                "SELECT COUNT(*) FROM agent_run_history WHERE media_type = 'image'"
            ).fetchone()[0]
        return {
            "totalUsers": int(user_row["total_users"]),
            "activeUsers": int(user_row["active_users"]),
            "recentLogins": int(user_row["recent_logins"]),
            "recentActiveUsers": int(user_row["recent_active_users"]),
            "adminUsers": int(user_row["admin_users"]),
            "userCreditBalance": int(user_row["user_credit_balance"]),
            "rechargeRevenueCny": round(float(tx_row["recharge_revenue_cny"] or 0), 2),
            "agentRuns": int(run_row["agent_runs"]),
            "imageAgentRuns": int(image_runs),
            "videoAgentRuns": int(run_row["agent_runs"]) - int(image_runs),
            "activeAgentRuns": int(run_row["active_agent_runs"]),
            "failedAgentRuns": int(run_row["failed_agent_runs"]),
            "generatedShots": int(shot_row["generated_shots"]),
        }

    def get_run_status_counts(self) -> Dict[str, int]:
        """Count total, active, and failed agent runs directly in SQLite."""
        with self.connection() as connection:
            row = connection.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN status IN ('queued', 'generating', 'reconciling') THEN 1 ELSE 0 END), 0) AS active,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
                FROM agent_runs
                """
            ).fetchone()
        return {
            "total": int(row["total"]),
            "active": int(row["active"]),
            "failed": int(row["failed"]),
        }

    # Studio agent conversations. ``messages`` holds the Pydantic AI message
    # history as JSON; the server is the only writer, clients never supply it.

    @staticmethod
    def _decode_studio_conversation(row: sqlite3.Row, *, include_messages: bool) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "id": row["id"],
            "userId": row["user_id"],
            "title": row["title"],
            "pinnedAt": row["pinned_at"],
            "messageCount": row["message_count"],
            "reasoningEffort": row["reasoning_effort"],
            "videoMode": row["video_mode"],
            "modelChoice": row["model_choice"],
            "executionMode": row["execution_mode"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
        if include_messages:
            payload["messages"] = row["messages"]
        return payload

    @staticmethod
    def _backfill_retired_conversations(connection: sqlite3.Connection) -> None:
        # One transactional migration. Only a scrubbed action without a live
        # chat proves deletion on older databases, never a missing chat alone.
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='retired_studio_conversations'"
        ).fetchone():
            return
        connection.execute("CREATE TABLE retired_studio_conversations (digest BLOB PRIMARY KEY) WITHOUT ROWID")
        rows = connection.execute(
            """SELECT DISTINCT user_id, conversation_id FROM studio_agent_actions a
               WHERE conversation_id <> ''
                 AND NOT EXISTS (SELECT 1 FROM studio_agent_conversations c
                                 WHERE c.id = a.conversation_id AND c.user_id = a.user_id)
                 AND CASE WHEN json_valid(payload) THEN json_extract(payload, '$.historyScrubbed') END = 1"""
        )
        connection.executemany(
            "INSERT OR IGNORE INTO retired_studio_conversations VALUES (?)",
            ((_owner_key_digest(row["user_id"], row["conversation_id"]),) for row in rows),
        )

    def create_studio_conversation(
        self, *, conversation_id: str, user_id: str, title: str, require_new: bool = False,
    ) -> Dict[str, Any]:
        """A chat with no loaded history must not adopt a concurrently created conversation."""
        now = time.time()
        with self.transaction() as connection:
            _check_conversation_available(connection, user_id, conversation_id)
            created = connection.execute(
                """
                INSERT INTO studio_agent_conversations (id, user_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (conversation_id, user_id, title, now, now),
            )
            row = connection.execute(
                "SELECT * FROM studio_agent_conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if require_new and not created.rowcount and row["user_id"] == user_id:
                raise DirectorConflict("其他页面已创建此对话，请刷新后再发送。")
            return self._decode_studio_conversation(row, include_messages=True)

    def get_studio_conversation(
        self, conversation_id: str, *, reject_retired_for: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM studio_agent_conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if row is None and reject_retired_for:
                _check_conversation_available(connection, reject_retired_for, conversation_id)
            return self._decode_studio_conversation(row, include_messages=True) if row else None

    def get_studio_conversation_metadata(
        self, conversation_id: str, *, connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        if connection is None:
            with self.connection() as owned:
                return self.get_studio_conversation_metadata(conversation_id, connection=owned)
        row = connection.execute('''SELECT id,user_id,title,pinned_at,message_count,reasoning_effort,video_mode,model_choice,execution_mode,created_at,updated_at
            FROM studio_agent_conversations WHERE id=?''', (conversation_id,)).fetchone()
        return self._decode_studio_conversation(row, include_messages=False) if row else None

    def list_studio_conversations(
        self, *, user_id: str, limit: Optional[int] = 30, offset: int = 0, unpinned_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """Pins first, then newest activity; ``limit=None`` returns all matching rows."""
        pin_filter = "AND pinned_at IS NULL" if unpinned_only else ""
        with self.connection() as connection:
            return [
                self._decode_studio_conversation(row, include_messages=False)
                for row in connection.execute(
                    f"""
                    SELECT id, user_id, title, pinned_at, message_count, reasoning_effort, video_mode, model_choice, execution_mode, created_at, updated_at
                    FROM studio_agent_conversations
                    WHERE user_id = ? {pin_filter} ORDER BY pinned_at DESC, updated_at DESC, id DESC LIMIT ? OFFSET ?
                    """,
                    (user_id, -1 if limit is None else max(1, int(limit)), max(0, int(offset))),
                )
            ]

    def list_users_with_more_unpinned_conversations_than(self, count: int) -> List[str]:
        with self.connection() as connection:
            return [
                row["user_id"]
                for row in connection.execute(
                    "SELECT user_id FROM studio_agent_conversations WHERE pinned_at IS NULL GROUP BY user_id HAVING COUNT(*) > ?",
                    (max(0, int(count)),),
                )
            ]

    def update_studio_conversation(
        self, *, conversation_id: str, user_id: str, title: Optional[str], pinned: Optional[bool],
    ) -> Optional[Dict[str, Any]]:
        with self.transaction() as connection:
            row = connection.execute(
                """
                UPDATE studio_agent_conversations
                SET title = COALESCE(?, title), title_customized = title_customized OR ? IS NOT NULL,
                    pinned_at = CASE WHEN ? IS NULL THEN pinned_at WHEN ? THEN COALESCE(pinned_at, ?) END
                WHERE id = ? AND user_id = ?
                RETURNING title, pinned_at
                """,
                (title, title, pinned, pinned, time.time(), conversation_id, user_id),
            ).fetchone()
            return {"id": conversation_id, "title": row["title"], "pinnedAt": row["pinned_at"]} if row else None

    def set_studio_conversation_options(
        self, *, conversation_id: str, user_id: str, reasoning_effort: str, video_mode: Optional[str] = None,
        model_choice: Optional[str] = None, execution_mode: Optional[str] = None,
        expected: Optional[Dict[str, Any]] = None,
    ) -> bool:
        if reasoning_effort not in ("low", "high", "max"):
            raise ValueError("Invalid director reasoning level")
        if video_mode not in (None, "preset", "frames2video"):
            raise ValueError("Invalid director video mode")
        if model_choice not in (None, "normal", "uncensored"):
            raise ValueError("Invalid director model choice")
        if execution_mode not in (None, "auto", "confirm"):
            raise ValueError("Invalid director execution mode")
        with self.transaction() as connection:
            if expected is not None:
                current = connection.execute(
                    """SELECT created_at, updated_at, reasoning_effort, video_mode, model_choice, execution_mode
                       FROM studio_agent_conversations WHERE id=? AND user_id=?""",
                    (conversation_id, user_id),
                ).fetchone()
                if not current:
                    return False
                if tuple(current) != (
                    expected["createdAt"], expected["updatedAt"], expected["reasoningEffort"],
                    expected["videoMode"], expected["modelChoice"], expected["executionMode"],
                ):
                    raise DirectorConflict("对话或设置已在其他页面更改，请刷新后重新确认。")
            cursor = connection.execute(
                """UPDATE studio_agent_conversations SET reasoning_effort = ?, video_mode = COALESCE(?, video_mode),
                          model_choice = COALESCE(?, model_choice),
                          execution_mode = COALESCE(?, execution_mode)
                   WHERE id = ? AND user_id = ?""",
                (reasoning_effort, video_mode, model_choice, execution_mode, conversation_id, user_id),
            )
            return cursor.rowcount > 0

    def save_studio_conversation_messages(
        self,
        *,
        conversation_id: str,
        user_id: str,
        messages_json: str,
        message_count: int,
        title: Optional[str] = None,
    ) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE studio_agent_conversations
                SET messages = ?, message_count = ?, updated_at = MAX(?, updated_at + 0.000001),
                    title = CASE WHEN title_customized THEN title ELSE COALESCE(?, title) END
                WHERE id = ? AND user_id = ?
                """,
                (messages_json, int(message_count), time.time(), title, conversation_id, user_id),
            )
            return cursor.rowcount > 0

    def append_studio_conversation_messages(
        self, *, conversation_id: str, user_id: str, messages: List[Dict[str, Any]],
        title: Optional[str] = None, connection: Optional[sqlite3.Connection] = None,
        director_request_id: Optional[str] = None, expected_created_at: Optional[float] = None,
    ) -> None:
        """Append a completed turn without overwriting a concurrent stop message."""
        with self._write_scope(connection) as connection:
            row = connection.execute(
                "SELECT messages,created_at FROM studio_agent_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if row is None or (expected_created_at is not None and row["created_at"] != expected_created_at):
                return
            if director_request_id:
                # A second worker may have recovered the response while the
                # original stream was still finishing. Append at most once.
                saved = connection.execute(
                    """SELECT response_saved FROM studio_director_receipts
                       WHERE request_id=? AND user_id=? AND conversation_id=?""",
                    (director_request_id, user_id, conversation_id),
                ).fetchone()
                if saved:
                    if saved["response_saved"]:
                        return
                    connection.execute("UPDATE studio_director_receipts SET response_saved=1 WHERE request_id=?",
                                       (director_request_id,))
            history = json.loads(row["messages"])
            history.extend(messages)
            connection.execute(
                """
                UPDATE studio_agent_conversations
                SET messages = ?, message_count = ?, updated_at = MAX(?, updated_at + 0.000001),
                    title = CASE WHEN title_customized THEN title ELSE COALESCE(?, title) END
                WHERE id = ? AND user_id = ?
                """,
                (json.dumps(history, ensure_ascii=False, separators=(",", ":")), len(history),
                 time.time(), title, conversation_id, user_id),
            )

    @staticmethod
    def _scrub_action_payload_for_history(
        payload: Dict[str, Any],
        *,
        keep_events: bool = False,
    ) -> Dict[str, Any]:
        scrubbed = json.loads(json.dumps(payload, ensure_ascii=False))
        scrubbed.pop("directorBook", None)
        scrubbed.pop("filmReview", None)
        if scrubbed.pop("managedQuality", None):
            scrubbed.pop("review", None)
            scrubbed["reviewDisabled"] = True
        if isinstance(scrubbed.get("summary"), str):
            scrubbed["summary"] = ""
        if isinstance(scrubbed.get("pauseReason"), str):
            scrubbed["pauseReason"] = None
        if keep_events:
            cleaned_events = []
            for event in scrubbed.get("events") or []:
                if isinstance(event, dict):
                    copied = dict(event)
                    if "error" in copied:
                        copied["error"] = None
                    cleaned_events.append(copied)
            scrubbed["events"] = cleaned_events
        else:
            scrubbed["events"] = []
        for shot in scrubbed.get("shots") or []:
            if not isinstance(shot, dict):
                continue
            shot["approvedPrompt"] = ""
            shot.pop("previousPrompt", None)
            shot.pop("composition", None)
            shot.pop("acceptance", None)
            shot.pop("cut", None)
            shot.pop("error", None)
            request = shot.get("request")
            if isinstance(request, dict):
                request["idea"] = ""
                request["transitionPrompts"] = []
                request["imageNames"] = []
            quality = shot.get("quality")
            if isinstance(quality, dict):
                quality["reason"] = ""
            for trial in shot.get("takes") or []:
                if isinstance(trial, dict):
                    trial.pop("prompt", None)
            for take in shot.get("history") or []:
                if isinstance(take, dict):
                    take["prompt"] = ""
                    take["error"] = None
                    take.pop("reason", None)
        scrubbed["historyScrubbed"] = True
        return scrubbed

    def delete_studio_conversation(self, *, conversation_id: str, user_id: str) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM studio_agent_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            if not cursor.rowcount:
                return False
            # The last retained action can disappear when the final video is
            # removed. Its cascading receipt must not be our replay barrier.
            connection.execute(
                "INSERT OR IGNORE INTO retired_studio_conversations VALUES (?)",
                (_owner_key_digest(user_id, conversation_id),),
            )
            connection.execute(
                "DELETE FROM studio_director_receipts WHERE user_id = ? AND conversation_id = ?",
                (user_id, conversation_id),
            )
            action_rows = connection.execute(
                "SELECT id, status, payload FROM studio_agent_actions WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchall()
            for row in action_rows:
                action_id = row["id"]
                try:
                    payload = json.loads(row["payload"])
                except (TypeError, ValueError):
                    payload = {}
                scrubbed_json = json.dumps(
                    self._scrub_action_payload_for_history(
                        payload,
                        keep_events=(row["status"] == "running"),
                    ),
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                connection.execute(
                    "UPDATE studio_agent_actions SET payload = ?, updated_at = ? WHERE id = ?",
                    (scrubbed_json, time.time(), action_id),
                )
            return True

    # Studio agent actions: proposals that wait for the user's approval.

    @staticmethod
    def _decode_studio_action(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "userId": row["user_id"],
            "conversationId": row["conversation_id"],
            "kind": row["kind"],
            "status": row["status"],
            "payload": json.loads(row["payload"]),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def find_director_submission(
        self, user_id: str, conversation_id: str, turn: DirectorTurn,
        *, connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[dict]:
        if connection is None:
            with self.connection() as connection:
                return self.find_director_submission(user_id, conversation_id, turn, connection=connection)
        if turn.stable_message_id and connection.execute(
            """SELECT 1 FROM studio_director_receipts
               WHERE user_id=? AND conversation_id=? AND message_digest=? AND brief_digest<>? LIMIT 1""",
            (user_id, conversation_id, turn.message_digest, turn.brief_digest),
        ).fetchone():
            raise DirectorConflict("此消息的正文或素材顺序已更改，请使用新消息重新确认。")
        # Older clients can generate another message ID when retrying a lost
        # stream. Preserve an unfinished order across those retries. A fresh
        # message after a completed, recorded order can intentionally repeat it.
        receipt = connection.execute(
            """
            SELECT d.action_id AS actionId,
                   COALESCE(d.run_id, CASE WHEN d.retry_request_id IS NULL AND json_array_length(a.payload, '$.shots')=1
                                           THEN json_extract(a.payload, '$.shots[0].runId') END) AS runId,
                   d.retry_shot AS retryShot, d.retry_request_id AS retryRequestId,
                   d.retry_request_id IS NOT NULL AND d.run_id IS NULL AND
                     json_extract(a.payload, '$.shots[' || (d.retry_shot - 1) || '].chatRetry.requestId')
                         = d.retry_request_id AS retryPending,
                   d.request_id AS requestId, d.response_saved AS responseSaved, d.message_digest AS messageDigest
            FROM studio_director_receipts d
            LEFT JOIN studio_agent_actions a ON a.id=d.action_id AND a.user_id=d.user_id
            LEFT JOIN agent_runs r ON r.id=d.run_id AND r.user_id=d.user_id
            WHERE d.user_id=? AND d.conversation_id=? AND d.brief_digest=?
              AND (d.request_id=? OR (d.message_digest<>'' AND d.message_digest=?) OR d.response_saved=0
                   OR (d.run_id IS NULL AND d.retry_request_id IS NULL AND a.status IN ('pending','running','partial'))
                   OR retryPending
                   OR r.status IN ('queued','generating','reconciling'))
            ORDER BY (d.message_digest<>'' AND d.message_digest=?) DESC, d.rowid DESC LIMIT 1
            """,
            (user_id, conversation_id, turn.brief_digest, turn.request_id, turn.message_digest, turn.message_digest),
        ).fetchone()
        return dict(receipt) if receipt else None

    def acknowledge_director_replay(
        self, user_id: str, conversation_id: str, created_at: float, turn: DirectorTurn, receipt: dict,
        *, history: Optional[list], action_revision: Optional[float],
    ) -> None:
        """Recover a missing response and, for a new UUID, remember the result it received."""
        alias = turn.stable_message_id and turn.message_digest != receipt["messageDigest"]
        if history is None and not alias:
            return
        with self.transaction() as db:
            current = db.execute(
                """SELECT d.request_id FROM studio_director_receipts d
                   JOIN studio_agent_conversations c ON c.id=d.conversation_id AND c.user_id=d.user_id
                   WHERE d.request_id=? AND d.user_id=? AND d.conversation_id=? AND c.created_at=?""",
                (receipt["requestId"], user_id, conversation_id, created_at),
            ).fetchone()
            if not current:
                raise DirectorConflict("原对话已变化，请刷新后查看任务历史。")
            if receipt["actionId"]:
                action = self.get_studio_action(receipt["actionId"], connection=db)
                if not action or action["updatedAt"] != action_revision or action["payload"].get("historyScrubbed"):
                    raise DirectorConflict("原方案已变化，请刷新后再查看。")
            if history is not None:
                self.append_studio_conversation_messages(
                    conversation_id=conversation_id, user_id=user_id, connection=db, messages=history,
                    expected_created_at=created_at, director_request_id=receipt["requestId"],
                )
            if alias:
                # The order may have completed since the first read. Anchor
                # this UUID to that exact order, never to a later same-text one.
                prior = db.execute(
                    """SELECT brief_digest,action_id,run_id,retry_request_id FROM studio_director_receipts
                       WHERE user_id=? AND conversation_id=? AND message_digest=?""",
                    (user_id, conversation_id, turn.message_digest),
                ).fetchone()
                if prior:
                    if (prior["brief_digest"] != turn.brief_digest or prior["action_id"] != receipt["actionId"]
                            or prior["retry_request_id"] != receipt["retryRequestId"]
                            or (prior["run_id"] and prior["run_id"] != receipt["runId"])):
                        raise DirectorConflict("消息编号已绑定其他请求，请使用新消息。")
                    return
                db.execute(
                    """INSERT INTO studio_director_receipts
                       (request_id,user_id,conversation_id,brief_digest,message_digest,action_id,run_id,response_saved,
                        retry_request_id,retry_shot)
                       SELECT ?,user_id,conversation_id,brief_digest,?,action_id,run_id,1,retry_request_id,retry_shot
                       FROM studio_director_receipts WHERE request_id=?""",
                    (turn.request_id, turn.message_digest, receipt["requestId"]),
                )

    def bind_director_submission(
        self, connection: sqlite3.Connection, user_id: str, conversation_id: str, turn: DirectorTurn,
        *, action_id: Optional[str] = None, run_id: Optional[str] = None, retry_shot: Optional[int] = None,
    ) -> None:
        # Must run inside the same BEGIN IMMEDIATE as the action, edit or
        # charged run. A duplicate aborts all side effects of the losing tool.
        current = connection.execute(
            """SELECT created_at, updated_at, COALESCE(execution_mode, 'confirm') AS mode
               FROM studio_agent_conversations WHERE id=? AND user_id=?""", (conversation_id, user_id),
        ).fetchone()
        if (not current or current["mode"] != turn.execution_mode
                or (turn.conversation_id and turn.conversation_id != conversation_id)
                or (turn.conversation_updated_at is not None and current["updated_at"] != turn.conversation_updated_at)
                or (turn.conversation_created_at is not None and current["created_at"] != turn.conversation_created_at)):
            raise DirectorConflict("对话或执行模式已变化，请核对最新设置后重新确认。")
        prior = self.find_director_submission(user_id, conversation_id, turn, connection=connection)
        if prior:
            raise DirectorReplay(prior)
        connection.execute(
            """INSERT INTO studio_director_receipts
               (request_id,user_id,conversation_id,brief_digest,message_digest,action_id,run_id,retry_request_id,retry_shot)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (turn.request_id, user_id, conversation_id, turn.brief_digest, turn.message_digest, action_id, run_id,
             turn.request_id if retry_shot else None, retry_shot),
        )

    def attach_director_retry(
        self, connection: sqlite3.Connection, request_id: str, action_id: str, user_id: str,
        created_at: float, run_id: str,
    ) -> bool:
        """Bind all acknowledged reconnects of this precise retry to its actual new run."""
        return connection.execute(
            """UPDATE studio_director_receipts SET run_id=?
               WHERE retry_request_id=? AND action_id=? AND user_id=? AND run_id IS NULL AND EXISTS (
                   SELECT 1 FROM studio_agent_conversations c
                   WHERE c.id=studio_director_receipts.conversation_id
                     AND c.user_id=studio_director_receipts.user_id AND c.created_at=? AND c.execution_mode='auto'
               )""", (run_id, request_id, action_id, user_id, created_at),
        ).rowcount > 0

    def create_studio_action(
        self,
        *,
        action_id: str,
        user_id: str,
        conversation_id: str,
        kind: str,
        status: str,
        payload: Dict[str, Any],
        supersede_pending: bool = False,
        director_turn: Optional[DirectorTurn] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        with self._write_scope(connection) as connection:
            if supersede_pending:
                if director_turn and (prior := self.find_director_submission(
                    user_id, conversation_id, director_turn, connection=connection,
                )):
                    raise DirectorReplay(prior)
                # Supersession and insertion are one operation. Update only
                # the marker so a concurrent trial or cleanup isn't overwritten.
                connection.execute(
                    """
                    UPDATE studio_agent_actions
                    SET status = 'superseded', payload = json_set(payload, '$.replacedBy', ?),
                        updated_at = MAX(?, updated_at + 0.000001)
                    WHERE user_id = ? AND conversation_id = ? AND kind = ? AND status = 'pending'
                    """,
                    (action_id, now, user_id, conversation_id, kind),
                )
            connection.execute(
                """
                INSERT INTO studio_agent_actions
                    (id, user_id, conversation_id, kind, status, payload, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    action_id,
                    user_id,
                    conversation_id,
                    kind,
                    status,
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    now,
                    now,
                ),
            )
            if director_turn:
                self.bind_director_submission(connection, user_id, conversation_id, director_turn, action_id=action_id)
            row = connection.execute(
                "SELECT * FROM studio_agent_actions WHERE id = ?",
                (action_id,),
            ).fetchone()
            return self._decode_studio_action(row)

    def get_studio_action(
        self, action_id: str, *, connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        if connection is None:
            with self.connection() as connection:
                return self.get_studio_action(action_id, connection=connection)
        row = connection.execute(
            "SELECT * FROM studio_agent_actions WHERE id = ?",
            (action_id,),
        ).fetchone()
        return self._decode_studio_action(row) if row else None

    def update_studio_action(
        self,
        action_id: str,
        *,
        status: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
        expected_statuses: Optional[Sequence[str]] = None,
        expected_updated_at: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> bool:
        """Optionally condition a write on both status and the revision read by the editor."""
        # Sequential edits within one OS clock tick still need distinct revisions.
        assignments = ["updated_at = MAX(?, updated_at + 0.000001)"]
        parameters: List[Any] = [time.time()]
        if status is not None:
            assignments.append("status = ?")
            parameters.append(status)
        if payload is not None:
            assignments.append("payload = ?")
            payload_index = len(parameters)
            parameters.append(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        sql = f"UPDATE studio_agent_actions SET {', '.join(assignments)} WHERE id = ?"
        parameters.append(action_id)
        if expected_statuses:
            sql += f" AND status IN ({','.join('?' for _ in expected_statuses)})"
            parameters.extend(expected_statuses)
        if expected_updated_at is not None:
            sql += " AND updated_at = ?"
            parameters.append(expected_updated_at)
        with self._write_scope(connection) as connection:
            if payload is not None:
                # A worker may have read the original prompt before the user
                # cleared the conversation. Keep subsequent run IDs and status,
                # but never reintroduce that history from an older snapshot.
                cleared = connection.execute(
                    "SELECT status FROM studio_agent_actions WHERE id=? AND json_extract(payload,'$.historyScrubbed')",
                    (action_id,),
                ).fetchone()
                if cleared:
                    scrubbed = self._scrub_action_payload_for_history(
                        payload, keep_events=(status or cleared["status"]) == "running",
                    )
                    parameters[payload_index] = json.dumps(scrubbed, ensure_ascii=False, separators=(",", ":"))
            return connection.execute(sql, parameters).rowcount > 0

    def save_director_followup(
        self, action: Dict[str, Any], messages: List[Dict[str, Any]], *, connection: Optional[sqlite3.Connection] = None,
    ) -> bool:
        """Commit the notice, its acknowledgement and any staged work together."""
        with self._write_scope(connection) as connection:
            if not connection.execute(
                "SELECT 1 FROM studio_agent_conversations WHERE id=? AND user_id=?",
                (action["conversationId"], action["userId"]),
            ).fetchone():
                return False
            if not self.update_studio_action(
                action["id"], status=action["status"], payload=action["payload"],
                expected_updated_at=action["updatedAt"], connection=connection,
            ):
                return False
            self.append_studio_conversation_messages(
                conversation_id=action["conversationId"], user_id=action["userId"],
                messages=messages, connection=connection,
            )
            return True

    def list_dispatch_plan_ids(
        self, *, user_id: Optional[str] = None, conversation_id: Optional[str] = None,
    ) -> List[str]:
        """Do not copy or parse any plans until the dispatcher holds their lock."""
        filters = ""
        args = []
        if user_id is not None:
            filters += " AND user_id=?"
            args.append(user_id)
        if conversation_id is not None:
            filters += " AND conversation_id=?"
            args.append(conversation_id)
        with self.connection() as connection:
            return [row["id"] for row in connection.execute(f"""
                SELECT id FROM studio_agent_actions
                WHERE kind='generation_plan' AND status IN ('running','partial'){filters}
                ORDER BY CASE WHEN status='running' THEN 0 ELSE 1 END, created_at ASC
            """, args)]

    def list_studio_actions(
        self,
        *,
        user_id: Optional[str] = None,
        kind: Optional[str] = None,
        statuses: Optional[Sequence[str]] = None,
        conversation_id: Optional[str] = None,
        limit: Optional[int] = 200,
        newest_first: bool = False,
        with_events: bool = False,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        parameters: List[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            parameters.append(user_id)
        if conversation_id is not None:
            clauses.append("conversation_id = ?")
            parameters.append(conversation_id)
        if kind:
            clauses.append("kind = ?")
            parameters.append(kind)
        if statuses:
            clauses.append(f"status IN ({','.join('?' for _ in statuses)})")
            parameters.extend(statuses)
        if with_events:
            # Corrupt payloads are reported separately by the per-plan dispatcher.
            clauses.append("CASE WHEN json_valid(payload) THEN json_array_length(payload,'$.events')>0 END")
        sql = "SELECT * FROM studio_agent_actions"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, id DESC" if newest_first else " ORDER BY created_at ASC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(1, int(limit)))
        with self.connection() as connection:
            return [self._decode_studio_action(row) for row in connection.execute(sql, parameters)]

    # Generic application metadata

    def get_metadata(
        self,
        key: str,
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        normalized_key = str(key).strip()
        if not normalized_key:
            raise ValueError("Metadata key is required")

        def load(active_connection: sqlite3.Connection) -> Optional[Dict[str, Any]]:
            row = active_connection.execute(
                "SELECT value FROM schema_metadata WHERE key = ?",
                (normalized_key,),
            ).fetchone()
            return _json_load(row["value"]) if row is not None else None

        if connection is not None:
            return load(connection)
        with self.connection() as owned_connection:
            return load(owned_connection)

    def set_metadata(
        self,
        key: str,
        value: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized_key = str(key).strip()
        if not normalized_key:
            raise ValueError("Metadata key is required")
        normalized_value = dict(value)
        with self._write_scope(connection) as active_connection:
            active_connection.execute(
                """
                INSERT INTO schema_metadata (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (normalized_key, _json_dump(normalized_value), time.time()),
            )
        return normalized_value

    def count_agent_runs(
        self,
        *,
        user_id: str,
        statuses: Optional[Sequence[str]] = None,
        created_after: Optional[float] = None,
        creation_mode: Optional[str] = None,
    ) -> int:
        clauses = ["user_id = ?"]
        parameters: List[Any] = [user_id]
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            clauses.append(f"status IN ({placeholders})")
            parameters.extend(statuses)
        if created_after is not None:
            clauses.append("created_at >= ?")
            parameters.append(float(created_after))
        if creation_mode is not None:
            clauses.append("json_extract(payload, '$.creationMode') = ?")
            parameters.append(str(creation_mode))
        with self.connection() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) FROM agent_runs WHERE {' AND '.join(clauses)}",
                parameters,
            ).fetchone()
            return int(row[0])

    def list_agent_runs_for_recovery(self) -> List[Dict[str, Any]]:
        """Read recoverable work in a single snapshot, even with a long refund history."""
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT r.* FROM agent_runs r
                WHERE r.status IN ('queued', 'generating', 'reconciling')
                   OR (r.status = 'failed' AND (
                        (json_extract(r.payload, '$.creditChargedAt')
                         AND NOT COALESCE(json_extract(r.payload, '$.creditRefundedAt'), 0)
                         AND CAST(json_extract(r.payload, '$.creditCost') AS INTEGER) > 0)
                        OR EXISTS (
                            SELECT 1 FROM shots s
                            WHERE s.run_id = r.id
                              AND COALESCE(json_extract(s.payload, '$.externalTaskId'), '') <> ''
                              AND CASE LOWER(TRIM(COALESCE(json_extract(s.payload, '$.externalReconciliationState'), '')))
                                  WHEN 'pending' THEN 1
                                  WHEN '' THEN
                                      (COALESCE(json_extract(r.payload, '$.error'), '') || ' ' ||
                                       COALESCE(json_extract(s.payload, '$.error'), '')) LIKE '%生成超过%分钟%'
                                  ELSE 0
                              END
                        )
                   ))
                ORDER BY r.updated_at
                """
            )
            return [self._decode_agent_run(row) for row in rows]


    @staticmethod
    def _decode_shot(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "runId": row["run_id"],
                "status": row["status"],
                "accountId": row["account_id"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
            }
        )
        return payload

    def claim_novel_node(self, run_id: str, shot_id: str, account_id: str, task_ref: str) -> bool:
        """Consume permission to run a newly prepared node before launching the paid CLI."""
        with self.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE shots SET payload = json_remove(payload, '$.novelPreparedNode')
                WHERE id = ? AND run_id = ? AND account_id = ? AND status = 'generating'
                  AND json_extract(payload, '$.externalTaskId') = ?
                  AND json_extract(payload, '$.novelPreparedNode') = ?
                  AND EXISTS (SELECT 1 FROM agent_runs WHERE id = ? AND status = 'generating')
                """,
                (shot_id, run_id, account_id, task_ref, task_ref, run_id),
            )
            return cursor.rowcount == 1

    def upsert_shot(
        self,
        payload: Mapping[str, Any],
        *,
        default_run_id: Optional[str] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        shot_id = _required_text(normalized, "id")
        run_id = _optional_text(normalized, "runId", "run_id") or default_run_id
        status = _optional_text(normalized, "status") or "idle"
        account_id = _optional_text(normalized, "accountId", "account_id")
        now = time.time()
        created_at = float(_pick(normalized, "createdAt", "created_at", default=now))
        updated_at = float(_pick(normalized, "updatedAt", "updated_at", default=now))
        normalized.update(
            {
                "id": shot_id,
                "runId": run_id,
                "status": status,
                "accountId": account_id,
                "createdAt": created_at,
                "updatedAt": updated_at,
            }
        )
        with self._write_scope(connection) as active_connection:
            if prepared := normalized.get("novelPreparedNode"):
                # An in-flight progress snapshot must never re-arm a consumed
                # node. A new image in a batch has a distinct node reference.
                consumed = active_connection.execute(
                    """SELECT 1 FROM shots WHERE id = ?
                       AND json_extract(payload, '$.externalTaskId') = ?
                       AND json_extract(payload, '$.novelPreparedNode') IS NULL""",
                    (shot_id, prepared),
                ).fetchone()
                if consumed or prepared != normalized.get("externalTaskId"):
                    normalized.pop("novelPreparedNode", None)
            active_connection.execute(
                """
                INSERT INTO shots (id, run_id, status, account_id, created_at, updated_at, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    run_id = excluded.run_id,
                    status = excluded.status,
                    account_id = excluded.account_id,
                    updated_at = excluded.updated_at,
                    payload = excluded.payload
                """,
                (
                    shot_id,
                    run_id,
                    status,
                    account_id,
                    created_at,
                    updated_at,
                    _json_dump(normalized),
                ),
            )
            return normalized

    def get_shot(self, shot_id: str, *, connection: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
        if connection is None:
            with self.connection() as connection:
                return self.get_shot(shot_id, connection=connection)
        row = connection.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
        if row is None:
            raise RecordNotFoundError("Shot not found")
        return self._decode_shot(row)

    def list_shots(
        self,
        *,
        run_id: Optional[str] = None,
        status: Optional[str] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> List[Dict[str, Any]]:
        if connection is None:
            with self.connection() as connection:
                return self.list_shots(run_id=run_id, status=status, connection=connection)
        clauses: List[str] = []
        parameters: List[Any] = []
        if run_id:
            clauses.append("run_id = ?")
            parameters.append(run_id)
        if status:
            clauses.append("status = ?")
            parameters.append(status)
        sql = "SELECT * FROM shots"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at, id"
        return [self._decode_shot(row) for row in connection.execute(sql, parameters)]


    def list_shots_for_runs(self, run_ids: Sequence[str]) -> List[Dict[str, Any]]:
        """Batch hydration, kept below SQLite's portable parameter limit."""
        ids = list(dict.fromkeys(run_ids))
        results = []
        with self.connection() as connection:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ','.join('?' for _ in chunk)
                results.extend(self._decode_shot(row) for row in connection.execute(
                    f'SELECT * FROM shots WHERE run_id IN ({marks}) ORDER BY created_at, id', chunk,
                ))
        return results

    # Notifications and external delivery outbox

    @staticmethod
    def _decode_notification(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "eventKey": row["event_key"],
                "recipientUserId": row["recipient_user_id"],
                "type": row["type"],
                "severity": row["severity"],
                "title": row["title"],
                "message": row["message"],
                "actionPath": row["action_path"],
                "entityId": row["entity_id"],
                "createdAt": row["created_at"],
                "readAt": row["read_at"],
            }
        )
        return payload

    def create_notification(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        notification_id = _required_text(normalized, "id")
        event_key = _required_text(normalized, "eventKey", "event_key")
        recipient_user_id = _required_text(normalized, "recipientUserId", "recipient_user_id")
        notification_type = _required_text(normalized, "type")
        severity = _optional_text(normalized, "severity") or "info"
        title = _required_text(normalized, "title")
        message = _required_text(normalized, "message")
        action_path = _optional_text(normalized, "actionPath", "action_path")
        entity_id = _optional_text(normalized, "entityId", "entity_id")
        created_at = float(_pick(normalized, "createdAt", "created_at", default=time.time()))
        read_at = _pick(normalized, "readAt", "read_at")
        normalized.update(
            {
                "id": notification_id,
                "eventKey": event_key,
                "recipientUserId": recipient_user_id,
                "type": notification_type,
                "severity": severity,
                "title": title,
                "message": message,
                "actionPath": action_path,
                "entityId": entity_id,
                "createdAt": created_at,
                "readAt": float(read_at) if read_at is not None else None,
            }
        )
        with self._write_scope(connection) as active_connection:
            existing = active_connection.execute(
                "SELECT * FROM notifications WHERE event_key = ?",
                (event_key,),
            ).fetchone()
            if existing is not None:
                return self._decode_notification(existing)
            active_connection.execute(
                """
                INSERT INTO notifications (
                    id, event_key, recipient_user_id, type, severity, title,
                    message, action_path, entity_id, created_at, read_at, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    notification_id,
                    event_key,
                    recipient_user_id,
                    notification_type,
                    severity,
                    title,
                    message,
                    action_path,
                    entity_id,
                    created_at,
                    normalized["readAt"],
                    _json_dump(normalized),
                ),
            )
            row = active_connection.execute(
                "SELECT * FROM notifications WHERE id = ?",
                (notification_id,),
            ).fetchone()
            assert row is not None
            return self._decode_notification(row)

    def list_notifications(
        self,
        *,
        recipient_user_id: str,
        unread_only: bool = False,
        after_created_at: Optional[float] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses = ["recipient_user_id = ?", "type <> 'admin_banner'"]
        parameters: List[Any] = [recipient_user_id]
        if unread_only:
            clauses.append("read_at IS NULL")
        if after_created_at is not None:
            clauses.append("created_at > ?")
            parameters.append(float(after_created_at))
        parameters.append(max(1, min(int(limit), 200)))
        sql = (
            "SELECT * FROM notifications WHERE "
            + " AND ".join(clauses)
            + " ORDER BY created_at DESC, id DESC LIMIT ?"
        )
        with self.connection() as connection:
            return [
                self._decode_notification(row)
                for row in connection.execute(sql, parameters)
            ]

    def notification_replay_page(
        self, recipient_user_id: str, *, after: float, after_id: Optional[str], through: float,
    ) -> List[Dict[str, Any]]:
        """Read one bounded page without holding a SQLite cursor across network writes."""
        with self.connection() as connection:
            rows = connection.execute(
                """SELECT * FROM notifications
                   WHERE recipient_user_id = ? AND type <> 'admin_banner'
                     AND created_at BETWEEN ? AND ?
                     AND (created_at > ? OR (? IS NOT NULL AND id > ?))
                   ORDER BY created_at, id LIMIT 100""",
                (recipient_user_id, after, through, after, after_id, after_id),
            )
            return [self._decode_notification(row) for row in rows]

    def list_sent_banners(self, *, limit: int, offset: int) -> List[Dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                """WITH batches AS (
                       SELECT COALESCE(entity_id, id) AS batch_id, MIN(created_at) AS sent_at,
                              COUNT(*) AS notified_users,
                              COUNT(*) FILTER (WHERE json_extract(payload, '$.bannerDismissedAt') IS NULL)
                                  AS pending_users
                       FROM notifications
                       WHERE type = 'admin_banner'
                       GROUP BY COALESCE(entity_id, id)
                       ORDER BY sent_at DESC, batch_id DESC LIMIT ? OFFSET ?
                   )
                   SELECT batches.*, notifications.* FROM batches
                   JOIN notifications ON notifications.id = (
                       SELECT id FROM notifications
                       WHERE type = 'admin_banner' AND COALESCE(entity_id, id) = batches.batch_id
                       ORDER BY created_at, id LIMIT 1
                   )
                   ORDER BY sent_at DESC, batch_id DESC""",
                (limit, offset),
            ).fetchall()

        banners = []
        for row in rows:
            notification = self._decode_notification(row)
            banners.append({
                "batchId": row["batch_id"],
                "title": notification["title"],
                "message": notification["message"],
                "actionPath": notification["actionPath"],
                "actionLabel": notification.get("actionLabel"),
                "bannerColor": notification.get("bannerColor"),
                "recipientUserId": notification["recipientUserId"] if row["notified_users"] == 1 else None,
                "sentAt": row["sent_at"],
                "notifiedUsers": row["notified_users"],
                "pendingUsers": row["pending_users"],
            })
        return banners

    def get_pending_banner(self, recipient_user_id: str) -> Optional[Dict[str, Any]]:
        with self.connection() as connection:
            row = connection.execute(
                """SELECT * FROM notifications
                   WHERE recipient_user_id = ? AND type = 'admin_banner'
                     AND json_extract(payload, '$.bannerDismissedAt') IS NULL
                   ORDER BY created_at, id LIMIT 1""",
                (recipient_user_id,),
            ).fetchone()
            return self._decode_notification(row) if row is not None else None

    def dismiss_banner(
        self, notification_id: str, recipient_user_id: str, *, connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        with self._write_scope(connection) as connection:
            updated = connection.execute(
                """UPDATE notifications SET payload = json_set(payload, '$.bannerDismissedAt',
                       COALESCE(json_extract(payload, '$.bannerDismissedAt'), ?))
                   WHERE id = ? AND recipient_user_id = ? AND type = 'admin_banner'""",
                (time.time(), notification_id, recipient_user_id),
            )
            if updated.rowcount == 0:
                raise RecordNotFoundError("Banner not found")

    def mark_notification_read(
        self,
        notification_id: str,
        *,
        recipient_user_id: str,
        read_at: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        with self._write_scope(connection) as connection:
            row = connection.execute(
                "SELECT * FROM notifications WHERE id = ? AND recipient_user_id = ? AND type <> 'admin_banner'",
                (notification_id, recipient_user_id),
            ).fetchone()
            if row is None:
                raise RecordNotFoundError("Notification not found")
            notification = self._decode_notification(row)
            if notification["readAt"] is None:
                notification["readAt"] = float(read_at if read_at is not None else time.time())
                connection.execute(
                    "UPDATE notifications SET read_at = ?, payload = ? WHERE id = ?",
                    (notification["readAt"], _json_dump(notification), notification_id),
                )
            updated = connection.execute(
                "SELECT * FROM notifications WHERE id = ?",
                (notification_id,),
            ).fetchone()
            assert updated is not None
            return self._decode_notification(updated)

    def mark_all_notifications_read(
        self, *, recipient_user_id: str, connection: Optional[sqlite3.Connection] = None,
    ) -> int:
        read_at = time.time()
        with self._write_scope(connection) as connection:
            rows = list(connection.execute(
                "SELECT * FROM notifications WHERE recipient_user_id = ? AND read_at IS NULL AND type <> 'admin_banner'",
                (recipient_user_id,),
            ))
            for row in rows:
                notification = self._decode_notification(row)
                notification["readAt"] = read_at
                connection.execute(
                    "UPDATE notifications SET read_at = ?, payload = ? WHERE id = ?",
                    (read_at, _json_dump(notification), notification["id"]),
                )
            return len(rows)

    @staticmethod
    def _decode_notification_delivery(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        return {
            "id": row["id"],
            "eventKey": row["event_key"],
            "channel": row["channel"],
            "status": row["status"],
            "attempts": row["attempts"],
            "nextAttemptAt": row["next_attempt_at"],
            "lastError": row["last_error"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "sentAt": row["sent_at"],
            "payload": payload,
        }

    def enqueue_notification_delivery(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        delivery_id = _required_text(payload, "id")
        event_key = _required_text(payload, "eventKey", "event_key")
        channel = _required_text(payload, "channel")
        body = _pick(payload, "payload")
        if not isinstance(body, Mapping):
            raise ValueError("Notification delivery payload must be an object")
        now = time.time()
        created_at = float(_pick(payload, "createdAt", "created_at", default=now))
        next_attempt_at = float(_pick(payload, "nextAttemptAt", "next_attempt_at", default=now))
        with self._write_scope(connection) as active_connection:
            existing = active_connection.execute(
                "SELECT * FROM notification_deliveries WHERE event_key = ? AND channel = ?",
                (event_key, channel),
            ).fetchone()
            if existing is not None:
                return self._decode_notification_delivery(existing)
            active_connection.execute(
                """
                INSERT INTO notification_deliveries (
                    id, event_key, channel, status, attempts, next_attempt_at,
                    last_error, created_at, updated_at, sent_at, payload
                ) VALUES (?, ?, ?, 'pending', 0, ?, NULL, ?, ?, NULL, ?)
                """,
                (
                    delivery_id,
                    event_key,
                    channel,
                    next_attempt_at,
                    created_at,
                    now,
                    _json_dump(body),
                ),
            )
            row = active_connection.execute(
                "SELECT * FROM notification_deliveries WHERE id = ?",
                (delivery_id,),
            ).fetchone()
            assert row is not None
            return self._decode_notification_delivery(row)

    def list_due_notification_deliveries(
        self,
        *,
        channel: str,
        now: Optional[float] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        with self.connection() as connection:
            return [
                self._decode_notification_delivery(row)
                for row in connection.execute(
                    """
                    SELECT * FROM notification_deliveries
                    WHERE channel = ? AND status IN ('pending', 'failed') AND next_attempt_at <= ?
                    ORDER BY created_at LIMIT ?
                    """,
                    (channel, float(now if now is not None else time.time()), max(1, min(int(limit), 100))),
                )
            ]

    def update_notification_delivery(
        self,
        delivery_id: str,
        *,
        status: str,
        attempts: int,
        next_attempt_at: Optional[float] = None,
        last_error: Optional[str] = None,
        sent_at: Optional[float] = None,
    ) -> Dict[str, Any]:
        if status not in {"pending", "failed", "exhausted", "sent"}:
            raise ValueError("Unsupported notification delivery status")
        updated_at = time.time()
        with self.transaction() as connection:
            connection.execute(
                """
                UPDATE notification_deliveries
                SET status = ?, attempts = ?, next_attempt_at = ?, last_error = ?,
                    updated_at = ?, sent_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    int(attempts),
                    float(next_attempt_at if next_attempt_at is not None else updated_at),
                    last_error,
                    updated_at,
                    sent_at,
                    delivery_id,
                ),
            )
            row = connection.execute(
                "SELECT * FROM notification_deliveries WHERE id = ?",
                (delivery_id,),
            ).fetchone()
            if row is None:
                raise RecordNotFoundError("Notification delivery not found")
            return self._decode_notification_delivery(row)

    # Uploaded references

    @staticmethod
    def _decode_uploaded_reference(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "userId": row["user_id"],
                "name": row["name"],
                "path": row["path"],
                "createdAt": row["created_at"],
                "sizeBytes": row["size_bytes"],
                "contentSha256": row["content_sha256"],
                "uploadKey": row["upload_key"],
                "uploadScope": row["upload_scope"],
            }
        )
        return payload

    def upsert_uploaded_reference(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        reference_id = _required_text(normalized, "id")
        user_id = _required_text(normalized, "userId", "user_id")
        name = _required_text(normalized, "name")
        path = _required_text(normalized, "path")
        created_at = float(_pick(normalized, "createdAt", "created_at", default=time.time()))
        normalized.update(
            {
                "id": reference_id,
                "userId": user_id,
                "name": name,
                "path": path,
                "createdAt": created_at,
            }
        )
        with self._write_scope(connection) as active_connection:
            existing = active_connection.execute("SELECT * FROM uploaded_references WHERE id = ?", (reference_id,)).fetchone()
            if existing is not None:
                for field in ("sizeBytes", "contentSha256", "uploadKey", "uploadScope"):
                    normalized[field] = self._decode_uploaded_reference(existing).get(field)
            else:
                normalized["sizeBytes"] = Path(path).stat().st_size if Path(path).is_file() else int(normalized.get("sizeBytes") or 0)
            active_connection.execute(
                """
                INSERT INTO uploaded_references (id, user_id, name, path, created_at, payload, size_bytes, content_sha256, upload_key, upload_scope)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    user_id = excluded.user_id,
                    name = excluded.name,
                    path = excluded.path,
                    payload = excluded.payload,
                    size_bytes = excluded.size_bytes,
                    content_sha256 = excluded.content_sha256,
                    upload_key = excluded.upload_key,
                    upload_scope = excluded.upload_scope
                """,
                (reference_id, user_id, name, path, created_at, _json_dump(normalized),
                 normalized["sizeBytes"], normalized.get("contentSha256"), normalized.get("uploadKey"), normalized.get("uploadScope")),
            )
            return normalized

    def pin_upload_digest(self, reference_id: str, user_id: str, path: str, digest: str) -> bool:
        """First use of a pre-checksum image. A concurrent reader cannot replace a pinned hash."""
        with self.transaction() as connection:
            return connection.execute(
                """UPDATE uploaded_references SET content_sha256 = ?
                   WHERE id = ? AND user_id = ? AND path = ?
                     AND (content_sha256 IS NULL OR content_sha256 = ?)""",
                (digest, reference_id, user_id, path, digest),
            ).rowcount == 1

    def _reusable_reference_upload(self, connection: sqlite3.Connection, payload: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """The user's earlier ordinary upload of the same file, if it is still on disk.

        Re-uploading refreshes its upload time, so the orphan sweep gives it a
        new grace period like a fresh upload.
        """
        if payload.get("inLibrary") or payload.get("uploadScope") != "reference" or not payload.get("contentSha256"):
            return None
        rows = connection.execute(
            """
            SELECT * FROM uploaded_references
            WHERE user_id = ? AND content_sha256 = ? AND size_bytes = ?
              AND COALESCE(json_extract(payload, '$.inLibrary'), 0) = 0
              AND COALESCE(upload_scope, 'reference') = 'reference'
            ORDER BY created_at DESC
            """,
            (payload["userId"], payload["contentSha256"], int(payload["sizeBytes"])),
        ).fetchall()
        for row in rows:
            existing = self._decode_uploaded_reference(row)
            checksum = existing["contentSha256"] if existing.get("mediaType", "image") == "image" else None
            if not upload_file_available(existing["path"], existing["sizeBytes"], checksum):
                continue
            now = time.time()
            connection.execute(
                "UPDATE uploaded_references SET created_at = ?, payload = json_set(payload, '$.createdAt', ?) WHERE id = ?",
                (now, now, existing["id"]),
            )
            existing["createdAt"] = now
            return existing
        return None

    def _count_unused_reference_uploads(self, connection: sqlite3.Connection, user_id: str) -> int:
        """Ordinary uploads no task or unfinished plan uses yet (drafts).

        Uploads already used by a generation task are bounded by the byte cap
        and freed when their history is deleted; AI 导演 generated references
        are paid outputs, bounded by the byte cap only.
        """
        used = self._referenced_upload_ids(connection, user_id=user_id)
        return sum(
            1
            for row in connection.execute(
                """
                SELECT id FROM uploaded_references
                WHERE user_id = ? AND COALESCE(json_extract(payload, '$.inLibrary'), 0) = 0
                  AND COALESCE(upload_scope, '') <> 'studio-generated'
                """,
                (user_id,),
            )
            if row["id"] not in used
        )

    def accept_uploaded_reference(
        self, payload: Mapping[str, Any], *, staged_path: Path, count_limit: Optional[int], total_limit: int,
        library_bytes_limit: Optional[int] = None,
        authorize: Optional[Callable[[sqlite3.Connection], object]] = None,
    ) -> Dict[str, Any]:
        """Atomically admit an upload; file move is compensated if commit fails.

        ``count_limit`` caps library images for library uploads and unused
        drafts for ordinary uploads; ``None`` skips the count cap.
        """
        destination = Path(str(payload["path"]))
        moved = False
        try:
            with self.transaction() as connection:
                # A browser session may change while buffering or decoding media.
                # Check it before both idempotent reads and publication under this lock.
                if authorize is not None:
                    authorize(connection)
                if payload.get("uploadKey"):
                    row = connection.execute(
                        "SELECT * FROM uploaded_references WHERE user_id = ? AND upload_scope = ? AND upload_key = ?",
                        (payload["userId"], payload["uploadScope"], payload["uploadKey"]),
                    ).fetchone()
                    if row is not None:
                        existing = self._decode_uploaded_reference(row)
                        if existing.get("contentSha256") != payload["contentSha256"] or existing["sizeBytes"] != payload["sizeBytes"]:
                            raise IdempotencyConflictError("上传重试标识对应的文件内容不同，请重新选择文件")
                        checksum = existing["contentSha256"] if existing.get("mediaType", "image") == "image" else None
                        if not upload_file_available(existing["path"], existing["sizeBytes"], checksum):
                            raise IdempotencyConflictError("此前上传的文件已不可用，请重新选择文件")
                        return existing
                reusable = self._reusable_reference_upload(connection, payload)
                if reusable is not None:
                    return reusable
                if count_limit is not None:
                    if payload.get("inLibrary"):
                        library_count = connection.execute(
                            "SELECT COUNT(*) FROM uploaded_references "
                            "WHERE user_id = ? AND COALESCE(json_extract(payload, '$.inLibrary'),0) = 1",
                            (payload["userId"],),
                        ).fetchone()[0]
                        if library_count >= count_limit:
                            raise UploadQuotaError(f"资产库最多保存 {count_limit} 张图片", kind="library_count")
                    elif self._count_unused_reference_uploads(connection, payload["userId"]) >= count_limit:
                        raise UploadQuotaError(
                            f"还没用到任务里的参考素材已达上限（最多 {count_limit} 个）", kind="reference_count",
                        )
                total_bytes = connection.execute(
                    "SELECT COALESCE(SUM(size_bytes),0) FROM uploaded_references WHERE user_id = ?",
                    (payload["userId"],),
                ).fetchone()[0]
                if total_bytes + int(payload["sizeBytes"]) > total_limit:
                    raise UploadQuotaError("参考素材存储空间已达到账号上限，请删除不再需要的历史记录或资产库图片后重试")
                if payload.get("inLibrary") and library_bytes_limit is not None:
                    library_bytes = connection.execute(
                        "SELECT COALESCE(SUM(size_bytes),0) FROM uploaded_references "
                        "WHERE user_id = ? AND COALESCE(json_extract(payload, '$.inLibrary'),0) = 1",
                        (payload["userId"],),
                    ).fetchone()[0]
                    if library_bytes + int(payload["sizeBytes"]) > library_bytes_limit:
                        raise UploadQuotaError(
                            f"资产库空间已满（上限 {library_bytes_limit / 1048576:g} MB），请删除不再需要的图片后重试",
                            kind="library_bytes",
                        )
                destination.parent.mkdir(parents=True, exist_ok=True)
                staged_path.replace(destination)
                moved = True
                return self.upsert_uploaded_reference(payload, connection=connection)
        except BaseException:
            if moved:
                destination.unlink(missing_ok=True)
            raise

    def get_uploaded_reference(
        self, reference_id: str, *, connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        with (self.connection() if connection is None else nullcontext(connection)) as active:
            row = active.execute(
                "SELECT * FROM uploaded_references WHERE id = ?",
                (reference_id,),
            ).fetchone()
            if row is None:
                raise RecordNotFoundError("Uploaded reference not found")
            return self._decode_uploaded_reference(row)

    def list_uploaded_references(
        self,
        *,
        user_id: Optional[str] = None,
        library_only: bool = False,
        reference_ids: Optional[Sequence[str]] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM uploaded_references"
        clauses: List[str] = []
        parameters: List[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            parameters.append(user_id)
        if library_only:
            clauses.append("COALESCE(json_extract(payload, '$.inLibrary'), 0) = 1")
        if reference_ids is not None:
            if not reference_ids:
                return []
            clauses.append("id IN (SELECT value FROM json_each(?))")
            parameters.append(json.dumps(list(reference_ids)))
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC"
        with (self.connection() if connection is None else nullcontext(connection)) as active:
            return [
                self._decode_uploaded_reference(row)
                for row in active.execute(sql, parameters)
            ]

    def list_referenced_upload_ids(self, *, user_id: Optional[str] = None) -> set[str]:
        """Upload ids still in use: referenced by any agent run payload
        (image/video/audio slots), saved in a user's asset library, read by a
        running inspiration report, or named by an unfinished AI 导演 plan.

        Runs of every status count: a failed or cancelled task can still be
        restored as an editable draft, so its reference inputs stay protected.
        """
        with self.connection() as connection:
            return self._referenced_upload_ids(connection, user_id=user_id)

    @staticmethod
    def _referenced_upload_ids(connection: sqlite3.Connection, *, user_id: Optional[str] = None) -> set[str]:
        run_filter = "WHERE agent_runs.user_id = ?" if user_id else ""
        owner_filter = "AND user_id = ?" if user_id else ""
        sql = f"""
            SELECT DISTINCT j.value AS ref_id
            FROM agent_runs, json_each(COALESCE(json_extract(agent_runs.payload, '$.imageIds'), '[]')) AS j {run_filter}
            UNION
            SELECT DISTINCT j.value AS ref_id
            FROM agent_runs, json_each(COALESCE(json_extract(agent_runs.payload, '$.videoIds'), '[]')) AS j {run_filter}
            UNION
            SELECT DISTINCT j.value AS ref_id
            FROM agent_runs, json_each(COALESCE(json_extract(agent_runs.payload, '$.audioIds'), '[]')) AS j {run_filter}
            UNION
            SELECT id AS ref_id
            FROM uploaded_references
            WHERE json_extract(payload, '$.inLibrary') = 1 {owner_filter}
            UNION
            SELECT reference_id AS ref_id FROM studio_inspiration_reports
            WHERE status IN ('queued', 'running') AND reference_id <> '' {owner_filter}
        """
        parameters = [user_id] * 5 if user_id else []
        referenced = {row["ref_id"] for row in connection.execute(sql, parameters) if row["ref_id"]}
        # Uploads named in an assistant plan that has not finished yet are
        # in use too, even before any run exists for them, and so are the
        # references such a plan generated for its later shots.
        for row in connection.execute(
            f"""
            SELECT payload FROM studio_agent_actions
            WHERE kind = 'generation_plan' AND status IN ('pending', 'running', 'partial') {owner_filter}
            """,
            [user_id] if user_id else [],
        ):
            try:
                shots = json.loads(row["payload"]).get("shots") or []
            except (ValueError, AttributeError):
                continue
            for shot in shots:
                shot = shot or {}
                request = shot.get("request") or {}
                for key in ("imageIds", "videoIds", "audioIds"):
                    referenced.update(str(item) for item in request.get(key) or [] if item)
                if shot.get("generatedReferenceId"):
                    referenced.add(str(shot["generatedReferenceId"]))
        return referenced

    def detach_unused_uploads(
        self, *, user_id: Optional[str], cutoff: float,
        generated_without_grace: bool = False, reference_id: Optional[str] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> List[Dict[str, Any]]:
        """Select and detach old, unused references under the same write lock.

        A concurrent generation, plan edit or duplicate upload may claim a
        reference right up to the start of this transaction. Unlink files
        only after committing, without holding the SQLite lock during I/O.
        """
        filters = ["(created_at < ? OR (? AND upload_scope = 'studio-generated'))",
                   "COALESCE(json_extract(payload, '$.inLibrary'), 0) = 0"]
        params: List[Any] = [cutoff, generated_without_grace]
        if user_id is not None:
            filters.append("user_id = ?")
            params.append(user_id)
        if reference_id is not None:
            filters.append("id = ?")
            params.append(reference_id)
        with self._write_scope(connection) as active:
            rows = active.execute(
                "SELECT id, user_id, path FROM uploaded_references WHERE " + " AND ".join(filters), params,
            ).fetchall()
            if not rows:
                return []
            used = self._referenced_upload_ids(active, user_id=user_id)
            removed = [{"id": row["id"], "userId": row["user_id"], "path": row["path"]}
                       for row in rows if row["id"] not in used]
            for offset in range(0, len(removed), 500):
                ids = [record["id"] for record in removed[offset:offset + 500]]
                marks = ",".join("?" for _ in ids)
                active.execute(f"DELETE FROM uploaded_references WHERE id IN ({marks})", ids)
            return removed

    def delete_uploaded_reference(self, reference_id: str) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute(
                """DELETE FROM uploaded_references WHERE id = ? AND NOT EXISTS (
                    SELECT 1 FROM studio_inspiration_reports WHERE reference_id=uploaded_references.id
                    AND status IN ('queued', 'running')
                )""",
                (reference_id,),
            )
            return cursor.rowcount > 0


    # Jimeng account pool, audit events, and scheduler leases

    @staticmethod
    def _decode_jimeng_account(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "displayName": row["display_name"],
                "enabled": bool(row["enabled"]),
                "loginState": row["login_state"],
                "healthState": row["health_state"],
                "region": row["region"],
                "backend": row["backend"],
                "maxConcurrency": row["max_concurrency"],
                "tokenPoolFile": row["token_pool_file"],
                "homeDir": row["home_dir"],
                "tokenCount": row["token_count"],
                "totalCredit": row["total_credit"],
                "lastError": row["last_error"],
                "lastLoginAt": row["last_login_at"],
                "lastHealthAt": row["last_health_at"],
                "lastUsedAt": row["last_used_at"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
            }
        )
        return payload

    def create_jimeng_account(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        account_id = _required_text(normalized, "id")
        display_name = _required_text(normalized, "displayName", "display_name")
        token_pool_file = _required_text(normalized, "tokenPoolFile", "token_pool_file")
        home_dir = _required_text(normalized, "homeDir", "home_dir")
        enabled = bool(_pick(normalized, "enabled", default=True))
        login_state = _optional_text(normalized, "loginState", "login_state") or "not_logged_in"
        health_state = _optional_text(normalized, "healthState", "health_state") or "offline"
        region = (_optional_text(normalized, "region") or "cn").lower()
        backend = (_optional_text(normalized, "backend") or "legacy").lower()
        max_concurrency = max(1, min(int(_pick(normalized, "maxConcurrency", "max_concurrency", default=1)), 10))
        token_count = max(0, int(_pick(normalized, "tokenCount", "token_count", default=0)))
        total_credit_value = _pick(normalized, "totalCredit", "total_credit")
        total_credit = int(total_credit_value) if total_credit_value is not None else None
        now = time.time()
        created_at = float(_pick(normalized, "createdAt", "created_at", default=now))
        updated_at = float(_pick(normalized, "updatedAt", "updated_at", default=created_at))
        normalized.update(
            {
                "id": account_id,
                "displayName": display_name,
                "enabled": enabled,
                "loginState": login_state,
                "healthState": health_state,
                "region": region,
                "backend": backend,
                "maxConcurrency": max_concurrency,
                "tokenPoolFile": token_pool_file,
                "homeDir": home_dir,
                "tokenCount": token_count,
                "totalCredit": total_credit,
                "lastError": _optional_text(normalized, "lastError", "last_error"),
                "lastLoginAt": _pick(normalized, "lastLoginAt", "last_login_at"),
                "lastHealthAt": _pick(normalized, "lastHealthAt", "last_health_at"),
                "lastUsedAt": _pick(normalized, "lastUsedAt", "last_used_at"),
                "createdAt": created_at,
                "updatedAt": updated_at,
            }
        )
        with self._write_scope(connection) as active_connection:
            try:
                active_connection.execute(
                    """
                    INSERT INTO jimeng_accounts (
                        id, display_name, enabled, login_state, health_state, region,
                        backend, max_concurrency, token_pool_file, home_dir, token_count,
                        total_credit, last_error, last_login_at, last_health_at,
                        last_used_at, created_at, updated_at, payload
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        account_id,
                        display_name,
                        int(enabled),
                        login_state,
                        health_state,
                        region,
                        backend,
                        max_concurrency,
                        token_pool_file,
                        home_dir,
                        token_count,
                        total_credit,
                        normalized["lastError"],
                        normalized["lastLoginAt"],
                        normalized["lastHealthAt"],
                        normalized["lastUsedAt"],
                        created_at,
                        updated_at,
                        _json_dump(normalized),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise IdempotencyConflictError("Jimeng account already exists") from exc
            return self.get_jimeng_account(account_id, connection=active_connection)

    def ensure_jimeng_account(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        account_id = _required_text(payload, "id")
        with self._write_scope(connection) as active_connection:
            row = active_connection.execute(
                "SELECT * FROM jimeng_accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
            if row is not None:
                return self._decode_jimeng_account(row)
            return self.create_jimeng_account(payload, connection=active_connection)

    def get_jimeng_account(
        self,
        account_id: str,
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        if connection is not None:
            row = connection.execute(
                "SELECT * FROM jimeng_accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
        else:
            with self.connection() as active_connection:
                row = active_connection.execute(
                    "SELECT * FROM jimeng_accounts WHERE id = ?",
                    (account_id,),
                ).fetchone()
        if row is None:
            raise RecordNotFoundError("Jimeng account not found")
        return self._decode_jimeng_account(row)

    def list_jimeng_accounts(
        self, *, connection: Optional[sqlite3.Connection] = None,
    ) -> List[Dict[str, Any]]:
        if connection is None:
            with self.connection() as owned:
                return self.list_jimeng_accounts(connection=owned)
        return [
            self._decode_jimeng_account(row)
            for row in connection.execute("SELECT * FROM jimeng_accounts ORDER BY created_at ASC, id ASC")
        ]

    def update_jimeng_account(
        self,
        account_id: str,
        updates: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        allowed_fields = {
            "displayName",
            "enabled",
            "loginState",
            "healthState",
            "region",
            "backend",
            "maxConcurrency",
            "tokenPoolFile",
            "homeDir",
            "tokenCount",
            "totalCredit",
            "lastError",
            "lastLoginAt",
            "lastHealthAt",
            "lastUsedAt",
            # Official dreamina CLI OAuth state (persisted in the JSON payload
            # column; no schema migration required).
            "officialLoginState",
            "officialCredit",
            "officialCheckedAt",
            "officialLastLoginAt",
            # jimeng-novel (即梦短剧 CLI) login and canvas of the account, also
            # kept in the JSON payload column.
            "novelLoginState",
            "novelCredit",
            "novelCheckedAt",
            "novelLastLoginAt",
            "novelExpiresAt",
            "novelLastError",
            "novelProjectId",
            "novelProjectMonth",
        }
        with self._write_scope(connection) as active_connection:
            current = self.get_jimeng_account(account_id, connection=active_connection)
            for key, value in updates.items():
                if key in allowed_fields:
                    current[key] = value
            current["enabled"] = bool(current.get("enabled", True))
            current["maxConcurrency"] = max(1, min(int(current.get("maxConcurrency") or 1), 10))
            current["tokenCount"] = max(0, int(current.get("tokenCount") or 0))
            current["updatedAt"] = time.time()
            active_connection.execute(
                """
                UPDATE jimeng_accounts
                SET display_name = ?, enabled = ?, login_state = ?, health_state = ?,
                    region = ?, backend = ?, max_concurrency = ?, token_pool_file = ?,
                    home_dir = ?, token_count = ?, total_credit = ?, last_error = ?,
                    last_login_at = ?, last_health_at = ?, last_used_at = ?,
                    updated_at = ?, payload = ?
                WHERE id = ?
                """,
                (
                    current["displayName"],
                    int(current["enabled"]),
                    current["loginState"],
                    current["healthState"],
                    current["region"],
                    current["backend"],
                    current["maxConcurrency"],
                    current["tokenPoolFile"],
                    current["homeDir"],
                    current["tokenCount"],
                    current.get("totalCredit"),
                    current.get("lastError"),
                    current.get("lastLoginAt"),
                    current.get("lastHealthAt"),
                    current.get("lastUsedAt"),
                    current["updatedAt"],
                    _json_dump(current),
                    account_id,
                ),
            )
            return self.get_jimeng_account(account_id, connection=active_connection)

    @staticmethod
    def _decode_jimeng_account_event(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "accountId": row["account_id"],
                "eventType": row["event_type"],
                "actor": row["actor"],
                "message": row["message"],
                "createdAt": row["created_at"],
            }
        )
        return payload

    def append_jimeng_account_event(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        event_id = _required_text(normalized, "id")
        account_id = _required_text(normalized, "accountId", "account_id")
        event_type = _required_text(normalized, "eventType", "event_type")
        actor = _optional_text(normalized, "actor")
        message = _required_text(normalized, "message")
        created_at = float(_pick(normalized, "createdAt", "created_at", default=time.time()))
        normalized.update(
            {
                "id": event_id,
                "accountId": account_id,
                "eventType": event_type,
                "actor": actor,
                "message": message,
                "createdAt": created_at,
            }
        )
        with self._write_scope(connection) as active_connection:
            active_connection.execute(
                """
                INSERT INTO jimeng_account_events (
                    id, account_id, event_type, actor, message, created_at, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, account_id, event_type, actor, message, created_at, _json_dump(normalized)),
            )
            row = active_connection.execute(
                "SELECT * FROM jimeng_account_events WHERE id = ?",
                (event_id,),
            ).fetchone()
            assert row is not None
            return self._decode_jimeng_account_event(row)

    def list_jimeng_account_events(
        self,
        *,
        account_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM jimeng_account_events"
        parameters: List[Any] = []
        if account_id:
            sql += " WHERE account_id = ?"
            parameters.append(account_id)
        sql += " ORDER BY created_at DESC LIMIT ?"
        parameters.append(max(1, min(int(limit), 500)))
        with self.connection() as connection:
            return [
                self._decode_jimeng_account_event(row)
                for row in connection.execute(sql, parameters)
            ]

    def acquire_jimeng_account_lease(
        self,
        *,
        lease_id: str,
        account_id: str,
        run_id: str,
        scene_id: str,
        max_concurrency: int,
        ttl_seconds: float,
        bypass_queue: bool = False,
        now: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        acquired_at = time.time() if now is None else float(now)
        expires_at = acquired_at + max(1.0, float(ttl_seconds))
        concurrency = max(1, int(max_concurrency))
        with self.transaction() as connection:
            connection.execute(
                "DELETE FROM jimeng_account_leases WHERE expires_at <= ?",
                (acquired_at,),
            )
            existing = connection.execute(
                "SELECT * FROM jimeng_account_leases WHERE run_id = ? AND scene_id = ?",
                (run_id, scene_id),
            ).fetchone()
            if existing is not None:
                return None
            active_count = connection.execute(
                "SELECT COUNT(*) FROM jimeng_account_leases "
                "WHERE account_id = ? AND expires_at > ? "
                "AND COALESCE(json_extract(payload, '$.bypassQueue'), 0) = 0",
                (account_id, acquired_at),
            ).fetchone()[0]
            if not bypass_queue and int(active_count) >= concurrency:
                return None
            payload = {
                "id": lease_id,
                "accountId": account_id,
                "runId": run_id,
                "sceneId": scene_id,
                "acquiredAt": acquired_at,
                "expiresAt": expires_at,
                "bypassQueue": bool(bypass_queue),
            }
            connection.execute(
                """
                INSERT INTO jimeng_account_leases (
                    id, account_id, run_id, scene_id, acquired_at, expires_at, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lease_id, account_id, run_id, scene_id, acquired_at, expires_at, _json_dump(payload)),
            )
            return payload

    def jimeng_account_in_use(
        self, account_id: str, novel_account_id: str, *, connection: sqlite3.Connection,
    ) -> bool:
        """Recheck live claims and orders before removing or moving the slot."""
        if connection.execute(
            "SELECT 1 FROM jimeng_account_leases WHERE account_id = ? AND expires_at > ? LIMIT 1",
            (account_id, time.time()),
        ).fetchone():
            return True
        return self.has_unsettled_account_orders(account_id, novel_account_id, connection=connection)

    def has_unsettled_account_orders(
        self, account_id: str, novel_account_id: Optional[str] = None, *, connection: sqlite3.Connection,
    ) -> bool:
        # Manual review rows are terminal for the scheduler and can fall
        # out of its cache. A completed shot can also await final delivery.
        return connection.execute(
            """
            SELECT 1 FROM agent_runs r JOIN shots s ON s.run_id = r.id
            WHERE s.account_id IN (?, ?) AND (
                r.stage = 'manual_reconciliation'
                OR (r.status IN ('queued', 'generating', 'reconciling') AND
                    (json_extract(s.payload, '$.externalTaskId') IS NOT NULL
                     OR json_extract(s.payload, '$.externalSubmissionUncertain') = 1))
                OR (r.status = 'failed' AND json_extract(s.payload, '$.externalReconciliationState') = 'pending')
            ) LIMIT 1
            """,
            (account_id, novel_account_id),
        ).fetchone() is not None

    def delete_jimeng_account(
        self, account_id: str, *, expected_updated_at: float, novel_account_id: str,
        authorize: Optional[Callable[[StateStore, sqlite3.Connection], object]] = None,
    ) -> bool:
        """Only remove the same disabled, unencumbered slot checked by the pool."""
        with self.transaction() as connection:
            if authorize:
                authorize(self, connection)
            record = self.get_jimeng_account(account_id, connection=connection)
            if record["enabled"] or record["updatedAt"] != expected_updated_at or record.get("source") == "environment":
                return False
            if self.jimeng_account_in_use(account_id, novel_account_id, connection=connection):
                return False
            cursor = connection.execute("DELETE FROM jimeng_accounts WHERE id = ?", (account_id,))
            return cursor.rowcount > 0

    def renew_jimeng_account_lease(
        self,
        lease_id: str,
        *,
        ttl_seconds: float,
        now: Optional[float] = None,
    ) -> bool:
        """Extend a live lease; False when it was already released."""
        renewed_at = time.time() if now is None else float(now)
        expires_at = renewed_at + max(1.0, float(ttl_seconds))
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE jimeng_account_leases "
                "SET expires_at = ?, payload = json_set(payload, '$.expiresAt', ?) "
                "WHERE id = ?",
                (expires_at, expires_at, lease_id),
            )
            return cursor.rowcount > 0

    def has_jimeng_scene_lease(
        self,
        run_id: str,
        scene_id: str,
        *,
        now: Optional[float] = None,
    ) -> bool:
        """Whether a live lease already owns this scene (on any account)."""
        checked_at = time.time() if now is None else float(now)
        with self.connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM jimeng_account_leases "
                "WHERE run_id = ? AND scene_id = ? AND expires_at > ? LIMIT 1",
                (run_id, scene_id, checked_at),
            ).fetchone()
            return row is not None

    @staticmethod
    def _decode_jimeng_account_lease(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "accountId": row["account_id"],
                "runId": row["run_id"],
                "sceneId": row["scene_id"],
                "acquiredAt": row["acquired_at"],
                "expiresAt": row["expires_at"],
            }
        )
        return payload

    def release_jimeng_account_lease(self, lease_id: str) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM jimeng_account_leases WHERE id = ?",
                (lease_id,),
            )
            return cursor.rowcount > 0

    def release_jimeng_account_leases_for_run(
        self, run_id: str, *, connection: Optional[sqlite3.Connection] = None,
    ) -> int:
        normalized_run_id = str(run_id or "").strip()
        if not normalized_run_id:
            raise ValueError("run_id is required")
        if connection is None:
            with self.transaction() as owned_connection:
                return self.release_jimeng_account_leases_for_run(normalized_run_id, connection=owned_connection)
        cursor = connection.execute("DELETE FROM jimeng_account_leases WHERE run_id = ?", (normalized_run_id,))
        return max(0, int(cursor.rowcount))

    def release_stale_jimeng_account_leases(
        self,
        *,
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Release leases that cannot belong to an executable scene.

        Leases survive process restarts so overlapping backend processes cannot
        use the same account. A terminal run or scene can never resume through
        the generation scheduler, however, so retaining its lease only blocks
        unrelated work until the long generation deadline expires.
        """
        current_time = time.time() if now is None else float(now)
        with self.transaction() as connection:
            rows = list(
                connection.execute(
                    """
                    SELECT leases.*
                    FROM jimeng_account_leases AS leases
                    LEFT JOIN agent_runs AS runs
                        ON runs.id = leases.run_id
                    LEFT JOIN shots
                        ON shots.id = leases.scene_id
                        AND shots.run_id = leases.run_id
                    WHERE leases.expires_at <= ?
                       OR runs.id IS NULL
                       OR runs.status NOT IN ('queued', 'generating')
                       OR shots.id IS NULL
                       OR shots.status NOT IN ('waiting', 'generating')
                    ORDER BY leases.acquired_at ASC
                    """,
                    (current_time,),
                )
            )
            if rows:
                placeholders = ",".join("?" for _ in rows)
                connection.execute(
                    f"DELETE FROM jimeng_account_leases WHERE id IN ({placeholders})",
                    [row["id"] for row in rows],
                )
            return [self._decode_jimeng_account_lease(row) for row in rows]

    def list_jimeng_account_leases(
        self,
        *,
        account_id: Optional[str] = None,
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        current_time = time.time() if now is None else float(now)
        sql = "SELECT * FROM jimeng_account_leases WHERE expires_at > ?"
        parameters: List[Any] = [current_time]
        if account_id:
            sql += " AND account_id = ?"
            parameters.append(account_id)
        sql += " ORDER BY acquired_at ASC"
        with self.connection() as connection:
            return [
                self._decode_jimeng_account_lease(row)
                for row in connection.execute(sql, parameters)
            ]

    # Atomic financial transition and recovery

    def apply_credit_change(
        self,
        *,
        user_id: str,
        amount: int,
        transaction: Mapping[str, Any],
        user_updates: Optional[Mapping[str, Any]] = None,
        run: Optional[Mapping[str, Any]] = None,
        shots: Iterable[Mapping[str, Any]] = (),
        allow_negative_balance: bool = False,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        transaction_payload = dict(transaction)
        run_payload = dict(run) if run is not None else None
        shot_payloads = list(shots)
        transaction_id = _required_text(transaction_payload, "id")
        transaction_type = _required_text(transaction_payload, "type")
        run_id = _optional_text(transaction_payload, "runId", "run_id")
        if run_id is None and run_payload is not None:
            run_id = _required_text(run_payload, "id")
        if run_payload is None and shot_payloads:
            raise ValueError("A run is required when shots are part of a credit transition")
        amount = int(amount)
        supplied_amount = _pick(transaction_payload, "amount")
        if supplied_amount is not None and int(supplied_amount) != amount:
            raise ValueError("Transaction amount does not match the requested balance change")

        with self._write_scope(connection) as active_connection:
            existing = self._find_credit_transaction(
                active_connection,
                transaction_id=transaction_id,
                run_id=run_id,
                transaction_type=transaction_type,
            )
            if existing is not None:
                if (
                    existing["userId"] != user_id
                    or int(existing["amount"]) != amount
                    or existing["type"] != transaction_type
                    or existing.get("runId") != run_id
                ):
                    raise IdempotencyConflictError("Credit transition conflicts with an existing transaction")
                current_user = self._get_user_from_connection(active_connection, user_id=user_id)
                existing_run: Optional[Dict[str, Any]] = None
                if run_id and self._run_exists(active_connection, run_id):
                    row = active_connection.execute(
                        "SELECT * FROM agent_runs WHERE id = ?",
                        (run_id,),
                    ).fetchone()
                    assert row is not None
                    existing_run = self._decode_agent_run(row)
                return {
                    "applied": False,
                    "balance": current_user["creditBalance"],
                    "transaction": existing,
                    "run": existing_run,
                    "shots": self._list_shots_from_connection(active_connection, run_id) if run_id else [],
                }

            user = self._get_user_from_connection(active_connection, user_id=user_id)
            next_balance = int(user["creditBalance"]) + amount
            if next_balance < 0 and not allow_negative_balance:
                raise InsufficientBalanceError(
                    f"Balance change would make user {user_id} negative: {next_balance}"
                )
            now = time.time()
            if user_updates:
                protected_fields = {"id", "email", "creditBalance", "credit_balance"}
                user.update(
                    {
                        key: value
                        for key, value in user_updates.items()
                        if key not in protected_fields
                    }
                )
            user["creditBalance"] = next_balance
            user["updatedAt"] = now
            self.upsert_user(user, connection=active_connection)

            transaction_payload.update(
                {
                    "userId": user_id,
                    "userEmail": user["email"],
                    "amount": amount,
                    "balanceAfter": next_balance,
                    "runId": run_id,
                    "createdAt": float(
                        _pick(transaction_payload, "createdAt", "created_at", default=now)
                    ),
                }
            )
            stored_transaction = self.append_credit_transaction(
                transaction_payload,
                connection=active_connection,
            )

            stored_run: Optional[Dict[str, Any]] = None
            stored_shots: List[Dict[str, Any]] = []
            if run_payload is not None:
                run_payload.setdefault("userId", user_id)
                run_payload.setdefault("userEmail", user["email"])
                stored_run = self.upsert_agent_run(run_payload, connection=active_connection)
                effective_run_id = stored_run["id"]
                if run_id and effective_run_id != run_id:
                    raise IdempotencyConflictError("Transaction run id does not match the persisted run")
                for shot in shot_payloads:
                    stored_shots.append(
                        self.upsert_shot(
                            shot,
                            default_run_id=effective_run_id,
                            connection=active_connection,
                        )
                    )
            return {
                "applied": True,
                "balance": next_balance,
                "transaction": stored_transaction,
                "run": stored_run,
                "shots": stored_shots,
            }

    @staticmethod
    def _run_exists(connection: sqlite3.Connection, run_id: str) -> bool:
        return connection.execute("SELECT 1 FROM agent_runs WHERE id = ?", (run_id,)).fetchone() is not None

    def _list_shots_from_connection(
        self,
        connection: sqlite3.Connection,
        run_id: str,
    ) -> List[Dict[str, Any]]:
        rows = connection.execute(
            "SELECT * FROM shots WHERE run_id = ? ORDER BY created_at, id",
            (run_id,),
        )
        return [self._decode_shot(row) for row in rows]

    def recover_active_state(
        self,
        *,
        statuses: Sequence[str] = ACTIVE_RUN_STATUSES,
    ) -> Dict[str, Any]:
        runs = self.list_agent_runs(statuses=statuses)
        run_ids = [run["id"] for run in runs]
        shots: List[Dict[str, Any]] = []
        idempotency: List[Dict[str, str]] = []
        with self.connection() as connection:
            if run_ids:
                placeholders = ",".join("?" for _ in run_ids)
                shots = [
                    self._decode_shot(row)
                    for row in connection.execute(
                        f"SELECT * FROM shots WHERE run_id IN ({placeholders}) ORDER BY created_at, id",
                        run_ids,
                    )
                ]
            idempotency = [
                {
                    "userId": row["user_id"],
                    "idempotencyKey": row["idempotency_key"],
                    "runId": row["id"],
                }
                for row in connection.execute(
                    """
                    SELECT id, user_id, idempotency_key
                    FROM agent_runs
                    WHERE idempotency_key IS NOT NULL
                    """
                )
            ]
        return {
            "runs": runs,
            "shots": shots,
            "uploadedReferences": self.list_uploaded_references(),
            "idempotency": idempotency,
        }

    # Legacy JSON migration

    def migrate_legacy_json(
        self,
        *,
        users_path: Path | str,
        transactions_path: Path | str,
    ) -> Dict[str, int]:
        users_file = Path(users_path)
        transactions_file = Path(transactions_path)
        marker_key = "legacy_json_migration_v1"
        with self.transaction() as connection:
            marker = connection.execute(
                "SELECT value FROM schema_metadata WHERE key = ?",
                (marker_key,),
            ).fetchone()
            if marker is not None:
                stored_result = json.loads(marker["value"])
                return {
                    "users": int(stored_result.get("users", 0)),
                    "credit_transactions": int(stored_result.get("credit_transactions", 0)),
                }

            # A database that already contains application data predates the
            # persistent marker. Never replay stale JSON over newer balances.
            existing_users = int(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0])
            existing_transactions = int(
                connection.execute("SELECT COUNT(*) FROM credit_transactions").fetchone()[0]
            )
            if existing_users or existing_transactions:
                result = {"users": 0, "credit_transactions": 0}
                connection.execute(
                    "INSERT INTO schema_metadata (key, value, updated_at) VALUES (?, ?, ?)",
                    (marker_key, json.dumps(result, sort_keys=True), time.time()),
                )
                return result

            raw_users: Any = {}
            raw_transactions: Any = []
            if users_file.exists():
                raw_users = json.loads(users_file.read_text(encoding="utf-8-sig"))
            if transactions_file.exists():
                raw_transactions = json.loads(transactions_file.read_text(encoding="utf-8-sig"))

            users = self._normalize_legacy_users(raw_users)
            if not isinstance(raw_transactions, list):
                raise ValueError("Legacy credit transactions must be a JSON array")

            for user in users:
                legacy_user = dict(user)
                legacy_user.setdefault(
                    "emailVerifiedAt",
                    float(_pick(legacy_user, "createdAt", "created_at", default=time.time())),
                )
                self.upsert_user(legacy_user, connection=connection)

            migrated_transactions = 0
            for item in raw_transactions:
                if not isinstance(item, dict):
                    raise ValueError("Legacy credit transaction entries must be JSON objects")
                transaction = dict(item)
                user_id = _optional_text(transaction, "userId", "user_id")
                user_email = _optional_text(transaction, "userEmail", "user_email")
                user: Optional[Dict[str, Any]] = None
                if user_id:
                    try:
                        user = self._get_user_from_connection(connection, user_id=user_id)
                    except RecordNotFoundError:
                        user = None
                if user is None and user_email:
                    try:
                        user = self._get_user_from_connection(connection, email=user_email)
                    except RecordNotFoundError:
                        user = None
                if user is None:
                    if not user_email:
                        raise ValueError("Legacy transaction references an unknown user") from None
                    placeholder_id = user_id or self._legacy_user_id(user_email)
                    user = self.upsert_user(
                        {
                            "id": placeholder_id,
                            "email": user_email,
                            "name": user_email.split("@", 1)[0],
                            "passwordHash": "unusable-migrated-account",
                            "creditBalance": int(
                                _pick(transaction, "balanceAfter", "balance_after", default=0)
                            ),
                            "role": "user",
                            "status": "disabled",
                            "createdAt": float(
                                _pick(transaction, "createdAt", "created_at", default=time.time())
                            ),
                        },
                        connection=connection,
                    )
                assert user is not None
                transaction["userId"] = user["id"]
                transaction["userEmail"] = user["email"]
                if not _optional_text(transaction, "id"):
                    transaction["id"] = self._legacy_transaction_id(transaction)
                self.append_credit_transaction(transaction, connection=connection)
                migrated_transactions += 1
            result = {"users": len(users), "credit_transactions": migrated_transactions}
            connection.execute(
                "INSERT INTO schema_metadata (key, value, updated_at) VALUES (?, ?, ?)",
                (marker_key, json.dumps(result, sort_keys=True), time.time()),
            )
            return result

    @classmethod
    def _normalize_legacy_users(cls, raw_users: Any) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        if isinstance(raw_users, dict):
            entries = raw_users.items()
        elif isinstance(raw_users, list):
            entries = ((None, item) for item in raw_users)
        else:
            raise ValueError("Legacy users must be a JSON object or array")
        for email_key, item in entries:
            if not isinstance(item, dict):
                raise ValueError("Legacy user entries must be JSON objects")
            user = dict(item)
            email = _optional_text(user, "email") or (
                str(email_key).strip().lower() if email_key is not None else None
            )
            if not email:
                raise ValueError("Legacy user is missing an email")
            user["email"] = email.lower()
            if not _optional_text(user, "id"):
                user["id"] = cls._legacy_user_id(email)
            normalized.append(user)
        return normalized

    @staticmethod
    def _legacy_user_id(email: str) -> str:
        value = uuid.uuid5(uuid.NAMESPACE_URL, f"dreamina-user:{email.lower()}")
        return f"user-legacy-{value.hex}"

    @staticmethod
    def _legacy_transaction_id(payload: Mapping[str, Any]) -> str:
        digest = hashlib.sha256(_json_dump(payload).encode("utf-8")).hexdigest()[:32]
        return f"credit-legacy-{digest}"

    # ------------------------------------------------------------------
    # External worker jobs (home-PC ComfyUI lane)
    # ------------------------------------------------------------------

    def _decode_worker_job(self, row: sqlite3.Row) -> Dict[str, Any]:
        params = json.loads(row["params"] or "{}")
        # A successful upload stores a private digest in the existing JSON.
        # Never expose it in the parameters returned to a worker.
        digest = params.pop("_resultSha256", None)
        return {
            "id": row["id"],
            "provider": row["provider"],
            "runId": row["run_id"],
            "sceneId": row["scene_id"],
            "userId": row["user_id"],
            "template": row["template"],
            "status": row["status"],
            "workerId": row["worker_id"],
            "progress": int(row["progress"] or 0),
            "stage": row["stage"],
            "params": params,
            "resultDigest": digest if row["status"] == "succeeded" else None,
            "inputs": json.loads(row["inputs"] or "[]"),
            "resultPath": row["result_path"],
            "error": row["error"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "claimedAt": row["claimed_at"],
            "progressAt": row["progress_at"],
        }

    def create_worker_job(
        self, payload: Mapping[str, Any], *, connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        job_id = _required_text(payload, "id")
        now = float(payload.get("createdAt") or time.time())
        params = dict(payload.get("params") or {})
        params.pop("_resultSha256", None)
        with self._write_scope(connection) as connection:
            connection.execute(
                "INSERT INTO worker_jobs ("
                "id, provider, run_id, scene_id, user_id, template, status, progress, "
                "params, inputs, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?)",
                (
                    job_id,
                    _required_text(payload, "provider"),
                    _required_text(payload, "runId"),
                    _required_text(payload, "sceneId"),
                    _required_text(payload, "userId"),
                    _required_text(payload, "template"),
                    json.dumps(params, ensure_ascii=False),
                    json.dumps(payload.get("inputs") or [], ensure_ascii=False),
                    now,
                    now,
                ),
            )
            row = connection.execute("SELECT * FROM worker_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._decode_worker_job(row)

    def bind_worker_job(
        self, *, provider: str, run_id: str, scene_id: str, user_id: str,
        job_id: Optional[str] = None, create: Optional[Mapping[str, Any]] = None,
        expire_reason: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Publish the pull job and its receipt together, including on legacy recovery."""
        with self.transaction() as connection:
            parent = connection.execute(
                """SELECT r.status, json_extract(s.payload, '$.externalTaskId') AS receipt,
                          EXISTS (SELECT 1 FROM credit_transactions WHERE run_id = r.id AND type = 'refund') AS refunded
                   FROM agent_runs r JOIN shots s ON s.run_id = r.id
                   WHERE r.id = ? AND r.user_id = ? AND s.id = ?""",
                (run_id, user_id, scene_id),
            ).fetchone()
            if not parent or parent["status"] not in ("generating", "queued") or parent["refunded"]:
                raise IdempotencyConflictError("本地生成任务已关闭或已退款")
            receipt = parent["receipt"] or job_id
            if job_id and receipt != job_id:
                raise IdempotencyConflictError("本地生成任务回执已变更")
            # Before atomic binding a crash could leave an already claimed job
            # without a receipt. Never pick arbitrarily among multiple orphans.
            candidates = connection.execute(
                """SELECT * FROM worker_jobs WHERE run_id = ? AND scene_id = ?
                   AND (? IS NULL OR id = ?) LIMIT 2""",
                (run_id, scene_id, receipt, receipt),
            ).fetchall()
            if candidates:
                row = candidates[0]
                if len(candidates) != 1 or row["provider"] != provider or row["user_id"] != user_id:
                    raise IdempotencyConflictError("本地生成任务回执不唯一或归属不一致")
                job = self._decode_worker_job(row)
            elif receipt:
                raise IdempotencyConflictError("找不到原本地生成任务，已阻止重复派发")
            elif create is None:
                return None
            else:
                job = self.create_worker_job(
                    {**create, "provider": provider, "runId": run_id, "sceneId": scene_id, "userId": user_id},
                    connection=connection,
                )
            if not parent["receipt"]:
                connection.execute(
                    """UPDATE shots SET payload = json_set(payload, '$.externalTaskId', ?)
                       WHERE id = ? AND run_id = ?""", (job["id"], scene_id, run_id),
                )
            if expire_reason and job["status"] in ("pending", "claimed", "running"):
                self.cancel_worker_jobs(connection, run_id, expire_reason)
                job.update(status="cancelled", error=expire_reason)
            return job

    @staticmethod
    def cancel_worker_jobs(connection: sqlite3.Connection, run_id: str, reason: str) -> None:
        connection.execute(
            """UPDATE worker_jobs SET status = 'cancelled', stage = 'cancelled', error = ?, updated_at = ?
               WHERE run_id = ? AND status IN ('pending', 'claimed', 'running')""",
            (reason, time.time(), run_id),
        )

    _BOUND_WORKER_JOB = """
        AND EXISTS (SELECT 1 FROM agent_runs r JOIN shots s ON r.id = s.run_id
                    WHERE r.id = worker_jobs.run_id AND r.user_id = worker_jobs.user_id
                      AND r.status = 'generating' AND s.id = worker_jobs.scene_id
                      AND json_extract(s.payload, '$.externalTaskId') = worker_jobs.id)
        AND NOT EXISTS (SELECT 1 FROM credit_transactions WHERE run_id = worker_jobs.run_id AND type = 'refund')
    """

    def get_worker_job(self, job_id: str, *, require_active_run: bool = False) -> Dict[str, Any]:
        with self.transaction(immediate=False) as connection:
            row = connection.execute("SELECT * FROM worker_jobs WHERE id = ?", (job_id,)).fetchone()
            if row and require_active_run and not connection.execute(
                "SELECT 1 FROM worker_jobs WHERE id = ?" + self._BOUND_WORKER_JOB, (job_id,),
            ).fetchone():
                raise IdempotencyConflictError("Job is not active for this run")
        if row is None:
            raise RecordNotFoundError(f"Worker job not found: {job_id}")
        return self._decode_worker_job(row)

    def claim_worker_job(self, *, provider: str, worker_id: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        claimed_at = time.time() if now is None else now
        with self.transaction() as connection:
            # The home PC has one slot, including jobs claimed before a server restart.
            if connection.execute(
                "SELECT 1 FROM worker_jobs WHERE provider = ? AND status IN ('claimed', 'running')"
                + self._BOUND_WORKER_JOB + " LIMIT 1", (provider,),
            ).fetchone():
                return None
            row = connection.execute(
                "SELECT id FROM worker_jobs WHERE provider = ? AND status = 'pending'"
                + self._BOUND_WORKER_JOB + " ORDER BY created_at, id LIMIT 1",
                (provider,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE worker_jobs SET status = 'claimed', worker_id = ?, claimed_at = ?, progress_at = ?, "
                "updated_at = ?, stage = 'claimed' WHERE id = ? AND status = 'pending'",
                (worker_id, claimed_at, claimed_at, claimed_at, row["id"]),
            )
            claimed = connection.execute("SELECT * FROM worker_jobs WHERE id = ?", (row["id"],)).fetchone()
        return self._decode_worker_job(claimed)

    def update_worker_job(
        self,
        job_id: str,
        *,
        expected_statuses: Optional[Sequence[str]] = None,
        worker_id: Optional[str] = None,
        expected_progress_at: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
        **fields: Any,
    ) -> Optional[Dict[str, Any]]:
        """Update a job only while its status (and owning worker) still match."""
        columns = {
            "status": "status",
            "progress": "progress",
            "stage": "stage",
            "resultPath": "result_path",
            "error": "error",
            "progressAt": "progress_at",
        }
        assignments = []
        values: List[Any] = []
        for key, value in fields.items():
            if key == "resultDigest" and fields.get("status") == "succeeded":
                assignments.append("params = json_set(params, '$._resultSha256', ?)")
                values.append(value)
                continue
            if key not in columns:
                raise ValueError(f"Unsupported worker job field: {key}")
            assignments.append(f"{columns[key]} = ?")
            values.append(value)
        assignments.append("updated_at = ?")
        values.append(time.time())
        conditions = ["id = ?"]
        values.append(job_id)
        if expected_statuses:
            conditions.append(f"status IN ({', '.join('?' for _ in expected_statuses)})")
            values.extend(expected_statuses)
        if worker_id is not None:
            conditions.append("worker_id = ?")
            values.append(worker_id)
        if expected_progress_at is not None:
            conditions.append("progress_at = ?")
            values.append(expected_progress_at)
        with self._write_scope(connection) as connection:
            cursor = connection.execute(
                f"UPDATE worker_jobs SET {', '.join(assignments)} WHERE {' AND '.join(conditions)}"
                + (self._BOUND_WORKER_JOB if worker_id is not None else ""),
                values,
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute("SELECT * FROM worker_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._decode_worker_job(row)

    def list_worker_jobs(
        self,
        *,
        provider: str,
        statuses: Optional[Sequence[str]] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        query = "SELECT * FROM worker_jobs WHERE provider = ?"
        values: List[Any] = [provider]
        if statuses:
            query += f" AND status IN ({', '.join('?' for _ in statuses)})"
            values.extend(statuses)
        query += " ORDER BY created_at DESC LIMIT ?"
        values.append(max(1, min(int(limit), 500)))
        with self.transaction(immediate=False) as connection:
            rows = connection.execute(query, values).fetchall()
        return [self._decode_worker_job(row) for row in rows]

    def has_user_totp(self, user_id: str) -> bool:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT enabled FROM user_totp_mfa WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            return bool(row and row["enabled"])

    def get_user_totp(
        self, user_id: str, *, connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        with (self.connection() if connection is None else nullcontext(connection)) as active:
            row = active.execute(
                "SELECT * FROM user_totp_mfa WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                return None
            try:
                recovery_hashes = json.loads(row["recovery_hashes_json"] or "[]")
            except (TypeError, ValueError):
                recovery_hashes = []
            return {
                "userId": row["user_id"],
                "secretEnc": row["secret_enc"],
                "enabled": bool(row["enabled"]),
                "recoveryHashes": list(recovery_hashes) if isinstance(recovery_hashes, list) else [],
                "lastUsedStep": row["last_used_step"],
                "createdAt": float(row["created_at"]),
                "updatedAt": float(row["updated_at"]),
            }

    def upsert_user_totp_setup(
        self,
        user_id: str,
        *,
        secret_enc: str,
        recovery_hashes: Sequence[str],
        now: float,
        connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        with self._write_scope(connection) as active:
            active.execute(
                """
                INSERT INTO user_totp_mfa
                    (user_id, secret_enc, enabled, recovery_hashes_json, last_used_step, created_at, updated_at)
                VALUES (?, ?, 0, ?, NULL, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    secret_enc = excluded.secret_enc,
                    enabled = 0,
                    recovery_hashes_json = excluded.recovery_hashes_json,
                    last_used_step = NULL,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    secret_enc,
                    json.dumps(list(recovery_hashes), separators=(",", ":")),
                    float(now),
                    float(now),
                ),
            )

    def enable_user_totp(
        self,
        user_id: str,
        *,
        last_used_step: Optional[int],
        now: float,
        connection: Optional[sqlite3.Connection] = None,
    ) -> bool:
        with self._write_scope(connection) as active:
            cursor = active.execute(
                """
                UPDATE user_totp_mfa
                SET enabled = 1, last_used_step = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (last_used_step, float(now), user_id),
            )
            return cursor.rowcount > 0

    def update_user_totp_verification(
        self,
        user_id: str,
        *,
        last_used_step: Optional[int] = None,
        recovery_hashes: Optional[Sequence[str]] = None,
        now: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        assignments = ["updated_at = ?"]
        values: List[Any] = [float(time.time() if now is None else now)]
        if last_used_step is not None:
            assignments.append("last_used_step = ?")
            values.append(int(last_used_step))
        if recovery_hashes is not None:
            assignments.append("recovery_hashes_json = ?")
            values.append(json.dumps(list(recovery_hashes), separators=(",", ":")))
        values.append(user_id)
        with self._write_scope(connection) as active:
            active.execute(
                f"UPDATE user_totp_mfa SET {', '.join(assignments)} WHERE user_id = ?",
                values,
            )

    def delete_user_totp(self, user_id: str, *, connection: Optional[sqlite3.Connection] = None) -> bool:
        with self._write_scope(connection) as active:
            cursor = active.execute(
                "DELETE FROM user_totp_mfa WHERE user_id = ?",
                (user_id,),
            )
            return cursor.rowcount > 0

    # --- computers connected for 「我的 agent」 ---------------------------------

    @staticmethod
    def _local_agent_bridge(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"], "userId": row["user_id"], "name": row["name"],
            "platform": row["platform"], "createdAt": float(row["created_at"]),
        }

    def create_local_agent_bridge(
        self, *, bridge_id: str, user_id: str, token_hash: str, name: str, platform: str, now: float,
        connection: Optional[sqlite3.Connection] = None,
    ) -> None:
        with self._write_scope(connection) as active:
            active.execute(
                "INSERT INTO local_agent_bridges (id, user_id, token_hash, name, platform, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (bridge_id, user_id, token_hash, name, platform, float(now)),
            )

    def get_local_agent_bridge(
        self, *, token_hash: str, connection: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        with (self.connection() if connection is None else nullcontext(connection)) as active:
            row = active.execute(
                "SELECT * FROM local_agent_bridges WHERE token_hash = ?", (token_hash,),
            ).fetchone()
        return self._local_agent_bridge(row) if row else None

    def local_agent_owner(self, bridge_id: str) -> Optional[Dict[str, Any]]:
        with self.connection() as connection:
            row = connection.execute(
                """SELECT u.* FROM users u JOIN local_agent_bridges b ON u.id = b.user_id
                   WHERE b.id = ? AND u.status = 'active'""", (bridge_id,),
            ).fetchone()
        return self._decode_user(row) if row else None

    def list_local_agent_bridges(
        self, user_id: str, *, connection: Optional[sqlite3.Connection] = None,
    ) -> List[Dict[str, Any]]:
        with (self.connection() if connection is None else nullcontext(connection)) as active:
            rows = active.execute(
                "SELECT * FROM local_agent_bridges WHERE user_id = ? ORDER BY created_at", (user_id,),
            ).fetchall()
        return [self._local_agent_bridge(row) for row in rows]

    def delete_local_agent_bridge(
        self, bridge_id: str, *, user_id: str, connection: Optional[sqlite3.Connection] = None,
    ) -> bool:
        with self._write_scope(connection) as active:
            return active.execute(
                "DELETE FROM local_agent_bridges WHERE id = ? AND user_id = ?", (bridge_id, user_id),
            ).rowcount > 0

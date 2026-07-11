from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence


ACTIVE_RUN_STATUSES = ("queued", "planning", "awaiting_confirmation", "generating", "assembling")


class StateStoreError(RuntimeError):
    """Base error raised by the persistence layer."""


class RecordNotFoundError(StateStoreError):
    pass


class IdempotencyConflictError(StateStoreError):
    pass


class InsufficientBalanceError(StateStoreError):
    pass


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
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            try:
                yield connection
            except BaseException:
                connection.rollback()
                raise
            else:
                connection.commit()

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
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS ux_agent_runs_user_idempotency
                    ON agent_runs(user_id, idempotency_key)
                    WHERE idempotency_key IS NOT NULL;
                CREATE INDEX IF NOT EXISTS ix_agent_runs_status_updated
                    ON agent_runs(status, updated_at DESC);
                CREATE INDEX IF NOT EXISTS ix_agent_runs_user_updated
                    ON agent_runs(user_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS ix_agent_runs_user_created
                    ON agent_runs(user_id, created_at DESC);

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

                CREATE TABLE IF NOT EXISTS schema_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                PRAGMA user_version = 3;
                """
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
                "SELECT id FROM users WHERE email = ? COLLATE NOCASE",
                (email,),
            ).fetchone()
            if existing_email is not None and existing_email["id"] != user_id:
                raise IdempotencyConflictError(f"Email {email} already belongs to another user")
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

    def get_user(self, *, user_id: Optional[str] = None, email: Optional[str] = None) -> Dict[str, Any]:
        with self.connection() as connection:
            return self._get_user_from_connection(connection, user_id=user_id, email=email)

    def list_users(self, *, status: Optional[str] = None, limit: Optional[int] = None) -> List[Dict[str, Any]]:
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
        with self.connection() as connection:
            return [self._decode_user(row) for row in connection.execute(sql, parameters)]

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
        sql = "SELECT * FROM credit_transactions"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(0, int(limit)))
        with self.connection() as connection:
            return [self._decode_credit_transaction(row) for row in connection.execute(sql, parameters)]

    def get_credit_transaction(self, transaction_id: str) -> Dict[str, Any]:
        with self.connection() as connection:
            transaction = self._find_credit_transaction(
                connection,
                transaction_id=transaction_id,
            )
            if transaction is None:
                raise RecordNotFoundError("Credit transaction not found")
            return transaction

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
            return self._decode_agent_run(row)

    def get_agent_run(self, run_id: str) -> Dict[str, Any]:
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise RecordNotFoundError("Agent run not found")
            return self._decode_agent_run(row)

    def find_agent_run_by_idempotency(self, user_id: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM agent_runs WHERE user_id = ? AND idempotency_key = ?",
                (user_id, idempotency_key),
            ).fetchone()
            return self._decode_agent_run(row) if row is not None else None

    def list_agent_runs(
        self,
        *,
        user_id: Optional[str] = None,
        statuses: Optional[Sequence[str]] = None,
        limit: Optional[int] = None,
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
        sql = "SELECT * FROM agent_runs"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(0, int(limit)))
        with self.connection() as connection:
            return [self._decode_agent_run(row) for row in connection.execute(sql, parameters)]

    def count_agent_runs(
        self,
        *,
        user_id: str,
        statuses: Optional[Sequence[str]] = None,
        created_after: Optional[float] = None,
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
        with self.connection() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) FROM agent_runs WHERE {' AND '.join(clauses)}",
                parameters,
            ).fetchone()
            return int(row[0])

    def list_agent_runs_for_recovery(self) -> List[Dict[str, Any]]:
        recovery_statuses = ("queued", "planning", "generating", "assembling", "failed")
        placeholders = ",".join("?" for _ in recovery_statuses)
        recovered: List[Dict[str, Any]] = []
        with self.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM agent_runs WHERE status IN ({placeholders}) ORDER BY updated_at",
                recovery_statuses,
            )
            for row in rows:
                run = self._decode_agent_run(row)
                if run["status"] != "failed" or (
                    run.get("creditChargedAt")
                    and not run.get("creditRefundedAt")
                    and int(run.get("creditCost") or 0) > 0
                ):
                    recovered.append(run)
        return recovered

    def delete_agent_run(self, run_id: str) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute("DELETE FROM agent_runs WHERE id = ?", (run_id,))
            return cursor.rowcount > 0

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

    def get_shot(self, shot_id: str) -> Dict[str, Any]:
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
            if row is None:
                raise RecordNotFoundError("Shot not found")
            return self._decode_shot(row)

    def list_shots(
        self,
        *,
        run_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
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
        with self.connection() as connection:
            return [self._decode_shot(row) for row in connection.execute(sql, parameters)]

    def delete_shot(self, shot_id: str) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute("DELETE FROM shots WHERE id = ?", (shot_id,))
            return cursor.rowcount > 0

    # Recharge requests

    @staticmethod
    def _decode_recharge_request(row: sqlite3.Row) -> Dict[str, Any]:
        payload = _json_load(row["payload"])
        payload.update(
            {
                "id": row["id"],
                "userId": row["user_id"],
                "userEmail": row["user_email"],
                "packageId": row["package_id"],
                "credits": row["credits"],
                "priceCny": row["price_cny"],
                "status": row["status"],
                "createdAt": row["created_at"],
                "handledAt": row["handled_at"],
                "handledBy": row["handled_by"],
                "adminNote": row["admin_note"],
            }
        )
        return payload

    def create_recharge_request(
        self,
        payload: Mapping[str, Any],
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        normalized = dict(payload)
        request_id = _required_text(normalized, "id")
        user_id = _required_text(normalized, "userId", "user_id")
        user_email = _required_text(normalized, "userEmail", "user_email").lower()
        package_id = _required_text(normalized, "packageId", "package_id")
        credits = int(_pick(normalized, "credits"))
        price_cny = float(_pick(normalized, "priceCny", "price_cny"))
        status = _optional_text(normalized, "status") or "pending"
        if status not in {"pending", "approved", "rejected"}:
            raise ValueError("Unsupported recharge request status")
        created_at = float(_pick(normalized, "createdAt", "created_at", default=time.time()))
        normalized.update(
            {
                "id": request_id,
                "userId": user_id,
                "userEmail": user_email,
                "packageId": package_id,
                "credits": credits,
                "priceCny": price_cny,
                "status": status,
                "createdAt": created_at,
            }
        )
        with self._write_scope(connection) as active_connection:
            existing = active_connection.execute(
                "SELECT * FROM recharge_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
            if existing is not None:
                decoded = self._decode_recharge_request(existing)
                if decoded["userId"] != user_id or decoded["packageId"] != package_id:
                    raise IdempotencyConflictError("Recharge request id has conflicting data")
                return decoded
            try:
                active_connection.execute(
                    """
                    INSERT INTO recharge_requests (
                        id, user_id, user_email, package_id, credits, price_cny,
                        status, created_at, handled_at, handled_by, admin_note, payload
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?)
                    """,
                    (
                        request_id,
                        user_id,
                        user_email,
                        package_id,
                        credits,
                        price_cny,
                        status,
                        created_at,
                        _json_dump(normalized),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                pending = active_connection.execute(
                    """
                    SELECT * FROM recharge_requests
                    WHERE user_id = ? AND package_id = ? AND status = 'pending'
                    """,
                    (user_id, package_id),
                ).fetchone()
                if status == "pending" and pending is not None:
                    return self._decode_recharge_request(pending)
                raise IdempotencyConflictError("Recharge request conflicts with existing data") from exc
            row = active_connection.execute(
                "SELECT * FROM recharge_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
            assert row is not None
            return self._decode_recharge_request(row)

    def get_recharge_request(
        self,
        request_id: str,
        *,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        if connection is not None:
            row = connection.execute(
                "SELECT * FROM recharge_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
        else:
            with self.connection() as active_connection:
                row = active_connection.execute(
                    "SELECT * FROM recharge_requests WHERE id = ?",
                    (request_id,),
                ).fetchone()
        if row is None:
            raise RecordNotFoundError("Recharge request not found")
        return self._decode_recharge_request(row)

    def list_recharge_requests(
        self,
        *,
        user_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        parameters: List[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            parameters.append(user_id)
        if status:
            clauses.append("status = ?")
            parameters.append(status)
        sql = "SELECT * FROM recharge_requests"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC LIMIT ?"
        parameters.append(max(1, min(int(limit), 500)))
        with self.connection() as connection:
            return [
                self._decode_recharge_request(row)
                for row in connection.execute(sql, parameters)
            ]

    def update_recharge_request(
        self,
        request_id: str,
        *,
        status: str,
        handled_by: Optional[str] = None,
        admin_note: Optional[str] = None,
        handled_at: Optional[float] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        if status not in {"pending", "approved", "rejected"}:
            raise ValueError("Unsupported recharge request status")
        with self._write_scope(connection) as active_connection:
            current = self.get_recharge_request(request_id, connection=active_connection)
            payload = dict(current)
            payload.update(
                {
                    "status": status,
                    "handledAt": handled_at if handled_at is not None else time.time(),
                    "handledBy": handled_by,
                    "adminNote": admin_note,
                }
            )
            active_connection.execute(
                """
                UPDATE recharge_requests
                SET status = ?, handled_at = ?, handled_by = ?, admin_note = ?, payload = ?
                WHERE id = ?
                """,
                (
                    status,
                    payload["handledAt"],
                    handled_by,
                    admin_note,
                    _json_dump(payload),
                    request_id,
                ),
            )
            return self.get_recharge_request(request_id, connection=active_connection)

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
            active_connection.execute(
                """
                INSERT INTO uploaded_references (id, user_id, name, path, created_at, payload)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    user_id = excluded.user_id,
                    name = excluded.name,
                    path = excluded.path,
                    payload = excluded.payload
                """,
                (reference_id, user_id, name, path, created_at, _json_dump(normalized)),
            )
            return normalized

    def get_uploaded_reference(self, reference_id: str) -> Dict[str, Any]:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM uploaded_references WHERE id = ?",
                (reference_id,),
            ).fetchone()
            if row is None:
                raise RecordNotFoundError("Uploaded reference not found")
            return self._decode_uploaded_reference(row)

    def list_uploaded_references(self, *, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM uploaded_references"
        parameters: List[Any] = []
        if user_id:
            sql += " WHERE user_id = ?"
            parameters.append(user_id)
        sql += " ORDER BY created_at DESC"
        with self.connection() as connection:
            return [
                self._decode_uploaded_reference(row)
                for row in connection.execute(sql, parameters)
            ]

    def delete_uploaded_reference(self, reference_id: str) -> bool:
        with self.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM uploaded_references WHERE id = ?",
                (reference_id,),
            )
            return cursor.rowcount > 0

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
                self.upsert_user(user, connection=connection)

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

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend.state_store import (
    IdempotencyConflictError,
    InsufficientBalanceError,
    StateStore,
)


class StateStoreTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "state.sqlite3"
        self.store = StateStore(self.database_path, busy_timeout_ms=10000)

    def tearDown(self):
        self.temp_dir.cleanup()

    def add_user(self, *, user_id="user-1", email="user@example.com", balance=100):
        return self.store.upsert_user(
            {
                "id": user_id,
                "email": email,
                "name": "测试用户",
                "passwordHash": "stored-password-hash",
                "creditBalance": balance,
                "role": "user",
                "status": "active",
                "createdAt": 1000.0,
            }
        )

    def test_database_pragmas_and_required_tables(self):
        info = self.store.database_info()

        self.assertEqual(info["journal_mode"].lower(), "wal")
        self.assertEqual(info["synchronous"], 2)
        self.assertEqual(info["foreign_keys"], 1)
        self.assertEqual(info["busy_timeout"], 10000)
        self.assertEqual(info["user_version"], 15)

        with self.store.connection() as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        self.assertTrue(
            {
                "users",
                "credit_transactions",
                "operating_expenses",
                "operating_expense_rules",
                "agent_runs",
                "shots",
                "recharge_requests",
                "uploaded_references",
                "schema_metadata",
                "email_verification_challenges",
                "jimeng_accounts",
                "jimeng_account_events",
                "jimeng_account_leases",
                "studio_agent_conversations",
                "studio_agent_actions",
            }.issubset(tables)
        )

    def test_legacy_retry_switches_keep_their_backoff_and_cannot_reuse_a_pre_upgrade_enable(self):
        self.add_user()
        for rid in ("stopped", "deferred", "other"):
            self.store.upsert_agent_run({"id": rid, "userId": "user-1", "status": "failed", "updatedAt": 5000})
        with self.store.transaction() as connection:
            fields = [row["name"] for row in connection.execute("PRAGMA table_info(agent_runs)")]
            if "retry_revision" in fields:
                connection.execute("ALTER TABLE agent_runs DROP COLUMN retry_revision")
            connection.executemany(
                """INSERT INTO agent_run_auto_retries(root_run_id,run_id,enabled,attempts,max_credit_cost,retry_after)
                   VALUES(?,?,?,2,10,2000000000)""", [(rid, rid, rid == "deferred") for rid in ("stopped", "deferred")],
            )
        before = [self.store.get_agent_run_retry(rid) for rid in ("stopped", "deferred")]
        migrated = StateStore(self.database_path)
        self.assertEqual(before, [migrated.get_agent_run_retry(rid) for rid in ("stopped", "deferred")])
        # A runtime progress snapshot must not overwrite a stop marker.
        migrated.upsert_agent_run(migrated.get_agent_run("stopped"))
        with StateStore(self.database_path).connection() as connection:
            self.assertEqual(dict(connection.execute("SELECT id, retry_revision FROM agent_runs")),
                             {"deferred": 1, "stopped": 1, "other": 0})
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_existing_conversation_migrates_and_options_survive_reopen(self):
        self.add_user()
        self.store.create_studio_conversation(conversation_id="conv-migration", user_id="user-1", title="原对话")
        # Reproduce the v8 conversation table with real history in place.
        with self.store.connection() as connection:
            connection.execute("ALTER TABLE studio_agent_conversations DROP COLUMN reasoning_effort")
            connection.execute("ALTER TABLE studio_agent_conversations DROP COLUMN video_mode")
            connection.execute("PRAGMA user_version = 8")
        reopened = StateStore(self.database_path)
        conversation = reopened.get_studio_conversation("conv-migration")
        self.assertEqual(conversation["title"], "原对话")
        self.assertEqual(conversation["reasoningEffort"], "high")
        self.assertEqual(conversation["videoMode"], "preset")
        self.assertFalse(reopened.set_studio_conversation_options(
            conversation_id="conv-migration", user_id="another-user", reasoning_effort="max", video_mode="frames2video"))
        self.assertTrue(reopened.set_studio_conversation_options(
            conversation_id="conv-migration", user_id="user-1", reasoning_effort="max", video_mode="frames2video"))
        migrated = StateStore(self.database_path).get_studio_conversation("conv-migration")
        self.assertEqual((migrated["reasoningEffort"], migrated["videoMode"]), ("max", "frames2video"))

    def test_activity_backfill_uses_direct_submission_and_preserves_login_metadata(self):
        self.add_user()
        self.store.update_user_metadata("user-1", changes={"lastLoginAt": 1100}, increments=("loginCount",))
        for run in (
            {"id": "direct", "createdAt": 2000},
            {"id": "retry", "createdAt": 3000, "autoRetryRootId": "direct"},
            {"id": "director", "createdAt": 4000, "idempotencyKey": "studio-plan:plan-1:1:r1"},
        ):
            self.store.upsert_agent_run({**run, "userId": "user-1", "updatedAt": 5000})
        with self.store.connection() as connection:
            connection.execute("DELETE FROM schema_metadata WHERE key = 'user-activity-v1'")

        migrated = StateStore(self.database_path)
        user = migrated.get_user(user_id="user-1")
        self.assertEqual((user["lastActiveAt"], user["lastLoginAt"], user["loginCount"]), (2000, 1100, 1))
        self.assertTrue(migrated.record_user_activity("user-1", observed_at=6000, since=5940, token_version=0))
        self.assertFalse(migrated.record_user_activity("user-1", observed_at=6020, since=5960, token_version=0))
        self.assertFalse(migrated.record_user_activity("user-1", observed_at=6200, since=6140, token_version=1))
        self.assertEqual(StateStore(self.database_path).get_user(user_id="user-1")["lastActiveAt"], 6000)

    def test_count_agent_runs_can_exclude_legacy_creation_modes(self):
        self.add_user()
        for run_id, creation_mode in (("run-single", "single"), ("run-long", "long")):
            self.store.upsert_agent_run(
                {
                    "id": run_id,
                    "userId": "user-1",
                    "status": "queued",
                    "stage": "queued",
                    "creationMode": creation_mode,
                    "createdAt": 1001.0,
                    "updatedAt": 1001.0,
                }
            )

        self.assertEqual(
            self.store.count_agent_runs(
                user_id="user-1",
                statuses=("queued",),
                creation_mode="single",
            ),
            1,
        )

    def test_jimeng_account_pool_state_events_and_leases(self):
        account = self.store.create_jimeng_account(
            {
                "id": "jimeng-test",
                "displayName": "即梦高级账号 01",
                "region": "cn",
                "backend": "legacy",
                "maxConcurrency": 1,
                "tokenPoolFile": str(Path(self.temp_dir.name) / "account/token-pool.json"),
                "homeDir": str(Path(self.temp_dir.name) / "account"),
            }
        )
        self.assertTrue(account["enabled"])
        self.assertEqual(account["loginState"], "not_logged_in")

        updated = self.store.update_jimeng_account(
            account["id"],
            {
                "enabled": False,
                "loginState": "logged_in",
                "healthState": "healthy",
                "tokenCount": 1,
                "lastLoginAt": 1000.0,
            },
        )
        self.assertFalse(updated["enabled"])
        self.assertEqual(updated["tokenCount"], 1)

        event = self.store.append_jimeng_account_event(
            {
                "id": "event-1",
                "accountId": account["id"],
                "eventType": "disabled",
                "actor": "admin@example.com",
                "message": "账号已停用",
                "createdAt": 1001.0,
            }
        )
        self.assertEqual(event["accountId"], account["id"])
        self.assertEqual(len(self.store.list_jimeng_account_events(account_id=account["id"])), 1)

        first_lease = self.store.acquire_jimeng_account_lease(
            lease_id="lease-1",
            account_id=account["id"],
            run_id="run-1",
            scene_id="scene-1",
            max_concurrency=1,
            ttl_seconds=60,
            now=2000.0,
        )
        blocked_lease = self.store.acquire_jimeng_account_lease(
            lease_id="lease-2",
            account_id=account["id"],
            run_id="run-2",
            scene_id="scene-2",
            max_concurrency=1,
            ttl_seconds=60,
            now=2001.0,
        )
        self.assertIsNotNone(first_lease)
        self.assertIsNone(blocked_lease)
        self.assertTrue(self.store.release_jimeng_account_lease("lease-1"))
        self.assertIsNotNone(
            self.store.acquire_jimeng_account_lease(
                lease_id="lease-2",
                account_id=account["id"],
                run_id="run-2",
                scene_id="scene-2",
                max_concurrency=1,
                ttl_seconds=60,
                now=2001.0,
            )
        )

    def test_terminal_run_and_scene_leases_are_released_without_touching_active_work(self):
        account = self.store.create_jimeng_account(
            {
                "id": "jimeng-cleanup",
                "displayName": "Cleanup account",
                "region": "cn",
                "backend": "official",
                "maxConcurrency": 3,
                "tokenPoolFile": str(Path(self.temp_dir.name) / "account/token-pool.json"),
                "homeDir": str(Path(self.temp_dir.name) / "account"),
            }
        )
        self.add_user()
        run_payloads = [
            {
                "id": "run-active",
                "userId": "user-1",
                "userEmail": "user@example.com",
                "status": "queued",
                "stage": "jimeng_queued",
                "createdAt": 1000.0,
                "updatedAt": 1000.0,
            },
            {
                "id": "run-terminal",
                "userId": "user-1",
                "userEmail": "user@example.com",
                "status": "failed",
                "stage": "failed",
                "createdAt": 1000.0,
                "updatedAt": 1000.0,
            },
        ]
        for payload in run_payloads:
            self.store.upsert_agent_run(payload)
        self.store.upsert_shot(
            {
                "id": "scene-active",
                "runId": "run-active",
                "status": "waiting",
                "createdAt": 1000.0,
                "updatedAt": 1000.0,
            }
        )
        self.store.upsert_shot(
            {
                "id": "scene-terminal",
                "runId": "run-terminal",
                "status": "failed",
                "createdAt": 1000.0,
                "updatedAt": 1000.0,
            }
        )
        for lease_id, run_id, scene_id in (
            ("lease-active", "run-active", "scene-active"),
            ("lease-terminal", "run-terminal", "scene-terminal"),
        ):
            self.assertIsNotNone(
                self.store.acquire_jimeng_account_lease(
                    lease_id=lease_id,
                    account_id=account["id"],
                    run_id=run_id,
                    scene_id=scene_id,
                    max_concurrency=3,
                    ttl_seconds=600,
                    now=1000.0,
                )
            )

        released = self.store.release_stale_jimeng_account_leases(now=1100.0)

        self.assertEqual([lease["id"] for lease in released], ["lease-terminal"])
        self.assertEqual(
            [lease["id"] for lease in self.store.list_jimeng_account_leases(now=1100.0)],
            ["lease-active"],
        )
        self.assertEqual(
            self.store.release_jimeng_account_leases_for_run("run-active"),
            1,
        )
        self.assertEqual(self.store.list_jimeng_account_leases(now=1100.0), [])

    def test_email_verification_challenge_lifecycle_and_limits(self):
        challenge = self.store.create_email_verification_challenge(
            {
                "id": "verify-1",
                "email": "USER@example.com",
                "purpose": "register",
                "codeDigest": "digest-1",
                "expiresAt": 1300.0,
                "maxAttempts": 5,
                "createdAt": 1000.0,
                "lastSentAt": 1000.0,
                "requestIpHash": "ip-hash",
            }
        )

        self.assertEqual(challenge["email"], "user@example.com")
        self.assertEqual(
            self.store.count_email_verification_challenges(
                created_after=999.0,
                email="user@example.com",
                purpose="register",
            ),
            1,
        )
        self.store.record_email_verification_attempt("verify-1")
        attempted = self.store.get_email_verification_challenge("verify-1")
        self.assertEqual(attempted["attemptCount"], 1)
        self.store.record_email_verification_delivery(
            "verify-1",
            provider="tencent_ses",
            message_id="qcloud-message-123",
            request_id="qcloud-request-456",
            delivered_at=1001.0,
        )
        delivered = self.store.get_email_verification_challenge("verify-1")
        self.assertEqual(delivered["deliveryProvider"], "tencent_ses")
        self.assertEqual(delivered["providerMessageId"], "qcloud-message-123")
        self.assertEqual(delivered["providerRequestId"], "qcloud-request-456")
        self.assertEqual(delivered["deliveredAt"], 1001.0)

        replacement = self.store.create_email_verification_challenge(
            {
                "id": "verify-2",
                "email": "user@example.com",
                "purpose": "register",
                "codeDigest": "digest-2",
                "expiresAt": 1400.0,
                "maxAttempts": 5,
                "createdAt": 1100.0,
                "lastSentAt": 1100.0,
                "requestIpHash": "ip-hash",
            }
        )
        invalidated = self.store.get_email_verification_challenge("verify-1")
        self.assertIsNotNone(invalidated["consumedAt"])
        self.assertEqual(replacement["attemptCount"], 0)
        self.assertEqual(
            self.store.latest_email_verification_challenge(
                email="user@example.com",
                purpose="register",
            )["id"],
            "verify-2",
        )

    def test_existing_sqlite_users_are_marked_verified_once(self):
        legacy_path = Path(self.temp_dir.name) / "legacy-state.sqlite3"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    credit_balance INTEGER NOT NULL DEFAULT 0,
                    role TEXT NOT NULL DEFAULT 'user',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "legacy-existing",
                    "legacy-existing@example.com",
                    15,
                    "user",
                    "active",
                    1234.0,
                    1234.0,
                    json.dumps(
                        {
                            "id": "legacy-existing",
                            "email": "legacy-existing@example.com",
                            "name": "Existing User",
                            "passwordHash": "legacy-hash",
                            "createdAt": 1234.0,
                        }
                    ),
                ),
            )
            connection.commit()
        finally:
            connection.close()

        migrated_store = StateStore(legacy_path)
        migrated = migrated_store.get_user(email="legacy-existing@example.com")
        self.assertEqual(migrated["emailVerifiedAt"], 1234.0)

    def test_composed_transaction_rolls_back_every_write(self):
        user = self.add_user(balance=100)

        with self.assertRaisesRegex(RuntimeError, "force rollback"):
            with self.store.transaction() as connection:
                changed_user = dict(user)
                changed_user["creditBalance"] = 75
                self.store.upsert_user(changed_user, connection=connection)
                self.store.append_credit_transaction(
                    {
                        "id": "credit-rollback",
                        "userId": user["id"],
                        "userEmail": user["email"],
                        "type": "debit",
                        "amount": -25,
                        "balanceAfter": 75,
                        "runId": "run-rollback",
                        "createdAt": 1001.0,
                    },
                    connection=connection,
                )
                raise RuntimeError("force rollback")

        self.assertEqual(self.store.get_user(user_id=user["id"])["creditBalance"], 100)
        self.assertEqual(self.store.list_credit_transactions(), [])

    def test_metadata_can_share_an_atomic_transaction(self):
        self.assertIsNone(self.store.get_metadata("submission-control"))

        with self.store.transaction() as connection:
            saved = self.store.set_metadata(
                "submission-control",
                {"paused": True, "message": "维护中"},
                connection=connection,
            )
            self.assertEqual(
                self.store.get_metadata("submission-control", connection=connection),
                saved,
            )

        self.assertTrue(self.store.get_metadata("submission-control")["paused"])

        with self.assertRaisesRegex(RuntimeError, "rollback metadata"):
            with self.store.transaction() as connection:
                self.store.set_metadata(
                    "submission-control",
                    {"paused": False},
                    connection=connection,
                )
                raise RuntimeError("rollback metadata")

        self.assertTrue(self.store.get_metadata("submission-control")["paused"])

    def test_credit_change_run_and_shots_commit_atomically_and_idempotently(self):
        user = self.add_user(balance=100)
        run = {
            "id": "run-1",
            "userId": user["id"],
            "userEmail": user["email"],
            "idempotencyKey": "create-request-1",
            "status": "queued",
            "stage": "jimeng_queued",
            "idea": "需要保留在 JSON payload 中的创意",
            "createdAt": 1002.0,
            "updatedAt": 1002.0,
        }
        shots = [{
            "id": "shot-1",
            "status": "waiting",
            "prompt": "单片视频提示词",
            "createdAt": 1002.0,
        }]
        transaction = {
            "id": "credit-1",
            "type": "debit",
            "runId": run["id"],
            "description": "视频生成扣费",
            "createdAt": 1002.0,
        }

        first = self.store.apply_credit_change(
            user_id=user["id"],
            amount=-30,
            transaction=transaction,
            run=run,
            shots=shots,
        )
        retry = self.store.apply_credit_change(
            user_id=user["id"],
            amount=-30,
            transaction={**transaction, "id": "credit-retry"},
            run={**run, "status": "generating"},
            shots=shots,
        )

        self.assertTrue(first["applied"])
        self.assertFalse(retry["applied"])
        self.assertEqual(self.store.get_user(user_id=user["id"])["creditBalance"], 70)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run["id"])), 1)
        self.assertEqual(len(self.store.list_agent_runs()), 1)
        self.assertEqual(len(self.store.list_shots(run_id=run["id"])), 1)
        self.assertEqual(self.store.get_agent_run(run["id"])["idea"], run["idea"])
        self.assertEqual(self.store.get_shot("shot-1")["prompt"], shots[0]["prompt"])

    def test_insufficient_balance_leaves_no_partial_state(self):
        user = self.add_user(balance=5)

        with self.assertRaises(InsufficientBalanceError):
            self.store.apply_credit_change(
                user_id=user["id"],
                amount=-10,
                transaction={
                    "id": "credit-too-large",
                    "type": "debit",
                    "runId": "run-too-large",
                },
                run={
                    "id": "run-too-large",
                    "userId": user["id"],
                    "status": "queued",
                    "stage": "queued",
                },
            )

        self.assertEqual(self.store.get_user(user_id=user["id"])["creditBalance"], 5)
        self.assertEqual(self.store.list_credit_transactions(), [])
        self.assertEqual(self.store.list_agent_runs(), [])

    def test_credit_and_run_unique_keys_reject_conflicting_data(self):
        user = self.add_user(balance=100)
        run = {
            "id": "run-original",
            "userId": user["id"],
            "idempotencyKey": "same-request",
            "status": "queued",
            "stage": "queued",
        }
        original = self.store.upsert_agent_run(run)
        duplicate = self.store.upsert_agent_run({**run, "id": "run-duplicate"})

        self.assertEqual(duplicate["id"], original["id"])
        self.assertEqual(len(self.store.list_agent_runs()), 1)

        self.store.apply_credit_change(
            user_id=user["id"],
            amount=-10,
            transaction={"id": "credit-original", "type": "debit", "runId": original["id"]},
        )
        with self.assertRaises(IdempotencyConflictError):
            self.store.apply_credit_change(
                user_id=user["id"],
                amount=-20,
                transaction={"id": "credit-other", "type": "debit", "runId": original["id"]},
            )

        self.assertEqual(self.store.get_user(user_id=user["id"])["creditBalance"], 90)
        self.assertEqual(len(self.store.list_credit_transactions()), 1)

    def test_novel_node_claim_is_bound_to_owner_and_not_revived_by_a_stale_snapshot(self):
        user = self.add_user()
        self.store.upsert_agent_run({"id": "run", "userId": user["id"], "status": "generating"})
        ref = "novel:p1:ds/node"
        saved = self.store.upsert_shot({
            "id": "shot", "runId": "run", "status": "generating", "accountId": "novel:a",
            "externalTaskId": ref, "novelPreparedNode": ref,
        })

        def claim(account):
            return self.store.claim_novel_node("run", "shot", account, ref)

        self.assertFalse(claim("novel:other"))
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(claim, ["novel:a"] * 8)), 1)
        self.store.upsert_shot(saved)
        self.assertFalse(claim("novel:a"))
        self.assertFalse(self.store.get_shot("shot").get("novelPreparedNode"))

    def test_retiring_a_paid_key_is_atomic_and_keeps_only_a_private_digest(self):
        user = self.add_user()
        run = {"id": "original", "userId": user["id"], "idempotencyKey": "custom:key:1", "status": "completed"}
        self.store.apply_credit_change(
            user_id=user["id"], amount=-10, transaction={"id": "first", "type": "debit"}, run=run,
        )
        with self.assertRaises(sqlite3.OperationalError):
            with self.store.transaction() as connection:
                self.store.delete_agent_run(run["id"], connection=connection)
                raise sqlite3.OperationalError("rollback")
        self.assertEqual(self.store.find_agent_run_by_idempotency(user["id"], run["idempotencyKey"])["id"], run["id"])
        with self.store.connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM retired_run_keys").fetchone()[0], 0)
        self.assertTrue(self.store.delete_agent_run(run["id"]))
        reopened = StateStore(self.database_path)
        with self.assertRaises(IdempotencyConflictError):
            reopened.apply_credit_change(
                user_id=user["id"], amount=-10, transaction={"id": "second", "type": "debit"},
                run={**run, "id": "replacement"},
            )
        self.assertEqual(reopened.get_user(user_id=user["id"])["creditBalance"], 90)
        self.assertEqual(len(reopened.list_credit_transactions()), 1)
        self.assertFalse(reopened.list_agent_runs())
        with reopened.connection() as connection:
            rows = connection.execute("SELECT * FROM retired_run_keys").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].keys(), ["digest"])
            self.assertIsInstance(rows[0][0], bytes)
            self.assertEqual(len(rows[0][0]), 32)

    def test_legacy_json_migration_is_idempotent_and_preserves_payloads(self):
        users_path = Path(self.temp_dir.name) / "users.json"
        transactions_path = Path(self.temp_dir.name) / "credit_transactions.json"
        users_path.write_text(
            json.dumps(
                {
                    "legacy@example.com": {
                        "id": "legacy-user",
                        "name": "旧用户",
                        "email": "legacy@example.com",
                        "passwordHash": "legacy-password-hash",
                        "creditBalance": 65,
                        "role": "user",
                        "status": "active",
                        "createdAt": 500.0,
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8-sig",
        )
        transactions_path.write_text(
            json.dumps(
                [
                    {
                        "id": "legacy-credit",
                        "userId": "legacy-user",
                        "userEmail": "legacy@example.com",
                        "type": "recharge",
                        "amount": 50,
                        "balanceAfter": 65,
                        "description": "旧充值流水",
                        "packageId": "first_trial_50",
                        "createdAt": 501.0,
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8-sig",
        )

        first = self.store.migrate_legacy_json(
            users_path=users_path,
            transactions_path=transactions_path,
        )
        second = self.store.migrate_legacy_json(
            users_path=users_path,
            transactions_path=transactions_path,
        )

        self.assertEqual(first, {"users": 1, "credit_transactions": 1})
        self.assertEqual(second, first)
        self.assertEqual(len(self.store.list_users()), 1)
        self.assertEqual(len(self.store.list_credit_transactions()), 1)
        migrated_user = self.store.get_user(email="LEGACY@example.com")
        migrated_transaction = self.store.list_credit_transactions()[0]
        self.assertEqual(migrated_user["passwordHash"], "legacy-password-hash")
        self.assertEqual(migrated_user["emailVerifiedAt"], 500.0)
        self.assertEqual(migrated_transaction["packageId"], "first_trial_50")

        changed_user = dict(migrated_user)
        changed_user["creditBalance"] = 12
        self.store.upsert_user(changed_user)

        reopened = StateStore(self.database_path)
        restarted_result = reopened.migrate_legacy_json(
            users_path=users_path,
            transactions_path=transactions_path,
        )
        self.assertEqual(restarted_result, first)
        self.assertEqual(reopened.get_user(user_id="legacy-user")["creditBalance"], 12)

    def test_run_shot_and_upload_survive_store_recreation_and_recover(self):
        user = self.add_user()
        self.store.upsert_uploaded_reference(
            {
                "id": "reference-1",
                "userId": user["id"],
                "name": "人物参考.png",
                "path": "/data/uploads/reference-1.png",
                "contentType": "image/png",
                "createdAt": 2000.0,
            }
        )
        self.store.upsert_agent_run(
            {
                "id": "run-recover",
                "userId": user["id"],
                "userEmail": user["email"],
                "idempotencyKey": "recover-request",
                "status": "generating",
                "stage": "jimeng_generating",
                "imageIds": ["reference-1"],
                "createdAt": 2001.0,
                "updatedAt": 2002.0,
            }
        )
        self.store.upsert_shot(
            {
                "id": "shot-recover",
                "runId": "run-recover",
                "status": "generating",
                "progress": 35,
                "accountId": "primary",
                "createdAt": 2001.0,
                "updatedAt": 2002.0,
            }
        )

        reopened = StateStore(self.database_path)
        recovered = reopened.recover_active_state()

        self.assertEqual([run["id"] for run in recovered["runs"]], ["run-recover"])
        self.assertEqual([shot["id"] for shot in recovered["shots"]], ["shot-recover"])
        self.assertEqual(
            [reference["id"] for reference in recovered["uploadedReferences"]],
            ["reference-1"],
        )
        self.assertEqual(recovered["idempotency"][0]["runId"], "run-recover")
        self.assertEqual(reopened.get_shot("shot-recover")["progress"], 35)
        self.assertEqual(
            reopened.get_uploaded_reference("reference-1")["contentType"],
            "image/png",
        )

    def test_recovery_filters_refunded_history_in_one_query(self):
        user = self.add_user()
        with self.store.transaction() as connection:
            for i in range(64):
                run_id = f"run-{i}"
                self.store.upsert_agent_run({
                    "id": run_id, "userId": user["id"], "status": "failed",
                    "creditCost": 10, "creditChargedAt": 100, "creditRefundedAt": 110,
                    "updatedAt": 200 + i, "error": "视频生成超过 10 分钟",
                }, connection=connection)
                self.store.upsert_shot({
                    "id": f"shot-{i}", "runId": run_id, "status": "failed",
                    "externalTaskId": "upstream" if i else None,
                    "externalReconciliationState": " PENDING " if i < 3 else "expired",
                }, connection=connection)
        statements = []
        connect = self.store._connect

        def traced_connection():
            connection = connect()
            connection.set_trace_callback(statements.append)
            return connection

        with patch.object(self.store, "_connect", traced_connection):
            recovered = self.store.list_agent_runs_for_recovery()
        self.assertEqual([row["id"] for row in recovered], ["run-1", "run-2"])
        self.assertEqual(sum(sql.lstrip().upper().startswith("SELECT") for sql in statements), 1)

    def test_recovery_includes_legacy_image_timeout_only_with_receipt(self):
        user = self.add_user()
        self.store.upsert_agent_run({"id": "legacy", "userId": user["id"], "status": "failed"})
        shot = {"id": "image", "runId": "legacy", "status": "failed", "error": "图片生成超过 30 分钟"}
        self.store.upsert_shot(shot)
        self.assertEqual(self.store.list_agent_runs_for_recovery(), [])
        self.store.upsert_shot({**shot, "externalTaskId": "upstream"})
        self.assertEqual([row["id"] for row in self.store.list_agent_runs_for_recovery()], ["legacy"])

    def test_recovery_query_includes_active_and_unsettled_failed_runs(self):
        user = self.add_user()
        runs = [
            {
                "id": "run-generating",
                "userId": user["id"],
                "status": "generating",
                "stage": "jimeng_generating",
            },
            {
                "id": "run-unsettled-failed",
                "userId": user["id"],
                "status": "failed",
                "stage": "failed",
                "creditCost": 10,
                "creditChargedAt": 1000.0,
            },
            {
                "id": "run-settled-failed",
                "userId": user["id"],
                "status": "failed",
                "stage": "failed",
                "creditCost": 10,
                "creditChargedAt": 1000.0,
                "creditRefundedAt": 1001.0,
            },
            {
                "id": "run-settled-late-reconciliation",
                "userId": user["id"],
                "status": "failed",
                "stage": "failed",
                "creditCost": 10,
                "creditChargedAt": 1000.0,
                "creditRefundedAt": 1001.0,
                "error": "视频生成超过 360 分钟，任务已自动终止",
            },
            {
                "id": "run-completed",
                "userId": user["id"],
                "status": "completed",
                "stage": "completed",
            },
        ]
        for run in runs:
            self.store.upsert_agent_run(run)
        self.store.upsert_shot(
            {
                "id": "shot-settled-late-reconciliation",
                "runId": "run-settled-late-reconciliation",
                "status": "failed",
                "externalTaskId": "official-submit-late",
                "externalReconciliationState": "pending",
            }
        )

        recovered_ids = {
            run["id"] for run in self.store.list_agent_runs_for_recovery()
        }

        self.assertIn("run-generating", recovered_ids)
        self.assertIn("run-unsettled-failed", recovered_ids)
        self.assertNotIn("run-settled-failed", recovered_ids)
        self.assertIn("run-settled-late-reconciliation", recovered_ids)
        self.assertNotIn("run-completed", recovered_ids)

    def test_connection_per_operation_is_safe_across_threads(self):
        user = self.add_user(balance=0)

        def add_one(index):
            return self.store.apply_credit_change(
                user_id=user["id"],
                amount=1,
                transaction={
                    "id": f"thread-credit-{index}",
                    "type": "bonus",
                    "runId": f"thread-run-{index}",
                    "description": "并发赠送",
                },
            )

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(add_one, range(20)))

        self.assertTrue(all(result["applied"] for result in results))
        self.assertEqual(self.store.get_user(user_id=user["id"])["creditBalance"], 20)
        self.assertEqual(len(self.store.list_credit_transactions()), 20)

    def test_notifications_and_delivery_outbox_are_persistent_and_idempotent(self):
        user = self.add_user()
        notification_payload = {
            "id": "notification-1",
            "eventKey": "recharge:req-1:pending:user-1",
            "recipientUserId": user["id"],
            "type": "recharge_pending",
            "severity": "urgent",
            "title": "新的充值申请",
            "message": "用户提交了轻量补给充值申请",
            "actionPath": "#/admin",
            "entityId": "req-1",
            "createdAt": 4000.0,
        }
        first = self.store.create_notification(notification_payload)
        duplicate = self.store.create_notification({**notification_payload, "id": "notification-duplicate"})
        self.assertEqual(first["id"], duplicate["id"])
        self.assertEqual(
            [item["id"] for item in self.store.list_notifications(recipient_user_id=user["id"])],
            ["notification-1"],
        )
        read = self.store.mark_notification_read("notification-1", recipient_user_id=user["id"], read_at=4010.0)
        self.assertEqual(read["readAt"], 4010.0)

        delivery_payload = {
            "id": "delivery-1",
            "eventKey": "recharge:req-1:pending:qq",
            "channel": "qq_group",
            "payload": {"content": "新的充值申请"},
            "createdAt": 4000.0,
            "nextAttemptAt": 4000.0,
        }
        delivery = self.store.enqueue_notification_delivery(delivery_payload)
        delivery_duplicate = self.store.enqueue_notification_delivery(
            {**delivery_payload, "id": "delivery-duplicate"}
        )
        self.assertEqual(delivery["id"], delivery_duplicate["id"])
        self.assertEqual(
            len(self.store.list_due_notification_deliveries(channel="qq_group", now=4001.0)),
            1,
        )
        sent = self.store.update_notification_delivery(
            "delivery-1",
            status="sent",
            attempts=1,
            sent_at=4020.0,
        )
        self.assertEqual(sent["status"], "sent")
        reopened = StateStore(self.database_path)
        self.assertEqual(
            reopened.list_notifications(recipient_user_id=user["id"])[0]["readAt"],
            4010.0,
        )
        self.assertEqual(
            reopened.list_due_notification_deliveries(channel="qq_group", now=5000.0),
            [],
        )


if __name__ == "__main__":
    unittest.main()

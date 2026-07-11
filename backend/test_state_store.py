import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
        self.assertEqual(info["user_version"], 3)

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
                "agent_runs",
                "shots",
                "recharge_requests",
                "uploaded_references",
                "schema_metadata",
            }.issubset(tables)
        )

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
        shots = [
            {
                "id": "shot-1",
                "status": "waiting",
                "prompt": "第一个分镜提示词",
                "createdAt": 1002.0,
            },
            {
                "id": "shot-2",
                "status": "waiting",
                "prompt": "第二个分镜提示词",
                "createdAt": 1002.0,
            },
        ]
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
        self.assertEqual(len(self.store.list_shots(run_id=run["id"])), 2)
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

    def test_recovery_query_includes_assembling_and_unsettled_failed_runs(self):
        user = self.add_user()
        runs = [
            {
                "id": "run-assembling",
                "userId": user["id"],
                "status": "assembling",
                "stage": "assembling",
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
                "id": "run-completed",
                "userId": user["id"],
                "status": "completed",
                "stage": "completed",
            },
        ]
        for run in runs:
            self.store.upsert_agent_run(run)

        recovered_ids = {
            run["id"] for run in self.store.list_agent_runs_for_recovery()
        }

        self.assertIn("run-assembling", recovered_ids)
        self.assertIn("run-unsettled-failed", recovered_ids)
        self.assertNotIn("run-settled-failed", recovered_ids)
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

    def test_concurrent_pending_recharge_requests_collapse_to_one(self):
        user = self.add_user()

        def create_request(index):
            return self.store.create_recharge_request(
                {
                    "id": f"recharge-request-{index}",
                    "userId": user["id"],
                    "userEmail": user["email"],
                    "packageId": "starter_100",
                    "packageLabel": "轻量补给",
                    "credits": 100,
                    "priceCny": 6,
                    "status": "pending",
                    "createdAt": 3000.0 + index,
                }
            )

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(create_request, range(12)))

        self.assertEqual(len({item["id"] for item in results}), 1)
        self.assertEqual(
            len(self.store.list_recharge_requests(user_id=user["id"], status="pending")),
            1,
        )


if __name__ == "__main__":
    unittest.main()

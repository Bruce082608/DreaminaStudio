"""Exercise the operator's offline preflight on synthetic SQLite backups only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from backend.state_store import RecordNotFoundError, StateStore


class ReleaseSnapshotTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "backup copy.sqlite3"
        self.avatars = self.root / "avatars"
        self.avatars.mkdir()
        self.store = StateStore(self.db)
        self.store.upsert_user({
            "id": "fixture", "email": "private@example.test", "name": "account",
            "passwordHash": "private-example", "creditBalance": 100, "createdAt": 1000,
        })
        self.run_record = {
            "id": "order", "userId": "fixture", "status": "completed", "creditCost": 10,
            "creditChargedAt": 1001, "idempotencyKey": "private-key",
        }
        self.store.apply_credit_change(
            user_id="fixture", amount=-10, transaction={"id": "payment", "type": "debit"},
            run=self.run_record,
        )

    def check(self, *args, code=0):
        script = Path(__file__).resolve().parents[1] / "scripts" / "verify_release_snapshot.py"
        before = self.db.read_bytes()
        proc = subprocess.run(
            [sys.executable, str(script), "--database", str(self.db),
             "--avatars", str(self.avatars), *map(str, args)],
            cwd=self.root, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertNotIn("private", proc.stdout + proc.stderr)
        self.assertNotIn("fixture", proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_backup_and_verify_under_an_uncommitted_debit_restore_the_last_committed_order(self):
        target = self.root / "offline copies"
        script = Path(__file__).resolve().parents[1] / "scripts" / "backup_database.py"
        env = {**os.environ, "DREAMINA_DATABASE_URL": "sqlite:///" + str(self.db)}
        with self.store.transaction() as writer:
            self.store.apply_credit_change(
                user_id="fixture", amount=-10, transaction={"id": "late-payment", "type": "debit"},
                run={**self.run_record, "id": "late-run", "idempotencyKey": "key-2"}, connection=writer,
            )
            self.assertTrue(Path(str(self.db) + "-wal").is_file())
            process = subprocess.run(
                [sys.executable, str(script), "--target", str(target), "--keep", "1"],
                cwd=self.root, env=env, text=True, capture_output=True, timeout=15,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(self.store.get_user(user_id="fixture")["creditBalance"], 80)
        self.db, = target.glob("*.sqlite3")
        report = self.check("--require-drained")
        self.assertTrue(report["drained"])
        self.assertEqual(report["ledgerMismatches"], 0)
        restored = StateStore(self.db)
        self.assertEqual(restored.get_user(user_id="fixture")["creditBalance"], 90)
        self.assertEqual(restored.get_agent_run("order")["idempotencyKey"], "private-key")
        with self.assertRaises(RecordNotFoundError):
            restored.get_agent_run("late-run")
        self.assertEqual(len(restored.list_credit_transactions(run_id="order")), 1)
        self.assertEqual(restored.list_credit_transactions(run_id="late-run"), [])

    def test_legacy_reader_gets_only_the_committed_avatar_and_no_stale_versions(self):
        version = "a" * 32
        self.store.update_user_metadata("fixture", changes={
            "avatarUrl": f"/api/auth/avatars/fixture?v={version}",
        })
        (self.avatars / "fixture.jpg").write_bytes(b"old")
        current = self.avatars / f"fixture.{version}.png"
        current.write_bytes(b"current")
        (self.avatars / ("fixture." + "b" * 32 + ".jpg")).write_bytes(b"uncommitted")
        export = self.root / "legacy"
        report = self.check("--legacy-avatar-dir", export)
        self.assertEqual(report["versionedAvatars"], 1)
        self.assertEqual([p.name for p in export.iterdir()], ["fixture.png"])
        self.assertEqual((export / "fixture.png").read_bytes(), b"current")
        self.assertEqual(current.read_bytes(), b"current")
        self.check("--legacy-avatar-dir", export, code=2)
        self.check("--legacy-avatar-dir", self.avatars / "child", code=2)
        self.assertFalse((self.avatars / "child").exists())

    def test_missing_avatar_never_silently_falls_back_to_a_retired_one(self):
        self.store.update_user_metadata("fixture", changes={
            "avatarUrl": "/api/auth/avatars/fixture?v=" + "c" * 32,
        })
        (self.avatars / "fixture.jpg").write_bytes(b"old")
        report = self.check("--legacy-avatar-dir", self.root / "legacy", code=2)
        self.assertEqual(report["missingAvatars"], 1)
        self.assertFalse((self.root / "legacy").exists())

    def test_legacy_timestamp_and_deleted_order_ledger_survive_without_false_alarm(self):
        self.store.update_user_metadata("fixture", changes={"avatarUrl": "/api/auth/avatars/fixture?v=1000"})
        (self.avatars / "fixture.webp").write_bytes(b"legacy")
        self.assertTrue(self.store.delete_agent_run("order"))
        report = self.check("--require-drained")
        self.assertEqual(report["retired_run_keys"], 1)
        self.assertEqual(report["legacyAvatars"], 1)
        self.assertEqual(report["ledgerMismatches"], 0)

    def test_distinguishes_unsettled_runs_from_corrupt_ledger(self):
        self.store.upsert_agent_run({**self.run_record, "status": "failed", "stage": "manual_reconciliation"})
        self.assertEqual(self.check()["manualHolds"], 1)
        self.assertEqual(self.check("--require-drained", code=2)["ledgerMismatches"], 0)
        self.store.upsert_agent_run({**self.run_record, "creditRefundedAt": 1002, "creditRefund": 10})
        self.assertEqual(self.check(code=2)["ledgerMismatches"], 1)
        self.store.upsert_agent_run({**self.run_record, "creditCost": 15})
        self.assertEqual(self.check(code=2)["ledgerMismatches"], 1)

    def test_incomplete_snapshot_with_wal_or_journal_is_rejected(self):
        for suffix in ("-wal", "-journal"):
            pending = Path(str(self.db) + suffix)
            pending.write_bytes(b"not a standalone backup")
            self.assertIn("error", self.check(code=2))
            self.assertEqual(pending.read_bytes(), b"not a standalone backup")
            pending.unlink()

    def test_director_can_still_create_work_when_the_generation_queue_is_empty(self):
        self.store.create_studio_action(
            action_id="plan", user_id="fixture", conversation_id="chat", kind="generation_plan",
            status="partial", payload={"autopilot": {"enabled": True}},
        )
        report = self.check("--require-drained", code=2)
        self.assertEqual(report["activeRuns"], 0)
        self.assertEqual(report["activePlans"], 1)

    def test_pending_worker_enabled_retry_or_unresolved_failed_debit_needs_review(self):
        self.store.upsert_agent_run({**self.run_record, "status": "failed", "stage": "failed"})
        self.store.create_worker_job({
            "id": "job", "runId": "order", "sceneId": "clip", "userId": "fixture",
            "provider": "wan", "template": "example",
        })
        with self.store.transaction() as connection:
            self.store.set_agent_run_retry("order", "order", True, 10, connection=connection)
        report = self.check("--require-drained", code=2)
        self.assertEqual(report["failedDebits"], 1)
        self.assertEqual(report["activeWorkers"], 1)
        self.assertEqual(report["enabledRetries"], 1)

    def test_cancelled_debit_is_not_drained_until_its_matching_refund_is_written(self):
        cancelled = {**self.run_record, "status": "cancelled", "stage": "cancelled"}
        self.store.upsert_agent_run(cancelled)
        report = self.check("--require-drained", code=2)
        self.assertEqual((report["failedDebits"], report["cancelledDebits"]), (0, 1))
        self.store.apply_credit_change(
            user_id="fixture", amount=10, transaction={"id": "refund", "type": "refund"},
            run={**cancelled, "creditRefund": 10, "creditRefundedAt": 1002},
        )
        self.assertTrue(self.check("--require-drained")["drained"])

    def test_pending_result_after_refund_remains_visible_until_terminal_receipt(self):
        self.store.apply_credit_change(
            user_id="fixture", amount=10, transaction={"id": "refund", "type": "refund"},
            run={**self.run_record, "status": "failed", "creditRefund": 10, "creditRefundedAt": 1002},
        )
        shot = {"id": "clip", "runId": "order", "status": "failed", "externalTaskId": "private-receipt"}
        self.store.upsert_shot({**shot, "externalReconciliationState": "pending"})
        self.store.upsert_shot({**shot, "id": "legacy", "error": "视频生成超过 30 分钟"})
        report = self.check("--require-drained", code=2)
        self.assertEqual((report["failedDebits"], report["pendingResults"]), (0, 2))
        self.assertFalse(self.check()["drained"])
        for clip, state in (("clip", "completed"), ("legacy", "expired")):
            self.store.upsert_shot({**shot, "id": clip, "error": "视频生成超过 30 分钟",
                                    "externalReconciliationState": state})
        self.assertTrue(self.check("--require-drained")["drained"])

    def test_outstanding_account_lease_is_not_silently_cleared_or_declared_drained(self):
        self.store.create_jimeng_account({
            "id": "slot", "displayName": "offline", "homeDir": str(self.root / "private-home"),
            "tokenPoolFile": str(self.root / "private-test.json"),
        })
        self.store.acquire_jimeng_account_lease(
            lease_id="reservation", account_id="slot", run_id="order", scene_id="clip", max_concurrency=1,
            ttl_seconds=60,
        )
        report = self.check("--require-drained", code=2)
        self.assertEqual((report["activeRuns"], report["accountLeases"]), (0, 1))
        self.assertTrue(self.store.release_jimeng_account_lease("reservation"))
        self.assertTrue(self.check("--require-drained")["drained"])

    def test_matching_refund_needs_no_repair_but_wrong_owner_does(self):
        self.store.apply_credit_change(
            user_id="fixture", amount=10, transaction={"id": "refund", "type": "refund"},
            run={**self.run_record, "creditRefund": 10, "creditRefundedAt": 1002, "status": "failed"},
        )
        self.assertTrue(self.check("--require-drained")["drained"])
        self.store.upsert_user({
            "id": "other", "email": "other@example.test", "name": "owner2", "createdAt": 1000,
            "passwordHash": "example", "creditBalance": 50,
        })
        with self.store.transaction() as connection:
            connection.execute("UPDATE credit_transactions SET user_id='other' WHERE type='refund'")
        self.assertEqual(self.check(code=2)["ledgerMismatches"], 1)

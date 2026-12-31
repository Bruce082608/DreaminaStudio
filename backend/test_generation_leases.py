"""Persistent ownership leases isolate parallel and serial account capacity."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.state_store import StateStore


class GenerationLeaseConcurrencyTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp_dir.name) / "state.sqlite3")
        self.store.create_jimeng_account({
            "id": "account", "displayName": "Test",
            "tokenPoolFile": str(Path(self.temp_dir.name) / "tokens.json"),
            "homeDir": self.temp_dir.name,
        })

    def tearDown(self):
        self.temp_dir.cleanup()

    def acquire(self, name, *, parallel=False, scene=None):
        return self.store.acquire_jimeng_account_lease(
            lease_id=f"lease-{name}", account_id="account",
            run_id=scene or name, scene_id=scene or name,
            max_concurrency=1, ttl_seconds=60, now=1000, bypass_queue=parallel,
        )

    def test_parallel_tasks_and_one_ordinary_task_coexist_in_either_order(self):
        self.assertIsNotNone(self.acquire("vip-first", parallel=True))
        self.assertIsNotNone(self.acquire("normal"))
        self.assertIsNotNone(self.acquire("vip-second", parallel=True))
        self.assertIsNone(self.acquire("normal-blocked"))
        leases = self.store.list_jimeng_account_leases(now=1001)
        self.assertEqual(sum(lease.get("bypassQueue", False) for lease in leases), 2)
        self.store.release_jimeng_account_lease("lease-normal")
        self.assertIsNotNone(self.acquire("normal-blocked"))

    def test_parallel_lease_still_prevents_duplicate_scene_execution(self):
        self.assertIsNotNone(self.acquire("vip-1", parallel=True, scene="same"))
        self.assertIsNone(self.acquire("vip-2", parallel=True, scene="same"))
        self.assertIsNone(self.acquire("normal", scene="same"))

    def test_atomic_claims_admit_all_parallel_tasks_but_only_one_ordinary_task(self):
        inputs = [(f"vip-{i}", True) for i in range(8)] + [(f"normal-{i}", False) for i in range(8)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda item: self.acquire(item[0], parallel=item[1]), inputs))
        self.assertEqual(sum(result is not None for result in results[:8]), 8)
        self.assertEqual(sum(result is not None for result in results[8:]), 1)

    def test_heartbeat_keeps_a_lease_alive_and_an_abandoned_one_expires(self):
        self.assertIsNotNone(self.acquire("vip", parallel=True))  # expires at 1060
        self.assertTrue(self.store.renew_jimeng_account_lease("lease-vip", ttl_seconds=60, now=1050))
        self.assertTrue(self.store.has_jimeng_scene_lease("vip", "vip", now=1100))
        self.assertEqual(self.store.list_jimeng_account_leases(now=1100)[0]["expiresAt"], 1110)

        # The owner stops renewing (its process died): one TTL later the
        # scene can be claimed again and the old lease cannot come back.
        self.assertFalse(self.store.has_jimeng_scene_lease("vip", "vip", now=1111))
        self.assertIsNotNone(self.store.acquire_jimeng_account_lease(
            lease_id="lease-after-restart", account_id="account", run_id="vip", scene_id="vip",
            max_concurrency=1, ttl_seconds=60, now=1111, bypass_queue=True,
        ))
        self.assertFalse(self.store.renew_jimeng_account_lease("lease-vip", ttl_seconds=60, now=1112))

    def test_legacy_lease_without_lane_flag_remains_serial(self):
        self.assertIsNotNone(self.acquire("old"))
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE jimeng_account_leases SET payload = json_remove(payload, '$.bypassQueue')"
            )
        self.assertIsNone(self.acquire("normal"))
        self.assertIsNotNone(self.acquire("vip", parallel=True))


if __name__ == "__main__":
    unittest.main()

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from backend import process_memory, studio_context
from backend.jimeng_account_pool import JimengAccountPoolService


class ProcessMemoryTest(unittest.TestCase):
    def setUp(self):
        registered = patch.dict(process_memory._idle_last_used, clear=True)
        registered.start()
        self.addCleanup(registered.stop)

    def test_idle_cache_is_released_once_and_only_after_the_idle_time(self):
        release = MagicMock()
        touch = process_memory.release_when_idle(release)
        self.assertEqual(process_memory.release_idle_caches(now=1e12), 0)  # never used
        with patch.object(process_memory.time, "monotonic", return_value=100.0):
            touch()
        limit = 100.0 + process_memory.IDLE_RELEASE_SECONDS
        self.assertEqual(process_memory.release_idle_caches(now=limit - 1), 0)
        self.assertEqual(process_memory.release_idle_caches(now=limit), 1)
        self.assertEqual(process_memory.release_idle_caches(now=limit + 9999), 0)
        release.assert_called_once_with()

    def test_token_estimate_is_unchanged_after_the_vocabulary_was_released(self):
        text = "一只白鲸 swims past the lighthouse"
        before = studio_context.estimate_text_tokens(text)
        studio_context._release_encoding()
        self.assertEqual(studio_context._encoding.cache_info().currsize, 0)
        self.assertEqual(studio_context.estimate_text_tokens(text), before)

    def test_allocator_calls_are_safe_without_glibc(self):
        with patch.object(process_memory, "_libc", return_value=None):
            self.assertFalse(process_memory.configure_allocator())
            process_memory.trim()

    def test_worker_survives_a_failing_release_and_can_be_cancelled(self):
        async def scenario():
            with patch.object(process_memory, "MAINTENANCE_INTERVAL_SECONDS", 0), \
                    patch.object(process_memory, "release_idle_caches", side_effect=[RuntimeError("x"), 1, 0, 0]) as step, \
                    patch.object(process_memory, "trim", return_value=0), \
                    self.assertLogs("dreamina_backend", "ERROR"):
                task = asyncio.create_task(process_memory.maintenance_worker())
                while step.call_count < 3:
                    await asyncio.sleep(0.01)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        asyncio.run(scenario())


class StartupAccountCheckTest(unittest.TestCase):
    def test_accounts_are_checked_one_at_a_time_and_a_failure_does_not_stop_the_rest(self):
        running, seen, peak = 0, [], 0

        async def refresh(account_id, **_):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0)
            running -= 1
            seen.append(account_id)
            if account_id == "a":
                raise RuntimeError("offline")

        pool = JimengAccountPoolService.__new__(JimengAccountPoolService)
        pool.configured_accounts = {}
        store = MagicMock()
        store.list_jimeng_accounts.return_value = [
            {"id": key, "backend": "auto", "homeDir": key, "tokenPoolFile": key + ".json"} for key in "abc"
        ]
        with patch.object(JimengAccountPoolService, "store", store), patch.object(pool, "runtime_account"), patch.object(pool, "runtime_accounts", return_value=[]), \
                patch.object(pool, "refresh_account", AsyncMock(side_effect=refresh)), \
                self.assertLogs(level="WARNING"):
            asyncio.run(pool.initialize())
        self.assertEqual((seen, peak), (["a", "b", "c"], 1))


if __name__ == "__main__":
    unittest.main()

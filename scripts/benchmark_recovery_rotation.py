"""Measure poll coverage with a fixed backlog of accepted, perpetually pending jobs.

Run from either checkout. The tested reconciliation code comes from --repo-root.
No credentials, external requests or real queue workers are required.
Use --lookup to include checking the synthetic account in disposable SQLite.
"""
import argparse
import asyncio
from collections import Counter
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
import tracemalloc
from contextlib import nullcontext
from unittest.mock import patch


async def measure(size: int, batch: int, data: Path, *, lookup: bool = False) -> dict:
    from backend import agent_service as service, app_config
    from backend.generation_scheduler import GenerationAccount
    from backend.jimeng_cli import JimengCliTaskPending
    from backend.schemas import AgentRun, AgentRunScene, Shot

    assert app_config.DATA_DIR.resolve() == data
    calls = Counter()
    stored = 0
    account = GenerationAccount(id="fixture")
    if lookup:
        store = app_config.get_state_store()
        assert store.database_path.is_relative_to(data)
        store.create_jimeng_account({
            "id": account.id, "displayName": account.id,
            "tokenPoolFile": str(data / "fixture.json"), "homeDir": str(data / "fixture"),
        })
        store.update_jimeng_account(account.id, {"officialLoginState": "logged_in"})

    async def ready(_shot, _provider):
        return account

    async def pending(*, submit_id, **_):
        calls[submit_id] += 1
        raise JimengCliTaskPending(submit_id)

    async def persist(_):
        nonlocal stored
        stored += 1

    runs, shots = {}, {}
    now = time.time()
    for index in range(size):
        rid, sid = f"r{index}", f"s{index}"
        scene = AgentRunScene(id=sid, number="1", time="00:00", title="test", prompt="test",
                              duration=5, status="reconciling")
        runs[rid] = AgentRun(id=rid, userId="local", userEmail="local@example.test", idea="test",
                             jimengModel="seedance2.0_vip", taskType="text2video", duration=5,
                             style="", ratio="16:9", status="reconciling", stage="late_reconciliation",
                             createdAt=now, updatedAt=now, creditRefundedAt=now, scenes=[scene])
        shots[sid] = Shot(id=sid, prompt="test", status="reconciling", accountId=account.id,
                          externalTaskId=rid, externalReconciliationState="pending", externalStatus="running")
    timings = []
    with (
        patch.object(service, "agent_runs", runs),
        patch.object(service, "shots_db", shots),
        patch.object(app_config, "LATE_RECONCILIATION_BATCH_SIZE", batch),
        patch.object(service, "late_reconciliation_account", lambda _: account),
        nullcontext() if lookup else patch.object(service, "_account_for_recovery", ready, create=True),
        patch.object(service, "resume_dreamina_video", pending),
        patch.object(service, "persist_runtime_state_async", persist),
    ):
        for _ in range(math.ceil(size / batch)):
            start = time.perf_counter()
            await service.reconcile_late_official_results()
            timings.append((time.perf_counter() - start) * 1000)
        totals = (sum(calls.values()), len(calls), max(calls.values(), default=0), stored)
        tracemalloc.start()
        await service.reconcile_late_official_results()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert totals[0] > 0
    return dict(pending=size, batch=batch, lookup=lookup, passes=len(timings), polls=totals[0], distinct=totals[1],
                neverPolled=size - totals[1], maxPollsPerJob=totals[2], persistenceCalls=totals[3],
                medianMs=round(statistics.median(timings), 3), peakExtraKiB=round(peak / 1024, 1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--size", type=int, default=1000)
    parser.add_argument("--batch", type=int, default=20)
    parser.add_argument("--lookup", action="store_true", help="Include the original-account check")
    args = parser.parse_args()
    root = args.repo_root.resolve()
    if not (root / "backend" / "agent_service.py").is_file() or not 1 <= args.batch <= args.size:
        parser.error("choose a repository checkout and 1 <= batch <= size")
    sys.path.insert(0, str(root))
    with tempfile.TemporaryDirectory(prefix="dreamina-poll-benchmark-") as tmp:
        data = Path(tmp).resolve()
        for key in tuple(os.environ):
            if key.startswith(("DREAMINA_", "OPENAI_", "JIMENG_", "DEEPSEEK_", "MINIMAX_", "ARK_", "ZEXI_")):
                del os.environ[key]
        os.environ.update(ENV="development", DREAMINA_DATA_DIR=str(data))
        print(json.dumps(asyncio.run(measure(args.size, args.batch, data, lookup=args.lookup)), indent=2))


if __name__ == "__main__":
    main()

"""Exercise /agent/runs with ASGI, disposable SQLite and a gated fake provider.

Run from the checkout being measured (an older checkout can use the same script
by absolute path). No external client, login, mail or real CLI is involved.
"""
import argparse
import asyncio
from collections import Counter
import json
import logging
import math
import os
from pathlib import Path
import platform
import runpy
import sqlite3
import sys
import tempfile
import time
import tracemalloc


def isolate(folder):
    platform.uname()
    for name in tuple(os.environ):
        if name.upper().startswith(("DREAMINA_", "JIMENG_", "ARK_", "ZEXI_", "MINIMAX_", "OPENAI_", "DEEPSEEK_",
                                    "TENCENTCLOUD_", "COMFY_", "SMTP_")):
            del os.environ[name]
    os.environ.update(HOME=str(folder), USERPROFILE=str(folder), DREAMINA_DATA_DIR=str(folder / "data"),
                      ENV="development", CI="true", TOKEN_POOL_FILE=str(folder / "fake-pool.json"))

    def deny_external(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system", "os.startfile"}:
            raise RuntimeError("ASGI benchmark forbids external I/O")

    sys.addaudithook(deny_external)
    sys.path.insert(0, str(Path.cwd()))


def stats(samples):
    values = sorted(samples)
    return {key: round(1000 * values[math.ceil(frac * len(values)) - 1], 2)
            for key, frac in (("p50Ms", .5), ("p95Ms", .95), ("maxMs", 1))}


async def exercise(folder, args):
    isolate(folder)
    import httpx
    from backend import agent_service as service, app_config, main, performance, runtime_state
    from backend.generation_scheduler import GenerationAccount, GenerationScheduler
    from backend.jimeng_cli import JimengCliResult
    from backend.provider_media import is_mp4

    # Both checkouts get the same local, playable clip. A standard free box
    # distinguishes orders without encoding video inside the timed section.
    fixture = Path(__file__).resolve().parents[1] / "backend/test_video_container.py"
    frames = runpy.run_path(str(fixture))["MP4_BYTES"]

    def clip(prompt):
        marker = prompt.encode()
        return frames + (8 + len(marker)).to_bytes(4, "big") + b"free" + marker

    logging.getLogger().setLevel(logging.WARNING)

    def operations():
        # Read the same counters exported by /metrics, without timing each call twice.
        # Worker durations overlap each other and include nested SQLite timings.
        with performance._lock:
            return {key: (count, seconds) for key, (count, seconds, _) in performance._timings.items()}

    store = app_config.get_state_store()
    assert store.database_path.is_relative_to(folder)
    accounts = [GenerationAccount(id=f"test-{i}", env={"SYNTHETIC_SLOT": str(i)}) for i in range(args.slots)]
    for account in accounts:
        store.create_jimeng_account({
            "id": account.id, "displayName": account.id, "tokenPoolFile": str(folder / (account.id + ".json")),
            "homeDir": str(folder / account.id),
        })
        store.update_jimeng_account(account.id, {"officialLoginState": "logged_in", "healthState": "healthy"})
    users = [main.UserRecord(id=f"user-{i}", name="Synthetic", email=f"user-{i}@example.invalid",
                             passwordHash="unused", creditBalance=1000, createdAt=time.time())
             for i in range(args.users)]
    main.save_users({user.email: user for user in users})
    auth = {user.id: {"Authorization": "Bearer " + main.create_auth_token(user.email)} for user in users}
    gate = asyncio.Event()
    saturated = asyncio.Event()
    invoked = {}
    in_use = set()

    async def generate(**kw):
        slot = kw["env_overrides"]["SYNTHETIC_SLOT"]
        prompt = kw["prompt"]
        assert slot not in in_use and prompt not in invoked
        in_use.add(slot)
        try:
            receipt = f"offline-{len(invoked)}"
            invoked[prompt] = ("test-" + slot, receipt)
            if kw.get("before_submit"):
                await kw["before_submit"]()
            await kw["on_submit"](receipt)
            if len(invoked) == args.slots:
                saturated.set()
            await gate.wait()
            await asyncio.sleep(.01)
            output = kw["output_dir"] / "clip.mp4"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(clip(prompt))
            return JimengCliResult("", [str(output)], submit_id=receipt)
        finally:
            in_use.remove(slot)

    service.generate_media = generate
    service.assert_account_pool_supports_task_type = lambda task_type: None
    scheduler = GenerationScheduler(
        accounts=accounts, executor=service.execute_generation_task, failure_handler=service.handle_generation_failure,
        retry_predicate=service.is_retryable_generation_error, task_slot_holder=service.generation_task_slot_holder,
        task_availability_predicate=service.can_account_run_generation_task,
    )
    service.generation_scheduler = scheduler
    # Use identical keys on distinct accounts, plus concurrent retries within each account.
    orders = [(user.id, n) for n in range(3) for user in users]
    requests = asyncio.Semaphore(args.concurrency)
    samples = []
    lags = []
    sql = Counter()
    if args.trace:
        connect = store._connect

        def traced():
            conn = connect()
            sql["connections"] += 1
            conn.set_trace_callback(lambda query: sql.update([query.lstrip().split(None, 1)[0].upper()]))
            return conn

        store._connect = traced
        tracemalloc.start()

    async def track_loop():
        while True:
            start = time.perf_counter()
            await asyncio.sleep(.01)
            lags.append(max(0, time.perf_counter() - start - .01))

    def cached():
        return {
            "runs": len(runtime_state.agent_runs), "shots": len(runtime_state.shots_db),
            "keys": len(runtime_state.agent_run_idempotency),
        }

    async def submit(order):
        uid, n = order
        async with requests:
            start = time.perf_counter()
            response = await client.post(
                "/agent/runs", headers={**auth[uid], "Idempotency-Key": f"same-key-{n}"},
                json={"taskType": "text2video", "idea": f"片段 {uid}-{n}", "duration": 5,
                      "ratio": "16:9", "jimengModel": "seedance2.0fast", "resolution": "720p"},
            )
            samples.append(time.perf_counter() - start)
            assert response.status_code == 200, (response.status_code, response.text[:300])
            return response.json()["id"]

    monitor = asyncio.create_task(track_loop())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as client:
            start = time.perf_counter()
            burst = [order for order in orders for _ in range(args.replays + 1)]
            ids = await asyncio.gather(*(submit(order) for order in burst))
            accepted = dict(zip(burst, ids))
            assert len(set(ids)) == len(orders) and all(accepted[k] == v for k, v in zip(burst, ids))
            await asyncio.wait_for(saturated.wait(), timeout=15)
            admitted = time.perf_counter()
            before = scheduler.snapshot()
            assert before["active"] == args.slots and before["pending"] == len(orders)
            queued = [(order, rid) for order, rid in accepted.items() if rid not in scheduler.active_run_ids()]
            cancellations = {rid: order[0] for order, rid in queued[::4]}
            responses = await asyncio.gather(*(client.post(f"/agent/runs/{rid}/cancel", headers=auth[uid])
                                               for rid, uid in cancellations.items()))
            assert all(r.status_code == 200 and r.json()["status"] == "cancelled" for r in responses)
            drain_start = operations() if args.operations else {}
            released = time.perf_counter()
            gate.set()
            await scheduler.wait_idle(timeout=120)
            done = time.perf_counter()
            drain_end = operations() if args.operations else {}
            assert scheduler.snapshot()["pending"] == 0
            assert len(invoked) == len(orders) - len(cancellations)
            # Reload all runtime records and retry every POST after a lost response.
            service.restore_persistent_state()
            before_replay = cached()
            recovered = await asyncio.gather(*(submit(order) for order in orders))
            assert list(accepted.values()) == recovered and scheduler.snapshot()["pending"] == 0
            replayed = time.perf_counter()
    finally:
        gate.set()
        monitor.cancel()
        await asyncio.gather(monitor, return_exceptions=True)
        await scheduler.stop()
    result = {
        "args": vars(args), "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
        "posts": len(samples), "orders": len(orders), "backlog": before["queued"], "active": before["active"],
        "cancelled": len(cancellations), "providerCalls": len(invoked), "post": stats(samples[:len(burst)]),
        "postAfterReload": stats(samples[len(burst):]), "eventLoopDelay": stats(lags),
        "terminalCacheLimit": runtime_state.MAX_CACHED_TERMINAL_RUNS,
        "cacheAtReload": before_replay, "cacheAfterReplay": cached(),
        "admitMs": round(1000 * (admitted - start), 1), "cancelMs": round(1000 * (released - admitted), 1),
        "drainMs": round(1000 * (done - released), 1), "reloadAndReplayMs": round(1000 * (replayed - done), 1),
    }
    if args.operations:
        result["drainOperations"] = {
            name: {"count": count - drain_start.get(name, (0, 0))[0],
                   "sumMs": round(1000 * (seconds - drain_start.get(name, (0, 0))[1]), 2)}
            for name, (count, seconds) in sorted(drain_end.items())
            if count > drain_start.get(name, (0, 0))[0]
        }
    if args.trace:
        result.update(sql=dict(sql), peakPythonKiB=round(tracemalloc.get_traced_memory()[1] / 1024, 1))
        tracemalloc.stop()
        store._connect = connect

    assert not store.list_jimeng_account_leases()
    assert len(store.list_agent_runs()) == len(orders)
    charges = Counter()
    for (uid, n), rid in accepted.items():
        record = store.get_agent_run(rid)
        assert record["userId"] == uid and record["idea"] == f"片段 {uid}-{n}"
        transactions = store.list_credit_transactions(run_id=rid)
        cost = record["creditCost"]
        assert cost > 0
        ledger = [(tx["type"], tx["amount"], tx["userId"]) for tx in transactions]
        if rid in cancellations:
            assert record["status"] == "cancelled" and record["idea"] not in invoked
            assert sorted(ledger) == [("debit", -cost, uid), ("refund", cost, uid)]
        else:
            assert ledger == [("debit", -cost, uid)]
            charges[uid] += cost
            assert record["status"] == "completed"
            shot = store.get_shot(record["scenes"][0]["id"])
            assert (shot["accountId"], shot["externalTaskId"]) == invoked[record["idea"]]
            media = service.output_url_to_local_path(record["finalVideoUrl"])
            assert is_mp4(media) and media.read_bytes() == clip(record["idea"])
    balances = [store.get_user(user_id=u.id)["creditBalance"] for u in users]
    assert balances == [1000 - charges[u.id] for u in users]
    with store.connection() as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    result.update(netCost=sum(charges.values()), totalBalance=sum(balances), integrity="ok")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=int, default=12)
    parser.add_argument("--slots", type=int, default=3)
    parser.add_argument("--replays", type=int, default=3)
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--trace", action="store_true", help="Count SQL and trace Python allocations, affects latency")
    parser.add_argument("--operations", action="store_true", help="Show overlapping operation totals during drain")
    options = parser.parse_args()
    if not (1 < options.users <= 100 and 0 < options.slots < 3 * options.users
            and 0 <= options.replays <= 10 and 0 < options.concurrency <= 100):
        parser.error("need 2-100 users, fewer slots than orders, 0-10 replays and concurrency 1-100")
    if not Path("backend/state_store.py").is_file() or not __debug__:
        parser.error("run from a checkout root without -O")
    with tempfile.TemporaryDirectory(prefix="creation-api-") as directory:
        print(json.dumps(asyncio.run(exercise(Path(directory).resolve(), options)), ensure_ascii=False, indent=2))

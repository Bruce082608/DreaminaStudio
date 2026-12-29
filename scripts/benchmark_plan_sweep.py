"""Time the periodic dispatcher on synthetic paused plans from the current checkout.

No requests or paid generation. The 5 ms heartbeat measures gaps between
coroutine resumptions, including scheduler jitter and the requested delay.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
from unittest.mock import patch


async def measure(count, rounds, root, probe=False, stop=False):
    from fastapi import HTTPException
    from backend import app_config, studio_actions, video_service
    from backend.schemas import UserRecord

    store = app_config.get_state_store()
    if not store.database_path.is_relative_to(root):
        raise RuntimeError("isolated database was not initialized")
    owner = UserRecord(id="owner", email="qa@example.invalid", name="QA", passwordHash="unused", createdAt=1,
                       creditBalance=500)
    store.upsert_user(owner.model_dump())
    shot = studio_actions.PlanShotInput(title="清晨", task_type="text2video", prompt="空旷的海岸，太阳从海平面升起",
                                        model="seedance2.0fast", duration=5, ratio="16:9")
    action = studio_actions.propose_plan(owner, "fixture", "海边", "第一场", [shot], autopilot=False)
    payload = store.get_studio_action(action["actionId"])["payload"]
    payload.update(pauseReason="余额不足")
    payload["shots"][0].update(status="waiting")
    encoded = json.dumps(payload, ensure_ascii=False)
    with store.transaction() as connection:
        connection.executemany(
            """INSERT INTO studio_agent_actions(id,user_id,conversation_id,kind,status,payload,created_at,updated_at)
               VALUES (?, 'owner', ?, 'generation_plan', 'partial', ?, ?, ?)""",
            ((f"plan-{index}", "stopped" if stop else f"conversation-{index}", encoded, index, index)
             for index in range(count)),
        )
    if probe:
        # Simulate a just-approved plan that still needs its first queue slot.
        # Its creation time is later than all the historical partial rows.
        with patch.object(studio_actions, "dispatch_plan"):
            await studio_actions.approve(action["actionId"], owner, expected_credits=action["totalCredits"])
        assert store.get_studio_action(action["actionId"])["status"] == "running"
    started = time.perf_counter()
    probe_times = []

    async def backpressure(*args, **kwargs):
        assert probe and action["actionId"] in kwargs["idempotency_key"]
        probe_times.append(1000 * (time.perf_counter() - started))
        raise HTTPException(503, "模拟队列已满")

    original = store._connect
    stats = {"connections": 0, "queries": 0, "writes": 0}

    def trace(sql):
        command = sql.lstrip().split(None, 1)[0].upper()
        if command in {"WITH", "SELECT"}:
            stats["queries"] += 1
        elif command in {"DELETE", "INSERT", "UPDATE"}:
            stats["writes"] += 1

    def observed():
        stats["connections"] += 1
        connection = original()
        connection.set_trace_callback(trace)
        return connection

    async def run():
        if stop:
            assert await studio_actions.stop_conversation_retries("stopped", owner) == 0
        else:
            await studio_actions.dispatch_running_plans()

    times, gaps, resolutions = [], [], []
    with patch.object(video_service, "create_run", side_effect=backpressure) as submit:
        await run()
        for _ in range(rounds):
            started = time.perf_counter()
            clock, running = [started], True

            async def heartbeat():
                while running:
                    await asyncio.sleep(0.005)
                    now = time.perf_counter()
                    # Windows asyncio timers can fire early on a 15.625 ms
                    # monotonic clock. Count actual elapsed 5 ms intervals.
                    if now - clock[-1] >= 0.005:
                        clock.append(now)

            task = asyncio.create_task(heartbeat())
            await asyncio.sleep(0)
            await run()
            elapsed = time.perf_counter() - started
            running = False
            await task
            times.append(elapsed * 1000)
            gaps.append(max((b - a for a, b in zip(clock, clock[1:])), default=elapsed) * 1000)
            resolutions.append(len(clock) - 1)
        with patch.object(store, "_connect", observed):
            await run()
        if probe:
            assert submit.await_count == len(probe_times) == rounds + 2
        else:
            submit.assert_not_called()
    assert stop or stats["writes"] == 0
    with store.connection() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM studio_agent_actions WHERE status='partial'"
        ).fetchone()[0] == count
        invalidated = connection.execute(
            "SELECT COUNT(*) FROM studio_agent_actions WHERE status='partial' AND updated_at>created_at"
        ).fetchone()[0]
    return dict(plans=count, rounds=rounds, ms=round(statistics.median(times), 2),
                invalidated=invalidated,
                approvedToQueueMs=round(statistics.median(probe_times[1:-1]), 2) if probe else None,
                maxHeartbeatGapMs=round(statistics.median(gaps), 2),
                heartbeats=statistics.median(resolutions), **stats)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plans", type=int, default=250)
    parser.add_argument("--rounds", type=int, default=3)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--probe", action="store_true", help="time a newer approved plan reaching a fake full queue")
    modes.add_argument("--stop", action="store_true", help="time stopping an already disabled conversation")
    args = parser.parse_args()
    if min(args.plans, args.rounds) < 1 or not Path("backend/studio_actions.py").is_file():
        parser.error("run from a checkout with positive counts")
    sys.path.insert(0, str(Path.cwd()))
    with tempfile.TemporaryDirectory(prefix="studio-sweep-") as folder:
        root = Path(folder).resolve()
        for key in tuple(os.environ):
            if key.startswith(("DREAMINA_", "OPENAI_", "JIMENG_", "DEEPSEEK_", "MINIMAX_", "ARK_", "ZEXI_")):
                del os.environ[key]
        os.environ.update(ENV="development", DREAMINA_DATA_DIR=str(root))
        print(json.dumps(asyncio.run(measure(args.plans, args.rounds, root, args.probe, args.stop))))


if __name__ == "__main__":
    main()

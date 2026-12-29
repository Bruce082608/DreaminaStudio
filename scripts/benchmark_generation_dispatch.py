"""Measure dispatch without CLI calls, network, SQLite or an account login.

Run from the repository root:
    python scripts/benchmark_generation_dispatch.py
To time an older checkout with the same script, change to its root and run
the command with an absolute path to this script.
"""

import argparse
import asyncio
import json
from pathlib import Path
import statistics
import sys
import time


async def measure_untraced(size, samples):
    from backend.generation_scheduler import GenerationAccount, GenerationScheduler, GenerationTask
    from benchmark_local_reliability import timings

    gate = asyncio.Event()
    full = asyncio.Event()
    started = set()

    async def execute(task, account):
        assert task.run_id not in started
        started.add(task.run_id)
        if len(started) == 4:
            full.set()
        await gate.wait()

    scheduler = GenerationScheduler(
        accounts=[GenerationAccount(id=f"test-{i}") for i in range(4)],
        executor=execute, max_pending=size,
    )
    tasks = [GenerationTask(f"r{i}", f"s{i}", f"owner{i % 100}") for i in range(size)]
    try:
        start = time.perf_counter()
        await scheduler.submit_many(tasks)
        admitted = time.perf_counter()
        await asyncio.wait_for(full.wait(), timeout=10)
        running = time.perf_counter()
        target = tasks[-1].run_id
        assert scheduler.queue_details(target)["position"] == size - 4
        position = timings(lambda: scheduler.queue_details(target), samples)
        released = time.perf_counter()
        gate.set()
        await scheduler.wait_idle(timeout=60)
        drained = time.perf_counter()
        state = scheduler.snapshot()
        assert (len(started), state["completed"], state["pending"], state["failed"]) == (size, size, 0, 0)
        return {
            "admissionMs": (admitted - start) * 1000,
            "firstFourStartedMs": (running - admitted) * 1000,
            "lastPositionReadMs": position["medianMs"],
            "drainMs": (drained - released) * 1000,
        }
    finally:
        await scheduler.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[500, 1000, 3000])
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--samples", type=int, default=9)
    parser.add_argument("--skip-traced", action="store_true")
    args = parser.parse_args()
    if min(args.sizes) < 5 or min(args.rounds, args.samples) < 1:
        parser.error("need at least 5 tasks, one round and one position sample")
    if not Path("backend/generation_scheduler.py").is_file():
        parser.error("run from the target repository root")
    sys.path.insert(0, str(Path.cwd()))
    # The scheduler comes from the target checkout. Always use this script's
    # measurement helper, even if the target predates both benchmark scripts.
    sys.path.insert(1, str(Path(__file__).resolve().parent))
    from benchmark_local_reliability import measure_queue

    result = {"python": sys.version.split()[0], "workload": vars(args), "sizes": {}}
    for size in args.sizes:
        runs = [asyncio.run(measure_untraced(size, args.samples)) for _ in range(args.rounds)]
        row = {"median": {k: round(statistics.median(run[k] for run in runs), 3) for k in runs[0]}}
        if not args.skip_traced:
            # Keep allocation tracing out of the primary timings.
            row["traced"] = asyncio.run(measure_queue(size, args.samples))
        result["sizes"][size] = row
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

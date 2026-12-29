"""Offline workload for comparing two checkouts. Run from the target repository root.

Only synthetic users and files in a new temporary directory are used. The
generation executor waits on an in-process event and never starts a CLI.
"""
import argparse
import asyncio
import gc
import json
import os
from pathlib import Path
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc
from unittest.mock import patch


def timings(operation, samples):
    operation()
    elapsed = []
    for _ in range(samples):
        start = time.perf_counter()
        operation()
        elapsed.append((time.perf_counter() - start) * 1000)
    return {"medianMs": round(statistics.median(elapsed), 3), "maxMs": round(max(elapsed), 3)}


def trace_counts(store, operation):
    original = store._connect
    counts = {"connections": 0, "selects": 0, "writes": 0}

    def observe(sql):
        verb = sql.lstrip().split(None, 1)[0].upper()
        if verb in {"WITH", "SELECT"}:
            counts["selects"] += 1
        elif verb in {"DELETE", "UPDATE", "INSERT"}:
            counts["writes"] += 1

    def connect():
        connection = original()
        counts["connections"] += 1
        connection.set_trace_callback(observe)
        return connection

    with patch.object(store, "_connect", connect):
        value = operation()
    return value, counts


async def measure_queue(size, samples):
    from backend.generation_scheduler import GenerationAccount, GenerationScheduler, GenerationTask, QueueCapacityError

    gate = asyncio.Event()
    parked = asyncio.Event()
    accepted = set()

    async def execute(task, account):
        assert task.run_id not in accepted
        accepted.add(task.run_id)
        if len(accepted) == 4:
            parked.set()
        await gate.wait()

    scheduler = GenerationScheduler(
        accounts=[GenerationAccount(id=f"test-{idx}") for idx in range(4)], executor=execute, max_pending=size,
    )
    tracemalloc.start()
    try:
        await scheduler.submit_many(GenerationTask(f"r{i}", f"s{i}", f"owner{i % 100}") for i in range(size))
        await asyncio.wait_for(parked.wait(), 10)
        state = scheduler.snapshot()
        assert (state["queued"], state["active"]) == (size - 4, 4)
        try:
            await scheduler.submit_many([GenerationTask("overflow", "overflow")])
        except QueueCapacityError:
            pass
        else:
            raise AssertionError("queue admitted excess work")
        target = f"r{size - 1}"
        assert scheduler.queue_details(target)["position"] == size - 4
        stats = {"backlog": state["queued"], "active": 4,
                 "backlogPythonKiB": round(tracemalloc.get_traced_memory()[0] / 1024, 1),
                 "lastPositionRead": timings(lambda: scheduler.queue_details(target), samples)}
        start = time.perf_counter()
        gate.set()
        await scheduler.wait_idle(timeout=60)
        stats["drainMs"] = round((time.perf_counter() - start) * 1000, 3)
        final = scheduler.snapshot()
        assert (len(accepted), final["completed"], final["pending"], final["failed"]) == (size, size, 0, 0)
        stats.update(completed=final["completed"], pending=final["pending"],
                     peakPythonKiB=round(tracemalloc.get_traced_memory()[1] / 1024, 1))
        return stats
    finally:
        tracemalloc.stop()
        await scheduler.stop()


def measure_store(args, root):
    from backend import agent_service, app_config, history_service
    from backend.schemas import UserRecord

    store = app_config.get_state_store()
    assert store.database_path.is_relative_to(root)
    owner = UserRecord(id="owner", email="qa@example.invalid", name="QA", passwordHash="unused", createdAt=1)
    store.upsert_user(owner.model_dump())
    store.upsert_user(owner.model_copy(update={"id": "other", "email": "other@example.invalid"}).model_dump())
    folder_count = min(100, args.rows // 4)
    with store.transaction() as connection:
        for i in range(args.rows):
            store.upsert_agent_run({
                "id": f"r{i}", "userId": owner.id, "userEmail": owner.email,
                "creationMode": "single", "status": "completed", "stage": "completed",
                "taskType": "text2video", "idea": f"studio scene {i}", "duration": 5, "ratio": "16:9",
                "style": "cinematic", "folderKey": f"folder:f{i % folder_count}",
                "createdAt": i + 1, "updatedAt": i + 1,
                "imageIds": ["keep"], "scenes": [], "finalVideoUrl": f"/api/outputs/r{i}/output.mp4",
            }, connection=connection)
        for owner_id, count in [(owner.id, args.files), ("other", 1)]:
            directory = app_config.UPLOADS_DIR / owner_id
            directory.mkdir(parents=True)
            for i in range(count + 1):
                ref = "keep" if i == count and owner_id == owner.id else f"ref-{owner_id}-{i}"
                file = directory / f"{ref}.png"
                file.write_bytes(b"x" * 4096)
                store.upsert_uploaded_reference({
                    "id": ref, "userId": owner_id, "name": file.name, "path": str(file),
                    "mediaType": "image", "createdAt": 1, "sizeBytes": 4096,
                }, connection=connection)
    result = {}
    for query, label in [("", "history"), ("STUDIO", "search")]:
        def page():
            return history_service.list_history(owner, limit=12, query=query)

        sample, counts = trace_counts(store, page)
        assert sample["total"] == folder_count and len(sample["items"]) == 12
        assert all(len(item["covers"]) == 4 for item in sample["items"])
        result[label] = {**timings(page, args.samples), **counts}

    start = time.perf_counter()
    removed, counts = trace_counts(store, lambda: agent_service.cleanup_orphaned_references(
        user_id=owner.id, grace_seconds=0,
    ))
    result["cleanup"] = {"elapsedMs": round((time.perf_counter() - start) * 1000, 3),
                         "removed": removed, "bytes": removed * 4096, **counts}
    assert removed == args.files and (app_config.UPLOADS_DIR / owner.id / "keep.png").is_file()
    assert len(list(app_config.UPLOADS_DIR.rglob("*.png"))) == len(store.list_uploaded_references()) == 3
    with store.connection() as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    return result


async def measure_locks(count):
    """Exercise real per-key synchronization without doing any encoding or generation."""
    from backend import media_thumbs, studio_actions

    gc.collect()
    tracemalloc.start()
    try:
        start = time.perf_counter()
        for index in range(count):
            async with studio_actions.plan_lock(f"plan-{index:032x}"):
                pass
            with media_thumbs._target_lock(f"output-{index:032x}/scene/clip.mp4"):
                pass
        elapsed = time.perf_counter() - start
        gc.collect()
        retained, peak = tracemalloc.get_traced_memory()
        return {
            "keysPerTable": count,
            "plansRetained": len(studio_actions._plan_locks),
            "thumbnailsRetained": len(media_thumbs._target_locks),
            "retainedKiB": round(retained / 1024, 2),
            "peakKiB": round(peak / 1024, 2),
            "elapsedMs": round(elapsed * 1000, 1),
        }
    finally:
        tracemalloc.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=3000)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--tasks", type=int, default=500)
    parser.add_argument("--files", type=int, default=120)
    parser.add_argument("--locks", type=int, default=0, help="distinct plan and cover keys to acquire and release")
    args = parser.parse_args()
    if args.rows < 48 or args.tasks < 5 or min(args.samples, args.files) < 1:
        parser.error("need at least 48 rows, 5 tasks, one sample and one file")
    if not Path("backend/state_store.py").is_file():
        parser.error("run from the repository root")
    sys.path.insert(0, str(Path.cwd()))
    with tempfile.TemporaryDirectory(prefix="dreamina-benchmark-") as temp:
        root = Path(temp).resolve()
        for key in tuple(os.environ):
            if key.startswith(("DREAMINA_", "OPENAI_", "DEEPSEEK_", "JIMENG_")):
                del os.environ[key]
        os.environ.update(ENV="development", DREAMINA_DATA_DIR=str(root))
        result = {"sqlite": sqlite3.sqlite_version, "python": sys.version.split()[0], "workload": vars(args)}
        result.update(measure_store(args, root))
        result["queue"] = asyncio.run(measure_queue(args.tasks, args.samples))
        if args.locks > 0:
            result["idleLocks"] = asyncio.run(measure_locks(args.locks))
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

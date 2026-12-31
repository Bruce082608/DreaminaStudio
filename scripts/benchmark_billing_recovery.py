"""Measure StateStore recovery against a disposable, synthetic SQLite history.

From the repository root, run
    python scripts/benchmark_billing_recovery.py --rows 5000 --pending-every 1000 --rounds 9

One traced warm-up counts SELECT statements. Separate untraced passes measure
latency and one extra pass measures peak Python heap allocation (not SQLite
native buffers, disk cache or RSS). To compare checkouts, use the same script
and change --repo-root to the checkout containing backend/state_store.py.
Only the StateStore class is imported, without loading app settings, serving
HTTP or locating any existing database. No credentials or network are needed.
"""
import argparse
import json
import sqlite3
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from statistics import median
from unittest.mock import patch


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rows", type=positive_int, default=5000, help="Failed and refunded orders to seed")
    parser.add_argument("--pending-every", type=positive_int, default=1000, help="One pending receipt every N rows")
    parser.add_argument("--rounds", type=positive_int, default=9, help="Untraced timing samples")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    if not (args.repo_root / "backend" / "state_store.py").is_file():
        parser.error("repository root must contain backend/state_store.py")
    sys.path.insert(0, str(args.repo_root.resolve()))
    from backend.state_store import StateStore

    with tempfile.TemporaryDirectory(prefix="dreamina-recovery-benchmark-") as root:
        store = StateStore(Path(root) / "history.sqlite3")
        store.upsert_user({
            "id": "test", "email": "test@example.invalid", "name": "local", "passwordHash": "x",
            "creditBalance": 0, "role": "user", "status": "active", "createdAt": 1000.0,
        })
        with store.transaction() as connection:
            for index in range(args.rows):
                run_id = f"test-{index}"
                store.upsert_agent_run({
                    "id": run_id, "userId": "test", "status": "failed", "stage": "failed",
                    "creditChargedAt": 1001, "creditRefundedAt": 1002, "creditCost": 70,
                    "updatedAt": index, "idea": "一只白猫坐在窗台上。" * 20,
                }, connection=connection)
                store.upsert_shot({
                    "id": f"{run_id}-scene-1", "runId": run_id, "status": "failed",
                    "externalTaskId": str(index + 1),
                    "externalReconciliationState": "pending" if index % args.pending_every == 0 else "expired",
                }, connection=connection)

        expected = [f"test-{i}" for i in range(0, args.rows, args.pending_every)]
        select_count = 0
        connect = store._connect

        def trace(statement):
            nonlocal select_count
            if statement.lstrip().upper().startswith("SELECT"):
                select_count += 1

        def traced_connection():
            connection = connect()
            connection.set_trace_callback(trace)
            return connection

        def recover():
            if [row["id"] for row in store.list_agent_runs_for_recovery()] != expected:
                raise RuntimeError("Recovery returned incorrect or out-of-order receipts")

        with patch.object(store, "_connect", traced_connection):
            recover()
        times = []
        for _ in range(args.rounds):
            start = time.perf_counter()
            recover()
            times.append(round(1000 * (time.perf_counter() - start), 2))
        tracemalloc.start()
        try:
            recover()
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        print(json.dumps({
            "sqlite": sqlite3.sqlite_version, "rows": args.rows, "pendingEvery": args.pending_every,
            "recoverable": len(expected), "selects": select_count, "medianMs": median(times),
            "peakPythonKiB": round(peak / 1024, 1), "samplesMs": times,
        }))


if __name__ == "__main__":
    main()

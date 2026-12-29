"""Race deleted orders against duplicate generation debits using disposable SQLite.

Run from the repository root:
    python scripts/check_billing_delete_races.py --orders 100 --replays 4

To compare another checkout, pass --repo-root /path/to/checkout. Each original
order costs 70 synthetic credits. The balance starts at 200 per original so
a second charge cannot hide behind insufficient funds. A nonzero exit means
the ledger, remaining orders, balance or database integrity was unexpected.
"""
import argparse
import json
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--orders", type=int, default=100)
    parser.add_argument("--replays", type=int, default=4, help="Concurrent duplicates per deletion")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    if args.orders < 1 or not 1 <= args.replays <= 32:
        parser.error("orders must be positive and replays must be between 1 and 32")
    if not (args.repo_root / "backend" / "state_store.py").is_file():
        parser.error("repository root must contain backend/state_store.py")
    sys.path.insert(0, str(args.repo_root.resolve()))
    from backend.state_store import IdempotencyConflictError, StateStore

    with tempfile.TemporaryDirectory(prefix="dreamina-billing-race-") as root:
        store = StateStore(Path(root) / "orders.sqlite3")
        initial = 200 * args.orders
        store.upsert_user({
            "id": "demo", "name": "test", "email": "test@example.invalid", "creditBalance": initial,
            "passwordHash": "not-used", "createdAt": 1.0, "role": "user", "status": "active",
        })

        def charge(order_id, key):
            store.apply_credit_change(
                user_id="demo", amount=-70, transaction={"id": f"charge-{order_id}", "type": "debit"},
                run={"id": order_id, "userId": "demo", "idempotencyKey": key, "status": "completed"},
            )

        def replay(order_id, key, start):
            start.wait(timeout=10)
            try:
                charge(order_id, key)
            except IdempotencyConflictError:
                return 0
            return 1

        def remove(order_id, start):
            start.wait(timeout=10)
            if not store.delete_agent_run(order_id):
                raise RuntimeError("Failed to remove the original order")

        duplicates = 0
        with ThreadPoolExecutor(max_workers=args.replays + 1) as pool:
            for index in range(args.orders):
                original = str(index)
                key = f"same-source:{index}"
                charge(original, key)
                start = threading.Barrier(args.replays + 1)
                attempts = [
                    pool.submit(replay, f"late-{index}-{n}", key, start) for n in range(args.replays)
                ]
                deletion = pool.submit(remove, original, start)
                duplicates += sum(future.result(timeout=20) for future in attempts)
                deletion.result(timeout=20)

        balance = store.get_user(user_id="demo")["creditBalance"]
        with store.connection() as connection:
            remaining = connection.execute("SELECT count(*) FROM agent_runs").fetchone()[0]
            ledger = connection.execute("SELECT count(*) FROM credit_transactions").fetchone()[0]
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        print(json.dumps({
            "orders": args.orders, "replays": args.orders * args.replays, "duplicateDebits": duplicates,
            "balance": balance, "transactions": ledger, "remainingOrders": remaining, "integrity": integrity,
        }))
        if duplicates or remaining or balance != initial - args.orders * 70 or ledger != args.orders or integrity != "ok":
            raise SystemExit(1)


if __name__ == "__main__":
    main()

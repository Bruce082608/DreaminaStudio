"""Read-only checks for an offline, standalone Dreamina SQLite backup and avatar copy.

Never use immutable mode on an active database. Use SQLite's backup API first,
then verify that backup and the corresponding offline files. This script does
not read server configuration, start a scheduler, migrate data or repair money.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys


# These tables are additive. A pre-upgrade v15 backup need not contain them.
RECEIPTS = ("retired_run_keys", "retired_studio_conversations", "retired_finalizations", "studio_director_receipts")
UNSETTLED = (
    "activeRuns", "activePlans", "manualHolds", "failedDebits", "cancelledDebits",
    "activeWorkers", "enabledRetries", "pendingResults", "accountLeases",
)


def count_state(connection):
    def scalar(statement):
        return connection.execute(statement).fetchone()[0]

    stats = {
        "userVersion": scalar("PRAGMA user_version"),
        "integrityOK": scalar("PRAGMA integrity_check") == "ok",
        "foreignKeyErrors": sum(1 for _ in connection.execute("PRAGMA foreign_key_check")),
        "activeRuns": scalar("SELECT COUNT(*) FROM agent_runs WHERE status IN ('queued','generating','reconciling')"),
        "activePlans": scalar("""
            SELECT COUNT(*) FROM studio_agent_actions WHERE kind = 'generation_plan'
            AND (status = 'running' OR (status IN ('pending', 'partial') AND
                   (json_extract(payload, '$.autopilot.enabled') OR json_extract(payload, '$.autopilot.deliveryOnly'))))
        """),
        "manualHolds": scalar("SELECT COUNT(*) FROM agent_runs WHERE stage = 'manual_reconciliation'"),
        "activeWorkers": scalar("SELECT COUNT(*) FROM worker_jobs WHERE status IN ('pending','claimed','running')"),
        "enabledRetries": scalar("SELECT COUNT(*) FROM agent_run_auto_retries WHERE enabled = 1"),
        # A snapshot is offline. Do not interpret leases against the verifier's
        # clock or assume that a refund means that no remote result can arrive.
        "accountLeases": scalar("SELECT COUNT(*) FROM jimeng_account_leases"),
        "pendingResults": scalar("""
            SELECT COUNT(*) FROM shots s JOIN agent_runs r ON r.id = s.run_id
            WHERE r.status = 'failed' AND s.status <> 'completed'
              AND COALESCE(json_extract(s.payload, '$.externalTaskId'), '') <> ''
              AND CASE LOWER(TRIM(COALESCE(json_extract(s.payload, '$.externalReconciliationState'), '')))
                    WHEN 'pending' THEN 1
                    WHEN '' THEN (COALESCE(json_extract(r.payload, '$.error'), '') || ' ' ||
                                  COALESCE(json_extract(s.payload, '$.error'), '')) LIKE '%生成超过%分钟%'
                    ELSE 0
                  END
        """),
    }
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for name in RECEIPTS:
        stats[name] = scalar(f"SELECT COUNT(*) FROM {name}") if name in tables else 0

    # Deleting a finished creation intentionally keeps its accounting history.
    # Compare only surviving orders with their own debit and refund entries.
    stats["ledgerMismatches"], stats["failedDebits"], stats["cancelledDebits"] = connection.execute("""
        WITH orders AS (
            SELECT id, user_id, status, stage,
                   COALESCE(json_extract(payload, '$.creditCost'), 0) AS cost,
                   COALESCE(json_extract(payload, '$.creditChargedAt'), 0) AS charged,
                   COALESCE(json_extract(payload, '$.creditRefundedAt'), 0) AS refunded,
                   COALESCE(json_extract(payload, '$.creditRefund'), 0) AS refund
            FROM agent_runs
        )
        SELECT COUNT(*) FILTER (WHERE
                 (charged AND cost > 0 AND d.id IS NULL)
              OR (d.id IS NOT NULL AND (d.user_id != a.user_id OR d.amount != -cost OR (cost AND NOT charged)))
              OR ((refunded OR refund) AND cost > 0 AND f.id IS NULL)
              OR (f.id IS NOT NULL AND (f.user_id != a.user_id OR d.id IS NULL OR NOT refunded
                                        OR f.amount != cost OR refund != cost))),
               COUNT(*) FILTER (WHERE a.status = 'failed' AND a.stage != 'manual_reconciliation'
                                AND d.amount < 0 AND f.id IS NULL),
               COUNT(*) FILTER (WHERE a.status = 'cancelled'
                                AND d.amount < 0 AND f.id IS NULL)
        FROM orders a
        LEFT JOIN credit_transactions d ON d.run_id = a.id AND d.type = 'debit'
        LEFT JOIN credit_transactions f ON f.run_id = a.id AND f.type = 'refund'
    """).fetchone()
    return stats


def collect_avatars(connection, directory, stats):
    stats.update(legacyAvatars=0, versionedAvatars=0, missingAvatars=0)
    selected = []
    for owner, url in connection.execute("SELECT id, json_extract(payload, '$.avatarUrl') FROM users"):
        if not url:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", owner) or not isinstance(url, str):
            stats["missingAvatars"] += 1
            continue
        # Match the committed metadata, not the newest file on disk.
        version = re.search(r"[?&]v=([0-9a-f]{32})(?:&|$)", url)
        stem = f"{owner}.{version[1]}" if version else owner
        for suffix in (".jpg", ".png", ".webp"):
            path = directory / (stem + suffix)
            if path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 5 * 1024 * 1024:
                selected.append((path, owner + suffix))
                stats["versionedAvatars" if version else "legacyAvatars"] += 1
                break
        else:
            stats["missingAvatars"] += 1
    return selected


def verify(args):
    db = args.database.resolve(strict=True)
    if not db.is_file() or any(Path(str(db) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("A standalone SQLite backup is required")
    directory = args.avatars.resolve(strict=True)
    if not directory.is_dir():
        raise ValueError("Missing avatar directory")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        stats = count_state(connection)
        selected = collect_avatars(connection, directory, stats)
    clean = stats["integrityOK"] and not any(stats[k] for k in (
        "foreignKeyErrors", "ledgerMismatches", "missingAvatars",
    ))
    stats["drained"] = not any(stats[k] for k in UNSETTLED)
    if not clean or (args.require_drained and not stats["drained"]):
        return stats, 2
    if args.legacy_avatar_dir:
        target = args.legacy_avatar_dir.resolve()
        if target.is_relative_to(directory):
            raise ValueError("Use a new directory outside the source tree")
        target.mkdir(mode=0o700, exist_ok=False)
        for source, name in selected:
            with source.open("rb") as src, (target / name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
        stats["exportedAvatars"] = len(selected)
    return stats, 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path, help="standalone backup, never a live DB")
    parser.add_argument("--avatars", required=True, type=Path, help="corresponding offline avatar directory")
    parser.add_argument("--require-drained", action="store_true", help="also fail if work or holds remain")
    parser.add_argument("--legacy-avatar-dir", type=Path, help="export to a new directory for a legacy read test")
    try:
        stats, code = verify(parser.parse_args())
    except (OSError, sqlite3.Error, ValueError):
        # Keep identifiers, private paths and financial records out of logs.
        stats = {"error": "Invalid or unavailable snapshot or export path. Do not use a partial export."}
        code = 2
    print(json.dumps(stats, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())

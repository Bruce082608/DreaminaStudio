"""Machine-only, aggregate read access for the daily operating brief."""
import hashlib
import hmac
import os
import re
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

try:
    from ..account_service import CHINA_TIME
    from ..app_config import get_state_store
    from ..generation_errors import failure_kind
    from ..operating_expenses import reporting_today
except ImportError:  # uvicorn main:app from backend/
    from account_service import CHINA_TIME
    from app_config import get_state_store
    from generation_errors import failure_kind
    from operating_expenses import reporting_today


DIGEST_ENV = "DREAMINA_BRIEFING_TOKEN_SHA256"
NO_STORE = {"Cache-Control": "private, no-store"}
ACTIVE_STATES = ("queued", "generating", "reconciling")
KNOWN_STATES = (*ACTIVE_STATES, "completed", "failed", "cancelled")


def require_briefing_token(authorization: Optional[str] = Header(default=None)):
    expected = os.environ.get(DIGEST_ENV, "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise HTTPException(404, "Not found", headers=NO_STORE)

    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        actual = hashlib.sha256(token.encode("ascii")).hexdigest()
        if hmac.compare_digest(actual, expected):
            return
    raise HTTPException(
        401, "Invalid briefing credentials",
        headers={**NO_STORE, "WWW-Authenticate": "Bearer"},
    )


router = APIRouter(
    prefix="/ops",
    dependencies=[Depends(require_briefing_token)],
    include_in_schema=False,
)


@router.get("/briefing")
def get_daily_briefing(response: Response, selected: Optional[date] = Query(None, alias="date")):
    today = reporting_today()
    day = selected or today - timedelta(days=1)
    if not today - timedelta(days=31) <= day < today:
        raise HTTPException(422, "Choose a completed day in the past 31 days", headers=NO_STORE)
    start = datetime.combine(day, time.min, tzinfo=CHINA_TIME)
    end = start + timedelta(days=1)
    params = {"start": start.timestamp(), "end": end.timestamp(), "day": day.isoformat()}

    # Match the admin accounting definition. Recharge credit postings are
    # not settlement events, and unapplied/void expense records are excluded.
    with get_state_store().transaction(immediate=False) as conn:
        recharge = conn.execute(
            """
            SELECT COUNT(*) AS count,
                   COUNT(*) - COUNT(json_extract(payload, '$.priceCny')) AS unpriced,
                   COALESCE(SUM(CAST(ROUND(json_extract(payload, '$.priceCny') * 100) AS INTEGER)), 0) AS fen
            FROM credit_transactions
            WHERE type = 'recharge' AND created_at >= :start AND created_at < :end
            """, params,
        ).fetchone()
        expense_fen = conn.execute(
            """
            SELECT COALESCE(SUM(amount_fen), 0) FROM operating_expenses
            WHERE expense_date = :day AND voided_at IS NULL
            """, params,
        ).fetchone()[0]

        submitted = Counter()
        for row in conn.execute(
            """
            SELECT status, COUNT(*) AS count FROM agent_runs
            WHERE created_at >= :start AND created_at < :end
            GROUP BY status
            """, params,
        ):
            status = row["status"]
            submitted[status if status in KNOWN_STATES else "other"] += row["count"]

        active = {
            row["status"]: row["count"] for row in conn.execute(
                """
                SELECT status, COUNT(*) AS count FROM agent_runs
                WHERE status IN ('queued', 'generating', 'reconciling')
                GROUP BY status
                """
            )
        }

        # Reuse the existing controlled error taxonomy. Never return input
        # text, raw messages, provider log identifiers or individual runs.
        reasons = Counter(
            failure_kind(row[0] or "") for row in conn.execute(
                """
                SELECT substr(COALESCE(NULLIF(json_extract(run.payload, '$.error'), ''),
                    (SELECT json_extract(scene.value, '$.error')
                     FROM json_each(run.payload, '$.scenes') AS scene
                     WHERE scene.type = 'object'
                       AND json_extract(scene.value, '$.status') = 'failed'
                       AND json_type(scene.value, '$.error') = 'text'
                     LIMIT 1)), 1, 2048)
                FROM agent_runs AS run
                WHERE run.status = 'failed' AND run.created_at >= :start AND run.created_at < :end
                """, params,
            )
        )

    response.headers.update(NO_STORE)
    return {
        "schemaVersion": 1,
        "date": day.isoformat(),
        "timezone": "UTC+08:00",
        "windowStart": start.isoformat(),
        "windowEndExclusive": end.isoformat(),
        "asOf": datetime.now(CHINA_TIME).isoformat(),
        "billing": {
            "currency": "CNY",
            "postedRechargeFen": recharge["fen"],
            "postedRechargeCount": recharge["count"],
            "unpricedRechargeCount": recharge["unpriced"],
            "recordedExpenseFen": expense_fen,
            "ledgerNetFen": recharge["fen"] - expense_fen,
            "paymentSettlementNetFen": None,
        },
        "generation": {
            # Counts retained agent-run rows (including retries), not distinct
            # requests, shots, provider calls or unresolved incidents.
            "countUnit": "retained_agent_run",
            # Cohort by creation date; current statuses, not the day's end.
            "submitted": sum(submitted.values()),
            "submittedStatusAsOf": {status: submitted[status] for status in (*KNOWN_STATES, "other")},
            "activeNow": {status: active.get(status, 0) for status in ACTIVE_STATES},
            "topFailureCategories": [
                {"category": category, "count": count}
                for category, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0]))[:5]
            ],
        },
    }

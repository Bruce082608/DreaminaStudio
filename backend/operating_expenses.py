"""Post monthly operating expenses with a durable cursor per rule."""

import asyncio
import logging
import time
from calendar import monthrange
from datetime import date, datetime
from sqlite3 import Connection

try:
    from .account_service import CHINA_TIME
    from .app_config import get_state_store
except ImportError:  # pragma: no cover - flat layout fallback
    from account_service import CHINA_TIME
    from app_config import get_state_store


logger = logging.getLogger("dreamina_backend")
CHECK_INTERVAL_SECONDS = 60


def reporting_today() -> date:
    return datetime.now(CHINA_TIME).date()


def next_month_date(day: date, anchor_day: int) -> date | None:
    if day.year == date.max.year and day.month == 12:
        return None
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(anchor_day, monthrange(year, month)[1]))


def post_due_expenses(connection: Connection, today: date, *, rule_id: str | None = None) -> None:
    """Insert all due entries and advance each cursor in the same write transaction."""
    sql = "SELECT * FROM operating_expense_rules WHERE stopped_at IS NULL AND next_date <= ?"
    params = (today.isoformat(),)
    if rule_id is not None:
        sql += " AND id = ?"
        params += (rule_id,)

    for rule in connection.execute(sql, params).fetchall():
        due = date.fromisoformat(rule["next_date"])
        anchor_day = date.fromisoformat(rule["first_date"]).day
        while due is not None and due <= today:
            expense_date = due.isoformat()
            # Stable even if a posted expense is later corrected or voided.
            expense_id = f"{rule['id']}:{expense_date[:7]}"
            connection.execute(
                """INSERT INTO operating_expenses
                    (id, expense_date, category, title, amount_fen, created_at, recurring_rule_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                (expense_id, expense_date, rule["category"], rule["title"], rule["amount_fen"], time.time(), rule["id"]),
            )
            due = next_month_date(due, anchor_day)
        connection.execute(
            "UPDATE operating_expense_rules SET next_date = ? WHERE id = ?",
            (due.isoformat() if due is not None else None, rule["id"]),
        )


def post_due_monthly_expenses() -> None:
    with get_state_store().transaction() as connection:
        post_due_expenses(connection, reporting_today())


async def recurring_expense_worker() -> None:
    while True:
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(post_due_monthly_expenses)
        except Exception:
            logger.exception("Could not post due monthly operating expenses.")

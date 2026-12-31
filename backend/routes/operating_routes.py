"""Admin dashboard for posted recharge revenue and operating expenses."""

import time
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

try:
    from .. import operating_expenses
    from ..account_service import CHINA_TIME
    from ..app_config import get_state_store
    from ..deps import require_admin
except ImportError:  # pragma: no cover - flat layout fallback
    import operating_expenses
    from account_service import CHINA_TIME
    from app_config import get_state_store
    from deps import require_admin


router = APIRouter(prefix="/admin/operating-analysis", dependencies=[Depends(require_admin)])
ExpenseCategory = Literal["models", "hosting", "storage", "subscriptions", "marketing", "other"]


class ExpenseFields(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    expenseDate: date
    category: ExpenseCategory
    title: str = Field(min_length=1, max_length=160)
    amountCny: Decimal = Field(gt=0, max_digits=12, decimal_places=2)

    def storage_values(self) -> tuple:
        return self.expenseDate.isoformat(), self.category, self.title, int(self.amountCny * 100)


class ExpenseCreate(ExpenseFields):
    id: str = Field(min_length=12, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class ExpenseUpdate(ExpenseFields):
    version: int = Field(ge=1)


def expense_record(row) -> dict:
    return {
        "id": row["id"],
        "expenseDate": row["expense_date"],
        "category": row["category"],
        "title": row["title"],
        "amountFen": row["amount_fen"],
        "version": row["version"],
        "recurringMonthly": row["recurring_rule_id"] is not None,
    }


def monthly_expense_record(row) -> dict:
    return {
        "id": row["id"],
        "expenseDate": row["first_date"],
        "nextExpenseDate": row["next_date"],
        "category": row["category"],
        "title": row["title"],
        "amountFen": row["amount_fen"],
    }


def monthly_expense_row(connection, rule_id: str):
    row = connection.execute("SELECT * FROM operating_expense_rules WHERE id = ?", (rule_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "未找到这笔每月固定支出")
    return row


def expense_row(connection, expense_id: str):
    row = connection.execute("SELECT * FROM operating_expenses WHERE id = ?", (expense_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "未找到这笔支出")
    return row


def same_expense(row, values) -> bool:
    return (row["expense_date"], row["category"], row["title"], row["amount_fen"]) == values


def totals(income: int, expense: int) -> dict:
    return {"incomeFen": income, "expenseFen": expense, "netFen": income - expense}


@router.get("")
def get_operating_analysis(selected: date | None = Query(None, alias="date")):
    today = operating_expenses.reporting_today()
    selected = selected or today
    month_start = selected.replace(day=1)
    month_end = selected.replace(day=monthrange(selected.year, selected.month)[1])
    start_at = datetime(month_start.year, month_start.month, 1, tzinfo=CHINA_TIME).timestamp()
    stop_at = start_at + month_end.day * 86400

    with get_state_store().transaction(immediate=False) as connection:
        # The site's reporting timezone is fixed UTC+8. Offsets keep the database
        # grouping aligned with the same month boundary used by the date picker.
        income_rows = connection.execute(
            """SELECT CAST((created_at - :start) / 86400 AS INTEGER) AS day_offset,
                      SUM(COALESCE(CAST(ROUND(json_extract(payload, '$.priceCny') * 100) AS INTEGER), 0)) AS income_fen
               FROM credit_transactions
               WHERE type = 'recharge' AND created_at >= :start AND created_at < :stop
               GROUP BY day_offset""",
            {"start": start_at, "stop": stop_at},
        ).fetchall()
        expenses = [expense_record(row) for row in connection.execute(
            """SELECT * FROM operating_expenses
               WHERE voided_at IS NULL AND expense_date BETWEEN ? AND ?
               ORDER BY expense_date DESC, created_at DESC, id""",
            (month_start.isoformat(), month_end.isoformat()),
        )]
        monthly_expenses = [monthly_expense_record(row) for row in connection.execute(
            """SELECT * FROM operating_expense_rules WHERE stopped_at IS NULL
               ORDER BY next_date IS NULL, next_date, title, id""",
        )]

    income_by_offset = {row["day_offset"]: row["income_fen"] for row in income_rows}
    expense_by_date: dict[str, int] = {}
    for expense in expenses:
        day = expense["expenseDate"]
        expense_by_date[day] = expense_by_date.get(day, 0) + expense["amountFen"]

    daily = []
    for offset in range(month_end.day):
        day = (month_start + timedelta(days=offset)).isoformat()
        daily.append({"date": day, **totals(income_by_offset.get(offset, 0), expense_by_date.get(day, 0))})
    return {
        "date": selected.isoformat(),
        "today": today.isoformat(),
        "day": daily[selected.day - 1],
        "month": totals(sum(income_by_offset.values()), sum(expense_by_date.values())),
        "daily": daily,
        "expenses": expenses,
        "monthlyExpenses": monthly_expenses,
    }


@router.post("/monthly-expenses", status_code=201)
def create_monthly_expense(payload: ExpenseCreate):
    first_date, category, title, amount_fen = payload.storage_values()
    with get_state_store().transaction() as connection:
        connection.execute(
            """INSERT INTO operating_expense_rules (id, first_date, next_date, category, title, amount_fen)
               VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
            (payload.id, first_date, first_date, category, title, amount_fen),
        )
        row = monthly_expense_row(connection, payload.id)
        fields = (row["first_date"], row["category"], row["title"], row["amount_fen"])
        if row["stopped_at"] is not None or fields != (first_date, category, title, amount_fen):
            raise HTTPException(409, "该固定支出提交已处理，请刷新后核对明细")
        operating_expenses.post_due_expenses(connection, operating_expenses.reporting_today(), rule_id=payload.id)
        return monthly_expense_record(monthly_expense_row(connection, payload.id))


@router.delete("/monthly-expenses/{rule_id}", status_code=204, response_class=Response)
def stop_monthly_expense(rule_id: str):
    with get_state_store().transaction() as connection:
        row = monthly_expense_row(connection, rule_id)
        if row["stopped_at"] is None:
            operating_expenses.post_due_expenses(connection, operating_expenses.reporting_today(), rule_id=rule_id)
            connection.execute("UPDATE operating_expense_rules SET stopped_at = ? WHERE id = ?", (time.time(), rule_id))
    return Response(status_code=204)


@router.post("/expenses", status_code=201)
def create_expense(payload: ExpenseCreate):
    values = payload.storage_values()
    with get_state_store().transaction() as connection:
        connection.execute(
            """INSERT INTO operating_expenses (id, expense_date, category, title, amount_fen, created_at)
               VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
            (payload.id, *values, time.time()),
        )
        row = expense_row(connection, payload.id)
        if row["voided_at"] is not None or not same_expense(row, values):
            raise HTTPException(409, "该支出提交已处理，请刷新后核对明细")
        return expense_record(row)


@router.put("/expenses/{expense_id}")
def update_expense(expense_id: str, payload: ExpenseUpdate):
    values = payload.storage_values()
    with get_state_store().transaction() as connection:
        row = expense_row(connection, expense_id)
        if row["voided_at"] is not None:
            raise HTTPException(409, "这笔支出已作废，请刷新明细")
        if same_expense(row, values):
            return expense_record(row)
        if row["version"] != payload.version:
            raise HTTPException(409, "这笔支出已更新，请刷新后重新编辑")
        connection.execute(
            """UPDATE operating_expenses SET expense_date = ?, category = ?, title = ?,
                   amount_fen = ?, version = version + 1 WHERE id = ?""",
            (*values, expense_id),
        )
        return expense_record(expense_row(connection, expense_id))


@router.delete("/expenses/{expense_id}", status_code=204, response_class=Response)
def void_expense(expense_id: str, version: int = Query(ge=1)):
    with get_state_store().transaction() as connection:
        row = expense_row(connection, expense_id)
        if row["voided_at"] is None:
            if row["version"] != version:
                raise HTTPException(409, "这笔支出已更新，请刷新后重新确认")
            connection.execute(
                "UPDATE operating_expenses SET voided_at = ?, version = version + 1 WHERE id = ?",
                (time.time(), expense_id),
            )
    return Response(status_code=204)

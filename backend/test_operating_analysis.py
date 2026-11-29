import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app_config, main, operating_expenses
from backend.account_service import CHINA_TIME
from backend.test_studio_agent import IsolatedDataMixin


ENDPOINT = "/admin/operating-analysis"


class OperatingAnalysisTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.addCleanup(self.stop_isolated_data)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.admin = self.add_user("admin", "admin@example.com", role="admin")
        self.customer = self.add_user("customer", "customer@example.com")
        self.headers = self.auth(self.admin)

    def auth(self, user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def transaction(self, identifier, timestamp, price, transaction_type="recharge"):
        app_config.get_state_store().append_credit_transaction({
            "id": identifier, "userId": self.customer.id, "userEmail": self.customer.email,
            "type": transaction_type, "amount": 100, "balanceAfter": 100, "priceCny": price,
            "createdAt": datetime.fromisoformat(timestamp).timestamp(),
        })

    def expense(self, identifier="expense-default", expense_date="2024-02-29", amount="1.30", **updates):
        data = {"id": identifier, "expenseDate": expense_date, "amountCny": amount,
                "category": "hosting", "title": "服务器续费", **updates}
        return self.client.post(f"{ENDPOINT}/expenses", json=data, headers=self.headers)

    def report(self, date=None):
        response = self.client.get(ENDPOINT, params={"date": date} if date else {}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_requires_admin_for_reading_and_mutating(self):
        self.assertEqual(self.client.get(ENDPOINT).status_code, 401)
        for method, path in (("GET", ""), ("POST", "/expenses"),
                             ("PUT", "/expenses/expense-default"), ("DELETE", "/expenses/expense-default?version=1"),
                             ("POST", "/monthly-expenses"), ("DELETE", "/monthly-expenses/monthly-hosting")):
            response = self.client.request(method, ENDPOINT + path, headers=self.auth(self.customer))
            self.assertEqual(response.status_code, 403)

    def test_daily_and_monthly_figures_use_utc_plus_eight_boundaries(self):
        self.transaction("january", "2024-01-31T15:59:59+00:00", 99)
        self.transaction("first-day", "2024-01-31T16:00:00+00:00", 2.50)
        self.transaction("day-before", "2024-02-28T15:59:59+00:00", 0.20)
        self.transaction("day-start", "2024-02-28T16:00:00+00:00", 0.10)
        self.transaction("month-last", "2024-02-29T15:59:59+00:00", 12.34)
        self.transaction("march", "2024-02-29T16:00:00+00:00", 99.90)
        self.transaction("grant", "2024-02-28T16:00:00+00:00", 100, "admin_grant")
        self.transaction("refund", "2024-02-28T16:00:00+00:00", 100, "refund")
        self.transaction("no-price", "2024-02-28T16:00:00+00:00", None)
        for args in (("expense-first", "2024-02-01", "8.01"), ("expense-last-1", "2024-02-29", "1.30"),
                     ("expense-last-2", "2024-02-29", "0.02"), ("expense-march", "2024-03-01", "100.00")):
            response = self.expense(*args)
            self.assertEqual(response.status_code, 201, response.text)

        report = self.report("2024-02-29")
        self.assertEqual(report["day"], {"date": "2024-02-29", "incomeFen": 1244, "expenseFen": 132, "netFen": 1112})
        self.assertEqual(report["month"], {"incomeFen": 1514, "expenseFen": 933, "netFen": 581})
        self.assertEqual(len(report["daily"]), 29)
        self.assertEqual(len(report["expenses"]), 3)
        self.assertEqual(report["daily"][0]["incomeFen"], 250)
        self.assertEqual(self.report("2024-03-01")["day"]["netFen"], -10)
        self.assertEqual(self.report()["date"], datetime.now(CHINA_TIME).date().isoformat())

    def test_expense_creation_retries_and_corrections_keep_the_total_consistent(self):
        first = self.expense()
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(self.expense().json(), first.json())
        self.assertEqual(self.expense(amount="3.45").status_code, 409)
        self.assertEqual(self.expense("expense-bad01", amount="1.001").status_code, 422)
        self.assertEqual(self.expense("expense-bad02", amount="0").status_code, 422)
        self.assertEqual(self.report("2024-02-29")["day"]["expenseFen"], 130)

        url = f"{ENDPOINT}/expenses/{first.json()['id']}"
        update = {"expenseDate": "2024-03-01", "category": "models", "title": "模型账单",
                  "amountCny": "2.35", "version": 1}
        edited = self.client.put(url, json=update, headers=self.headers)
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["version"], 2)
        self.assertEqual(self.client.put(url, json=update, headers=self.headers).json(), edited.json())
        self.assertEqual(self.client.put(url, json={**update, "amountCny": "3.11"}, headers=self.headers).status_code, 409)
        self.assertEqual(self.report("2024-02-29")["month"]["expenseFen"], 0)
        self.assertEqual(self.report("2024-03-01")["month"]["expenseFen"], 235)

        self.assertEqual(self.client.delete(url, params={"version": 1}, headers=self.headers).status_code, 409)
        for _ in range(2):
            self.assertEqual(self.client.delete(url, params={"version": 2}, headers=self.headers).status_code, 204)
        self.assertEqual(self.report("2024-03-01")["expenses"], [])
        self.assertEqual(self.report("2024-03-01")["month"]["expenseFen"], 0)

    def test_monthly_expense_waits_for_due_date_and_catches_up_once_per_month(self):
        payload = {"id": "monthly-hosting", "expenseDate": "2024-01-31", "amountCny": "18.25",
                   "category": "hosting", "title": "月度服务器费"}
        url = f"{ENDPOINT}/monthly-expenses"
        with patch.object(operating_expenses, "reporting_today", return_value=date(2024, 1, 30)):
            response = self.client.post(url, json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["nextExpenseDate"], "2024-01-31")
            self.assertEqual(self.report()["month"]["expenseFen"], 0)

        with patch.object(operating_expenses, "reporting_today", return_value=date(2024, 3, 31)):
            with ThreadPoolExecutor(max_workers=3) as workers:
                list(workers.map(lambda _: operating_expenses.post_due_monthly_expenses(), range(3)))
            response = self.client.post(url, json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["nextExpenseDate"], "2024-04-30")
            self.assertEqual(self.client.post(url, json={**payload, "amountCny": "20"}, headers=self.headers).status_code, 409)

        for day in ("2024-01-31", "2024-02-29", "2024-03-31"):
            report = self.report(day)
            self.assertEqual(report["day"]["expenseFen"], 1825)
            self.assertEqual(report["month"]["expenseFen"], 1825)
            self.assertEqual([expense["recurringMonthly"] for expense in report["expenses"]], [True])

        march = self.report("2024-03-31")["expenses"][0]
        self.assertEqual(self.client.delete(f"{ENDPOINT}/expenses/{march['id']}", params={"version": 1}, headers=self.headers).status_code, 204)
        with patch.object(operating_expenses, "reporting_today", return_value=date(2024, 4, 30)):
            stopped = self.client.delete(f"{url}/{payload['id']}", headers=self.headers)
            self.assertEqual(stopped.status_code, 204)
            self.assertEqual(self.client.delete(f"{url}/{payload['id']}", headers=self.headers).status_code, 204)
        with patch.object(operating_expenses, "reporting_today", return_value=date(2024, 6, 30)):
            operating_expenses.post_due_monthly_expenses()
        self.assertEqual(self.report("2024-03-31")["month"]["expenseFen"], 0)
        self.assertEqual(self.report("2024-04-30")["day"]["expenseFen"], 1825)
        self.assertEqual(self.report("2024-05-31")["month"]["expenseFen"], 0)
        self.assertEqual(self.report()["monthlyExpenses"], [])

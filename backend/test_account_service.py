"""Personal centre: settings, sign-in history, usage, library storage cap and
the optional notifications the settings control."""
import asyncio
import time
import unittest
from pathlib import Path

from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from backend import account_service, agent_service, app_config, main, run_retries, video_service
from backend.billing_service import create_credit_transaction
from backend.schemas import AgentCreatePayload, AgentRun, AgentRunScene
from backend.state_store import UploadQuotaError
from backend.test_studio_actions import StudioActionTestBase


def headers_for(user):
    return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}


class AccountTestBase(StudioActionTestBase, unittest.TestCase):
    def setUp(self):
        self.start_actions()
        self.client = TestClient(main.app)
        self.user = self.add_user("account-user", "account@example.com", balance=500)
        self.store = app_config.get_state_store()

    def tearDown(self):
        self.client.close()
        self.stop_actions()

    def notifications(self, kind=None):
        items = self.store.list_notifications(recipient_user_id=self.user.id, limit=50)
        return [item for item in items if kind is None or item["type"] == kind]

    def save_settings(self, **values):
        response = self.client.patch("/auth/me/settings", headers=headers_for(self.user), json=values)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()


class SettingsApiTest(AccountTestBase):
    def test_defaults_then_partial_updates_are_kept(self):
        response = self.client.get("/auth/me/settings", headers=headers_for(self.user))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["creationDefaults"]["taskType"], "text2video")
        self.assertTrue(response.json()["notifications"]["taskCompleted"])
        self.assertEqual(response.json()["lowBalanceThreshold"], 100)

        self.save_settings(creationDefaults={
            "taskType": "text2image", "model": "jimeng-4.0", "ratio": "1:1",
            "resolution": "2k", "duration": 5, "folderKey": "folder:abc123",
        })
        saved = self.save_settings(notifications={
            "taskCompleted": False, "taskFailed": True, "recharge": True, "lowBalance": True,
        }, lowBalanceThreshold=300)

        self.assertEqual(saved["creationDefaults"]["taskType"], "text2image")
        self.assertEqual(saved["creationDefaults"]["folderKey"], "folder:abc123")
        self.assertFalse(saved["notifications"]["taskCompleted"])
        self.assertEqual(saved["lowBalanceThreshold"], 300)
        reread = self.client.get("/auth/me/settings", headers=headers_for(self.user)).json()
        self.assertEqual(reread, saved)

    def test_invalid_values_are_refused(self):
        for body in (
            {"creationDefaults": {"taskType": "not-a-task"}},
            {"creationDefaults": {"folderKey": "../etc"}},
            {"creationDefaults": {"duration": 0}},
            {"lowBalanceThreshold": -1},
            {"unknown": True},
        ):
            response = self.client.patch("/auth/me/settings", headers=headers_for(self.user), json=body)
            self.assertEqual(response.status_code, 422, body)

    def test_malformed_stored_section_falls_back_to_defaults(self):
        self.store.update_user_metadata(self.user.id, changes={"settings": {
            "creationDefaults": {"taskType": "broken"}, "notifications": {"recharge": False},
            "lowBalanceThreshold": "lots",
        }})
        settings = account_service.load_settings(self.store.get_user(user_id=self.user.id))
        self.assertEqual(settings.creationDefaults.taskType, "text2video")
        self.assertFalse(settings.notifications.recharge)
        self.assertEqual(settings.lowBalanceThreshold, 100)


class LoginHistoryTest(AccountTestBase):
    def test_successful_sign_ins_are_listed_newest_first(self):
        agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36"
        failed = self.client.post("/auth/login", json={"email": self.user.email, "password": "wrong-password"})
        self.assertEqual(failed.status_code, 401)
        for _ in range(2):
            response = self.client.post(
                "/auth/login", headers={"User-Agent": agent},
                json={"email": self.user.email, "password": "CorrectPassword123"},
            )
            self.assertEqual(response.status_code, 200, response.text)

        events = self.client.get("/auth/me/logins", headers=headers_for(self.user)).json()
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["userAgent"], agent)
        self.assertEqual(events[0]["method"], "password")
        self.assertGreaterEqual(events[0]["createdAt"], events[1]["createdAt"])

    def test_history_keeps_the_newest_entries(self):
        for index in range(35):
            self.store.record_login_event(self.user.id, method="password", ip=f"192.0.2.{index}", user_agent="ua")
        self.assertEqual(len(self.store.list_login_events(self.user.id, limit=100)), 30)
        self.assertEqual(self.store.list_login_events(self.user.id, limit=1)[0]["ip"], "192.0.2.34")


class UsageTest(AccountTestBase):
    def add_run(self, run_id, *, media="video", outputs=1, status="completed", created_at=None):
        created_at = created_at or time.time()
        self.store.upsert_agent_run({
            "id": run_id, "userId": self.user.id, "userEmail": self.user.email, "status": status,
            "stage": status, "idea": run_id, "duration": 5, "style": "", "ratio": "16:9",
            "mediaType": media, "createdAt": created_at, "updatedAt": created_at,
            "scenes": [{"id": f"{run_id}-scene", "number": "01", "time": "", "title": "",
                        "prompt": "", "duration": 5, "mediaUrls": [f"/{run_id}-{i}.png" for i in range(outputs)]}],
        })

    def charge(self, amount, kind, created_at):
        user = main.UserRecord(**self.store.get_user(user_id=self.user.id))
        transaction = jsonable_encoder(create_credit_transaction(
            user, kind, amount, user.creditBalance + amount, kind,
        ))
        transaction["createdAt"] = created_at
        self.store.apply_credit_change(user_id=user.id, amount=amount, transaction=transaction)

    def test_month_and_total_counts(self):
        now = time.time()
        last_month = account_service.month_start(now) - 3600
        self.add_run("video-now")
        self.add_run("images-now", media="image", outputs=4)
        self.add_run("video-old", created_at=last_month)
        self.add_run("video-failed", status="failed")
        self.charge(-30, "debit", now)
        self.charge(10, "refund", now)
        self.charge(-50, "debit", last_month)
        self.charge(200, "recharge", now)

        usage = self.client.get("/auth/me/usage", headers=headers_for(self.user)).json()
        self.assertEqual(usage["month"], {"videos": 1, "images": 4, "creditsSpent": 20})
        self.assertEqual(usage["total"], {"videos": 2, "images": 4, "creditsSpent": 70})
        self.assertEqual(usage["storage"]["libraryLimitBytes"], 200 * 1024 * 1024)
        self.assertEqual(usage["storage"]["libraryLimitCount"], app_config.MAX_LIBRARY_ASSETS_PER_USER)

    def test_month_starts_at_china_midnight(self):
        # 2026-11-01 00:30 China time is still 2026-10-31 in UTC.
        moment = 1793464200.0
        self.assertEqual(account_service.month_start(moment), 1793462400.0)


class LibraryStorageTest(AccountTestBase):
    def upload(self, upload_id, size, *, in_library=True, limit=1000):
        staged = self.data_dir / f"{upload_id}.staged"
        staged.write_bytes(b"x" * size)
        payload = {
            "id": upload_id, "userId": self.user.id, "name": f"{upload_id}.png",
            "path": str(self.data_dir / "uploads" / self.user.id / f"{upload_id}.png"),
            "mediaType": "image", "inLibrary": in_library, "sizeBytes": size,
            "contentSha256": upload_id, "uploadKey": None,
            "uploadScope": "library" if in_library else "reference",
        }
        return self.store.accept_uploaded_reference(
            payload, staged_path=staged, count_limit=100, total_limit=10_000, library_bytes_limit=limit,
        )

    def test_library_bytes_are_capped_separately_from_references(self):
        self.upload("lib-1", 600)
        self.upload("ref-1", 900, in_library=False)
        with self.assertRaises(UploadQuotaError):
            self.upload("lib-2", 500)
        self.upload("lib-3", 400)
        usage = self.store.get_upload_usage(self.user.id)
        self.assertEqual((usage["libraryBytes"], usage["libraryCount"], usage["totalBytes"]), (1000, 2, 1900))

    def test_upload_policy_reports_the_library_cap(self):
        policy = self.client.get("/agent/upload-policy", headers=headers_for(self.user)).json()
        self.assertEqual(policy["maxLibraryBytes"], 200 * 1024 * 1024)


class TaskNotificationTest(AccountTestBase):
    def run_payload(self, run_id="task-run", **overrides):
        values = dict(
            id=run_id, userId=self.user.id, userEmail=self.user.email, idea="海边日落延时镜头",
            duration=5, style="", ratio="16:9", taskType="text2video",
            scenes=[AgentRunScene(id=f"{run_id}-scene-1", number="01", time="", title="", prompt="", duration=5)],
            createdAt=time.time(), updatedAt=time.time(),
        )
        values.update(overrides)
        return AgentRun(**values)

    def finish(self, run, status, **changes):
        agent_service.persist_agent_run(run)
        updated = run.model_copy(update={"status": status, "stage": status, **changes})
        agent_service.persist_agent_run(updated)
        return updated

    def test_completed_and_failed_runs_notify_once(self):
        done = self.finish(self.run_payload("done-run"), "completed")
        agent_service.persist_agent_run(done)
        self.finish(self.run_payload("failed-run", mediaType="image", taskType="text2image"), "failed")

        completed = self.notifications("task_completed")
        failed = self.notifications("task_failed")
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["title"], "视频生成完成")
        self.assertIn("海边日落延时镜头", completed[0]["message"])
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["title"], "图片生成失败")

    def test_preferences_director_runs_and_cancellations_stay_silent(self):
        self.save_settings(notifications={"taskCompleted": False, "taskFailed": True, "recharge": True, "lowBalance": True})
        self.finish(self.run_payload("quiet-run"), "completed")
        self.finish(self.run_payload("director-run", idempotencyKey="studio-plan:abc:0"), "failed")
        self.finish(self.run_payload("cancelled-run"), "failed", stage="cancelled")
        self.assertEqual(self.notifications(), [])

    def test_failure_waits_until_automatic_retries_stop(self):
        run = self.run_payload("retry-run")
        agent_service.persist_agent_run(run)
        with self.store.transaction() as connection:
            self.store.set_agent_run_retry(run.id, run.id, True, None, connection=connection)
        failed = run.model_copy(update={"status": "failed", "stage": "failed", "error": "上游超时"})
        agent_service.persist_agent_run(failed)
        self.assertEqual(self.notifications("task_failed"), [])

        asyncio.run(run_retries._finish(failed, "原任务参数已无法重新提交"))
        self.assertEqual(len(self.notifications("task_failed")), 1)


class LowBalanceTest(AccountTestBase):
    def test_notice_only_when_the_threshold_is_crossed(self):
        account_service.notify_low_balance(self.user.id, balance_before=150, balance_after=120, transaction_id="t1")
        account_service.notify_low_balance(self.user.id, balance_before=120, balance_after=90, transaction_id="t2")
        account_service.notify_low_balance(self.user.id, balance_before=90, balance_after=60, transaction_id="t3")
        notices = self.notifications("low_balance")
        self.assertEqual([notice["entityId"] for notice in notices], ["t2"])
        self.assertIn("90", notices[0]["message"])

        self.save_settings(notifications={"taskCompleted": True, "taskFailed": True, "recharge": True, "lowBalance": False})
        account_service.notify_low_balance(self.user.id, balance_before=150, balance_after=10, transaction_id="t4")
        self.assertEqual(len(self.notifications("low_balance")), 1)

    def test_generation_charge_triggers_the_notice(self):
        self.save_settings(lowBalanceThreshold=499)
        payload = AgentCreatePayload(
            taskType="text2video", idea="低余额提醒测试", duration=5, ratio="16:9",
            resolution="720p", jimengModel="seedance2.0fast",
        )
        asyncio.run(video_service.create_run(payload, self.user, "low-balance-run"))
        notices = self.notifications("low_balance")
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["actionPath"], "#/credits")


class RechargeNotificationTest(AccountTestBase):
    def test_recharge_results_respect_the_preference(self):
        from backend.notification_service import create_user_recharge_notification
        from backend.schemas import RechargeRequestRecord

        def decide(request_id):
            record = RechargeRequestRecord(
                id=request_id, userId=self.user.id, userEmail=self.user.email, packageId="p",
                packageLabel="体验包", credits=100, priceCny=10, status="approved",
                createdAt=time.time(), handledAt=time.time(),
            )
            with self.store.transaction() as connection:
                create_user_recharge_notification(record, approved=True, connection=connection)

        decide("recharge-1")
        self.save_settings(notifications={"taskCompleted": True, "taskFailed": True, "recharge": False, "lowBalance": True})
        decide("recharge-2")
        self.assertEqual([n["entityId"] for n in self.notifications("recharge_approved")], ["recharge-1"])


if __name__ == "__main__":
    unittest.main()

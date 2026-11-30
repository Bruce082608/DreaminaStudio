"""Comprehensive regression tests for Phase 1 & Phase 2 privacy/security hardening."""
import asyncio
import json
import tempfile
import time
import unittest
from typing import Optional
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from backend import (
    agent_service,
    app_config,
    auth,
    main,
    provider_media,
    security_utils,
    studio_actions,
    studio_gateway,
    studio_media_review,
    totp,
)
from backend.routes import auth_routes, ops_routes
from backend.schemas import AgentRun, AgentRunScene
from backend.studio_actions import PlanShotInput

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc````\x00\x00"
    b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class PrivacySecurityHardeningTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.outputs_dir = self.data_dir / "outputs"
        self.uploads_dir = self.data_dir / "uploads"
        self.avatars_dir = self.data_dir / "avatars"
        self.outputs_dir.mkdir(parents=True)
        self.uploads_dir.mkdir(parents=True)
        self.avatars_dir.mkdir(parents=True)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
            patch.object(app_config, "UPLOADS_DIR", self.uploads_dir),
            patch.object(app_config, "OUTPUTS_DIR", self.outputs_dir),
            patch.object(app_config, "AVATARS_DIR", self.avatars_dir),
            patch.object(app_config, "NOTIFICATION_SETTINGS_FILE", self.data_dir / "notification_settings.json"),
            patch.object(app_config, "IS_PRODUCTION", False),
            patch.object(app_config, "REQUIRE_ADMIN_2FA", False),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()
        main.reset_login_limiters()
        main.registration_limiter.clear_all()
        main.redeem_failure_limiter.clear_all()
        main.redeem_attempt_limiter.clear_all()
        ops_routes.clear_readiness_probe_cache()
        main.agent_runs.clear()
        main.shots_db.clear()
        main.uploaded_references.clear()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        main.reset_login_limiters()
        main.registration_limiter.clear_all()
        main.redeem_failure_limiter.clear_all()
        main.redeem_attempt_limiter.clear_all()
        ops_routes.clear_readiness_probe_cache()
        main.agent_runs.clear()
        main.shots_db.clear()
        main.uploaded_references.clear()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def add_user(self, *, user_id: str, email: str, role: str = "user", password: str = "CorrectPassword123") -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name="Tester",
            email=email,
            passwordHash=main.hash_password(password),
            role=role,
            creditBalance=100,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})
        return user

    @staticmethod
    def headers(email: str, token_version: Optional[int] = None) -> dict[str, str]:
        if token_version is None:
            stored = app_config.get_state_store().get_user(email=email)
            token_version = int(stored.get("tokenVersion", 0) or 0)
        return {"Authorization": f"Bearer {main.create_auth_token(email, token_version)}"}

    def test_production_docs_disabled_and_gateway_url_preserved(self):
        self.assertEqual(
            main.fastapi_docs_kwargs(True),
            {"docs_url": None, "redoc_url": None, "openapi_url": None},
        )
        self.assertEqual(main.fastapi_docs_kwargs(False), {})
        self.assertEqual(studio_gateway.BASE_URL, "https://ai.lcodex.cc/v1")
        self.assertEqual(provider_media.PROVIDER_MEDIA_TTL_SECONDS, 1800)
        self.assertLessEqual(app_config.OUTPUT_URL_TTL_SECONDS, 900)

    def test_health_ready_blocks_proxied_external_ips_in_production_and_caches_disk_probe(self):
        with patch.object(app_config, "IS_PRODUCTION", True):
            blocked = self.client.get("/health/ready", headers={"X-Real-IP": "203.0.113.50"})
            self.assertEqual(blocked.status_code, 404)
            blocked_xff = self.client.get("/health/ready", headers={"X-Forwarded-For": "198.51.100.7"})
            self.assertEqual(blocked_xff.status_code, 404)

        ops_routes.clear_readiness_probe_cache()
        probe_dir = self.data_dir / "probe-cache"
        self.assertTrue(ops_routes.probe_writable_directory(probe_dir))
        with patch.object(Path, "open", side_effect=AssertionError("disk probe should be cached")):
            self.assertTrue(ops_routes.probe_writable_directory(probe_dir))

    def test_payment_qr_completely_removed(self):
        repo_root = Path(__file__).resolve().parent.parent
        self.assertFalse((repo_root / "public" / "alipay-payment-qr.jpg").exists())
        self.assertEqual(self.client.get("/billing/payment-qr").status_code, 404)
        member = self.add_user(user_id="qr-user", email="qr-user@example.com")
        (self.data_dir / "alipay-payment-qr.jpg").write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        self.assertEqual(
            self.client.get("/billing/payment-qr", headers=self.headers(member.email)).status_code,
            404,
        )

    def test_hkdf_subkey_domain_separation_and_nosniff_media_headers(self):
        subkeys = {
            auth.auth_token_signing_key(),
            auth.output_url_signing_key(),
            auth.thumb_url_signing_key(),
            auth.provider_media_signing_key(),
            auth.avatar_url_signing_key(),
            auth.recharge_quote_signing_key(),
        }
        self.assertEqual(len(subkeys), 6)

        output_file = self.outputs_dir / "run-hkdf" / "scene-1" / "clip.mp4"
        output_file.parent.mkdir(parents=True)
        output_file.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 16)
        signed_output = auth.sign_output_url("/api/outputs/run-hkdf/scene-1/clip.mp4")
        parsed_out = urlsplit(signed_output)
        out_resp = self.client.get(f"{parsed_out.path.removeprefix('/api')}?{parsed_out.query}")
        self.assertEqual(out_resp.status_code, 200)
        self.assertEqual(out_resp.headers.get("x-content-type-options"), "nosniff")

        expires = int(time.time()) + 600
        raw_secret_sig = security_utils.sign_download_path("run-hkdf/scene-1/clip.mp4", expires, app_config.AUTH_SECRET)
        wrong_domain = self.client.get(
            "/outputs/run-hkdf/scene-1/clip.mp4",
            params={"expires": expires, "signature": raw_secret_sig},
        )
        self.assertEqual(wrong_domain.status_code, 403)

        upload_file = self.uploads_dir / "u1" / "ref.png"
        upload_file.parent.mkdir(parents=True)
        upload_file.write_bytes(PNG_BYTES)
        with patch.object(app_config, "PUBLIC_BASE_URL", "https://example.test"):
            pm_url = provider_media.signed_provider_media_url(upload_file)
        parsed_pm = urlsplit(pm_url)
        pm_resp = self.client.get(f"{parsed_pm.path.removeprefix('/api')}?{parsed_pm.query}")
        self.assertEqual(pm_resp.status_code, 200)
        self.assertEqual(pm_resp.headers.get("x-content-type-options"), "nosniff")

    def test_avatar_endpoint_requires_valid_hmac_signature(self):
        member = self.add_user(user_id="avatar-user", email="avatar@example.com")
        avatar_resp = self.client.post(
            "/auth/me/avatar",
            headers=self.headers(member.email),
            files={"avatar": ("avatar.png", PNG_BYTES, "image/png")},
        )
        self.assertEqual(avatar_resp.status_code, 200, avatar_resp.text)
        avatar_url = avatar_resp.json()["user"]["avatarUrl"]
        parsed = urlsplit(avatar_url)
        query = parse_qs(parsed.query)
        self.assertIn("signature", query)
        self.assertIn("expires", query)

        unsigned = self.client.get(parsed.path.removeprefix("/api"))
        self.assertEqual(unsigned.status_code, 422)
        tampered = self.client.get(
            parsed.path.removeprefix("/api"),
            params={"expires": query["expires"][0], "signature": "0" * 64},
        )
        self.assertEqual(tampered.status_code, 403)

        valid = self.client.get(f"{parsed.path.removeprefix('/api')}?{parsed.query}")
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(valid.headers.get("x-content-type-options"), "nosniff")

    def test_uncensored_conversation_blocks_media_review_to_deepseek(self):
        member = self.add_user(user_id="uncensored-user", email="uncensored@example.com")
        store = app_config.get_state_store()
        store.create_studio_conversation(
            conversation_id="conv-uncensored",
            user_id=member.id,
            title="Uncensored",
        )
        store.set_studio_conversation_options(
            conversation_id="conv-uncensored",
            user_id=member.id,
            reasoning_effort="high",
            model_choice="uncensored",
        )
        view = studio_actions.propose_plan(
            member,
            "conv-uncensored",
            "无审查分镜",
            "简介",
            [PlanShotInput(title="镜头1", prompt="海边夜景人物行走", task_type="text2video", model="seedance2.0fast")],
        )
        self.assertTrue(view["reviewDisabled"])
        self.assertEqual(view["reviewRetries"], 0)

        with patch.object(studio_actions, "dispatch_plan", AsyncMock()):
            approved = asyncio.run(
                studio_actions.approve(view["actionId"], member, review_retries=2)
            )
        self.assertTrue(approved["reviewDisabled"])
        self.assertEqual(approved["reviewRetries"], 0)
        stored_action = store.get_studio_action(view["actionId"])
        self.assertFalse(stored_action["payload"]["review"]["enabled"])

        run = AgentRun(
            id="run-uncensored-shot",
            userId=member.id,
            userEmail=member.email,
            idea="海边夜景人物行走",
            jimengModel="seedance2.0fast",
            taskType="text2video",
            duration=5,
            style="",
            ratio="16:9",
            status="completed",
            mediaType="video",
            scenes=[AgentRunScene(id="s1", number="1", time="00:00", title="1", prompt="p", duration=5, status="completed", mediaType="video", videoUrl="/api/outputs/x.mp4")],
            createdAt=time.time(),
            updatedAt=time.time(),
        )
        with patch.object(studio_media_review, "inspect_run", AsyncMock(side_effect=AssertionError("DeepSeek review must not be called"))):
            asyncio.run(studio_actions._review_shot(view["actionId"], 0, run, "海边夜景人物行走"))

    def test_limiter_eviction_resistance_three_tier_login_and_redeem_limit(self):
        limiter = security_utils.BoundedFailureLimiter(window_seconds=60, max_attempts=2, max_keys=3)
        limiter.record_failure("attacker-target", now=100.0)
        limiter.record_failure("attacker-target", now=101.0)
        self.assertFalse(limiter.is_allowed("attacker-target", now=102.0)[0])
        for idx in range(10):
            limiter.record_failure(f"flood-{idx}", now=103.0 + idx)
        self.assertFalse(limiter.is_allowed("attacker-target", now=115.0)[0])

        user = self.add_user(user_id="spray-user", email="spray@example.com")
        with patch.object(app_config, "TRUST_PROXY_HEADERS", True), \
                patch.object(app_config, "LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 50), \
                patch.object(app_config, "LOGIN_EMAIL_RATE_LIMIT_MAX_ATTEMPTS", 3):
            for idx in range(3):
                r = self.client.post(
                    "/auth/login",
                    json={"email": user.email, "password": "wrong"},
                    headers={"X-Real-IP": f"198.51.100.{idx + 1}"},
                )
                self.assertEqual(r.status_code, 401)
            blocked_email = self.client.post(
                "/auth/login",
                json={"email": user.email, "password": "CorrectPassword123"},
                headers={"X-Real-IP": "203.0.113.99"},
            )
            self.assertEqual(blocked_email.status_code, 429)

        main.reset_login_limiters()
        with patch.object(auth_routes, "verify_dummy_password") as dummy_spy:
            missing = self.client.post("/auth/login", json={"email": "nobody@example.com", "password": "Password123"})
            self.assertEqual(missing.status_code, 401)
            dummy_spy.assert_called_once()

        redeemer = self.add_user(user_id="redeemer", email="redeemer@example.com")
        with patch.object(app_config, "ENABLE_REDEEM_RECHARGE", True), \
                patch.object(app_config, "REDEEM_RATE_LIMIT_MAX_ATTEMPTS", 2):
            for _ in range(2):
                resp = self.client.post("/billing/redeem", headers=self.headers(redeemer.email), json={"code": "BADCODE"})
                self.assertIn(resp.status_code, (400, 404))
            throttled = self.client.post("/billing/redeem", headers=self.headers(redeemer.email), json={"code": "BADCODE"})
            self.assertEqual(throttled.status_code, 429)

    def test_secure_delete_and_cascade_scrubbing(self):
        store = app_config.get_state_store()
        with store.connection() as conn:
            self.assertEqual(conn.execute("PRAGMA secure_delete").fetchone()[0], 1)

        member = self.add_user(user_id="del-user", email="del-user@example.com")
        store.create_studio_conversation(
            conversation_id="conv-del",
            user_id=member.id,
            title="秘密对话",
        )
        view = studio_actions.propose_plan(
            member,
            "conv-del",
            "分镜方案",
            "高度私密的故事摘要",
            [PlanShotInput(title="镜头1", prompt="私密提示词内容", task_type="text2video", model="seedance2.0fast")],
        )
        run = AgentRun(
            id="run-del-1",
            userId=member.id,
            userEmail=member.email,
            idea="私密提示词内容",
            jimengModel="seedance2.0fast",
            taskType="text2video",
            duration=5,
            style="",
            ratio="16:9",
            status="completed",
            scenes=[AgentRunScene(id="s1", number="1", time="00:00", title="1", prompt="私密提示词内容", duration=5, status="completed")],
            idempotencyKey=f"studio-plan:{view['actionId']}:0",
            createdAt=time.time(),
            updatedAt=time.time(),
        )
        agent_service.persist_agent_run(run)
        store.create_worker_job({
            "id": "wjob-del-1",
            "provider": "comfyui",
            "runId": run.id,
            "sceneId": "s1",
            "userId": member.id,
            "template": "wan22_t2v",
            "params": {"prompt": "私密提示词内容"},
        })
        store.create_notification({
            "id": "notif-del-1",
            "eventKey": "task:run-del-1",
            "recipientUserId": member.id,
            "type": "task_succeeded",
            "severity": "success",
            "title": "完成",
            "message": "私密提示词内容",
            "entityId": run.id,
            "createdAt": time.time(),
        })

        self.assertTrue(store.delete_studio_conversation(conversation_id="conv-del", user_id=member.id))
        scrubbed_action = store.get_studio_action(view["actionId"])
        self.assertEqual(scrubbed_action["payload"]["summary"], "")
        self.assertEqual(scrubbed_action["payload"]["shots"][0]["request"]["idea"], "")
        self.assertTrue(scrubbed_action["payload"]["historyScrubbed"])

        self.assertTrue(store.delete_agent_run(run.id))
        with store.connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM worker_jobs WHERE run_id = ?", (run.id,)).fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM notifications WHERE entity_id = ?", (run.id,)).fetchone()[0], 0)
        self.assertIsNone(store.get_studio_action(view["actionId"]))

    def test_totp_2fa_full_lifecycle_and_require_admin_2fa(self):
        admin = self.add_user(user_id="tfa-admin", email="tfa-admin@example.com", role="admin")
        setup_resp = self.client.post("/auth/me/mfa/setup", headers=self.headers(admin.email))
        self.assertEqual(setup_resp.status_code, 200, setup_resp.text)
        self.assertIn("no-store", setup_resp.headers.get("cache-control", ""))
        setup = setup_resp.json()
        self.assertEqual(len(setup["recoveryCodes"]), 8)
        self.assertIn(setup["secret"], setup["otpauthUri"])

        bad_enable = self.client.post("/auth/me/mfa/enable", headers=self.headers(admin.email), json={"code": "000000"})
        self.assertEqual(bad_enable.status_code, 400)

        code_now, _ = totp.compute_totp(setup["secret"])
        enabled = self.client.post("/auth/me/mfa/enable", headers=self.headers(admin.email), json={"code": code_now})
        self.assertEqual(enabled.status_code, 200, enabled.text)
        fresh_token = enabled.json()["token"]
        self.assertTrue(enabled.json()["user"]["totpEnabled"])

        challenge = self.client.post("/auth/login", json={"email": admin.email, "password": "CorrectPassword123"})
        self.assertEqual(challenge.status_code, 401)
        self.assertEqual(challenge.headers.get("x-mfa-required"), "totp")

        replay = self.client.post(
            "/auth/login",
            json={"email": admin.email, "password": "CorrectPassword123", "totpCode": code_now},
        )
        self.assertEqual(replay.status_code, 401)

        recovery_code = setup["recoveryCodes"][0]
        via_recovery = self.client.post(
            "/auth/login",
            json={"email": admin.email, "password": "CorrectPassword123", "totpCode": recovery_code},
        )
        self.assertEqual(via_recovery.status_code, 200, via_recovery.text)

        reuse_recovery = self.client.post(
            "/auth/login",
            json={"email": admin.email, "password": "CorrectPassword123", "totpCode": recovery_code},
        )
        self.assertEqual(reuse_recovery.status_code, 401)

        next_step_code, _ = totp.compute_totp(setup["secret"], for_time=time.time() + totp.TOTP_PERIOD * 2)
        with patch("backend.totp.time.time", return_value=time.time() + totp.TOTP_PERIOD * 2):
            via_totp = self.client.post(
                "/auth/login",
                json={"email": admin.email, "password": "CorrectPassword123", "totpCode": next_step_code},
            )
            self.assertEqual(via_totp.status_code, 200, via_totp.text)

        disabled = self.client.post(
            "/auth/me/mfa/disable",
            headers={"Authorization": f"Bearer {fresh_token}"},
            json={"password": "CorrectPassword123", "code": setup["recoveryCodes"][1]},
        )
        self.assertEqual(disabled.status_code, 200, disabled.text)
        self.assertFalse(disabled.json()["user"]["totpEnabled"])

        with patch.object(app_config, "REQUIRE_ADMIN_2FA", True):
            self.assertEqual(self.client.get("/admin/stats", headers=self.headers(admin.email)).status_code, 403)
            self.assertEqual(self.client.get("/auth/me/mfa", headers=self.headers(admin.email)).status_code, 200)

    def test_super_admin_only_routes_and_foreign_run_404(self):
        super_admin = self.add_user(user_id="rbac-sa", email="sa@example.com", role="super_admin")
        admin = self.add_user(user_id="rbac-admin", email="admin@example.com", role="admin")
        member = self.add_user(user_id="rbac-user", email="member@example.com")

        run = AgentRun(
            id="run-private-member",
            userId=member.id,
            userEmail=member.email,
            idea="用户机密脚本",
            jimengModel="seedance2.0fast",
            taskType="text2video",
            duration=5,
            style="",
            ratio="16:9",
            status="queued",
            createdAt=time.time(),
            updatedAt=time.time(),
        )
        agent_service.persist_agent_run(run)

        self.assertEqual(self.client.get(f"/agent/runs/{run.id}", headers=self.headers(admin.email)).status_code, 404)
        self.assertEqual(self.client.get(f"/agent/runs/{run.id}", headers=self.headers(member.email)).status_code, 200)
        self.assertEqual(self.client.get(f"/agent/runs/{run.id}", headers=self.headers(super_admin.email)).status_code, 200)

        for path in (
            "/admin/agent/runs",
            "/admin/providers/status",
            "/admin/ark/config",
            "/admin/minimax/config",
            "/admin/studio-agent/config",
            "/admin/studio-agent/gateway",
            "/admin/studio-agent/instructions",
        ):
            self.assertEqual(self.client.get(path, headers=self.headers(admin.email)).status_code, 403, path)
            self.assertEqual(self.client.get(path, headers=self.headers(super_admin.email)).status_code, 200, path)

        status_admin = self.client.get("/admin/agent/status", headers=self.headers(admin.email))
        self.assertEqual(status_admin.status_code, 200)
        self.assertEqual(status_admin.json()["recentRuns"], [])
        status_sa = self.client.get("/admin/agent/status", headers=self.headers(super_admin.email))
        self.assertEqual(status_sa.status_code, 200)
        self.assertEqual(len(status_sa.json()["recentRuns"]), 1)


if __name__ == "__main__":
    unittest.main()

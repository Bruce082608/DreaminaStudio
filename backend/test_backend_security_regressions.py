import base64
import hashlib
import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from fastapi.testclient import TestClient

from backend import app_config, billing as billing_models, deps, email_service, main, recharge_codes
from backend.email_service import EmailDeliveryReceipt


class BackendSecurityRegressionTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.outputs_dir = self.data_dir / "outputs"
        self.outputs_dir.mkdir(parents=True)
        self.original_limiter_window = main.login_failure_limiter.window_seconds
        self.original_limiter_attempts = main.login_failure_limiter.max_attempts
        self.original_registration_window = main.registration_limiter.window_seconds
        self.original_registration_attempts = main.registration_limiter.max_attempts

        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "PRICING_FILE", ""),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(
                app_config,
                "TRANSACTIONS_FILE",
                self.data_dir / "credit_transactions.json",
            ),
            patch.object(app_config, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(app_config, "OUTPUTS_DIR", self.outputs_dir),
            patch.object(
                app_config,
                "NOTIFICATION_SETTINGS_FILE",
                self.data_dir / "notification_settings.json",
            ),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()

        main.reset_login_limiters()
        main.registration_limiter._entries.clear()
        main.redeem_failure_limiter.clear_all()
        main.redeem_attempt_limiter.clear_all()
        main.uploaded_references.clear()
        self.client = TestClient(main.app)

    def tearDown(self):
        main.reset_login_limiters()
        main.login_failure_limiter.window_seconds = self.original_limiter_window
        main.login_failure_limiter.max_attempts = self.original_limiter_attempts
        main.registration_limiter._entries.clear()
        main.registration_limiter.window_seconds = self.original_registration_window
        main.registration_limiter.max_attempts = self.original_registration_attempts
        main.redeem_failure_limiter.clear_all()
        main.redeem_attempt_limiter.clear_all()
        main.uploaded_references.clear()
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def auth_headers(email: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {main.create_auth_token(email)}"}

    def add_user(
        self,
        *,
        user_id: str,
        email: str,
        role: str = "user",
        balance: int = 15,
        password: str = "CorrectPassword123",
    ) -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name="Regression User",
            email=email,
            passwordHash=main.hash_password(password),
            role=role,
            creditBalance=balance,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})
        return user

    def test_revocation_after_admin_authentication_blocks_sensitive_writes(self):
        actor = self.add_user(user_id="stale-root", email="root@example.test", role="super_admin")
        member = self.add_user(user_id="target", email="target@example.test")
        store = main.get_state_store()
        grant = {"amount": 25, "reason": "本地测试补发", "idempotencyKey": "stale-grant"}
        package = {"credits": 100, "priceCny": 4}
        root_headers = self.auth_headers(actor.email)
        self.assertEqual(self.client.put(
            "/admin/recharge-packages/starter_100", headers=root_headers, json=package,
        ).status_code, 200)
        batch = {"packageId": "starter_100", "quantity": 1, **package}
        code = self.client.post("/admin/recharge-codes/batches", headers=root_headers, json=batch).json()["codes"][0]
        pricing = self.client.get("/admin/pricing", headers=root_headers).json()
        before_file = app_config.get_pricing_file_path().read_bytes()
        before_control = self.client.get("/submission-control").json()
        model = "seedance2.0fast"
        listed = self.client.get("/models/availability").json()["enabled"][model]
        previous_check = deps._require_admin_2fa_if_enforced

        def revoke_after_check(user):
            previous_check(user)
            store.update_user_metadata(user.id, increments=["tokenVersion"])

        for method, path, payload in [
            ("POST", "/admin/billing/self-grant", grant),
            ("POST", "/admin/users/target/credits", grant),
            ("PUT", "/admin/users/target/role", {"role": "admin"}),
            ("POST", "/admin/users/target/revoke-sessions", None),
            ("PATCH", f"/admin/models/availability/{model}", {"enabled": not listed}),
            ("PUT", "/admin/agent/config", {"jimengMode": "mock", "jimengModel": model, "jimengRegion": "cn"}),
            ("PUT", "/admin/notification-config", {"qqBotEnabled": False}),
            ("PUT", "/admin/submission-control", {
                "paused": True, "registrationEnabled": False, "rechargeEnabled": False,
            }),
            ("POST", "/admin/notifications", {
                "audience": "user", "recipientUserId": member.id, "title": "测试提醒",
                "message": "请查看任务记录", "idempotencyKey": "stale-notification",
            }),
            ("POST", "/admin/recharge-codes/batches", batch),
            ("POST", "/admin/recharge-codes/revoke", {"code": code}),
            ("PUT", "/admin/pricing", pricing),
            ("PUT", "/admin/pricing/snapshot", {"version": 1, "pricing": pricing}),
            ("PUT", "/admin/recharge-packages/starter_100", {"credits": 150, "priceCny": 6}),
            ("PATCH", "/admin/recharge-packages/starter_100/enabled", {"enabled": False}),
        ]:
            with self.subTest(path=path):
                current = store.get_user(user_id=actor.id)
                token = main.create_auth_token(actor.email, current.get("tokenVersion", 0))
                with patch.object(deps, "_require_admin_2fa_if_enforced", side_effect=revoke_after_check):
                    response = self.client.request(method, path, headers={"Authorization": f"Bearer {token}"}, json=payload)
                self.assertEqual(response.status_code, 401)
        self.assertEqual(store.get_user(user_id=actor.id)["creditBalance"], actor.creditBalance)
        after = store.get_user(user_id=member.id)
        self.assertEqual((after["creditBalance"], after["role"], after.get("tokenVersion", 0)), (15, "user", 0))
        self.assertEqual(store.list_credit_transactions(), [])
        self.assertEqual(self.client.get("/submission-control").json(), before_control)
        self.assertEqual(self.client.get("/models/availability").json()["enabled"][model], listed)
        self.assertFalse(app_config.SETTINGS_FILE.exists())
        self.assertFalse(app_config.NOTIFICATION_SETTINGS_FILE.exists())
        self.assertEqual(self.client.get("/notifications", headers=self.auth_headers(member.email)).json(), [])
        self.assertEqual(len(recharge_codes.list_recharge_code_batches()), 1)
        self.assertEqual(app_config.get_pricing_file_path().read_bytes(), before_file)
        response = self.client.post("/billing/redeem", headers=self.auth_headers(member.email), json={"code": code})
        self.assertEqual(response.status_code, 200, response.text)

    def test_notification_config_waits_for_validation_before_final_permission_check(self):
        actor = self.add_user(user_id="notice-admin", email="notice-admin@example.test", role="admin")
        store = main.get_state_store()
        path = "/admin/notification-config"
        headers = self.auth_headers(actor.email)
        saved = self.client.put(path, headers=headers, json={"qqBotEnabled": False})
        self.assertEqual(saved.status_code, 200, saved.text)
        before = app_config.NOTIFICATION_SETTINGS_FILE.read_bytes()

        async def rotate_during_validation(settings, *, force_refresh):
            self.assertTrue(force_refresh)
            store.update_user_metadata(actor.id, increments=["tokenVersion"])
            return "mock-result"

        with patch("backend.routes.admin_routes.get_qq_bot_access_token", side_effect=rotate_during_validation):
            response = self.client.put(path, headers=headers, json={
                "qqBotEnabled": True, "qqBotAppId": "local-fixture",
                "qqBotClientSecret": "unused-fixture", "qqBotGroupOpenId": "local-only",
            })
        self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual(app_config.NOTIFICATION_SETTINGS_FILE.read_bytes(), before)

    def test_redeem_after_session_rotation_leaves_the_code_unused(self):
        actor = self.add_user(user_id="issuer", email="issuer@example.test", role="super_admin")
        buyer = self.add_user(user_id="buyer", email="buyer@example.test")
        store = main.get_state_store()
        admin_headers = self.auth_headers(actor.email)
        package = {"credits": 100, "priceCny": 4}
        self.client.put("/admin/recharge-packages/starter_100", headers=admin_headers, json=package)
        batch = {"packageId": "starter_100", "quantity": 1, **package}
        code = self.client.post("/admin/recharge-codes/batches", headers=admin_headers, json=batch).json()["codes"][0]
        redeem = recharge_codes.redeem_recharge_code

        def rotated(payload, user):
            store.update_user_metadata(user.id, increments=["tokenVersion"])
            return redeem(payload, user)

        with patch.object(recharge_codes, "redeem_recharge_code", side_effect=rotated):
            response = self.client.post("/billing/redeem", headers=self.auth_headers(buyer.email), json={"code": code})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(store.get_user(user_id=buyer.id)["creditBalance"], buyer.creditBalance)
        self.assertEqual(store.list_credit_transactions(user_id=buyer.id), [])
        token = main.create_auth_token(buyer.email, 1)
        response = self.client.post("/billing/redeem", headers={"Authorization": f"Bearer {token}"}, json={"code": code})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(store.get_user(user_id=buyer.id)["creditBalance"], buyer.creditBalance + 100)

    def test_admin_funding_pages_filter_before_limiting_results(self):
        admin = self.add_user(user_id="ledger-admin", email="operator@example.org", role="admin")
        member = self.add_user(user_id="member", email="creator@example.org")
        store = main.get_state_store()
        for key, kind in enumerate(("recharge", "admin_grant", "debit", "refund")):
            store.append_credit_transaction({
                "id": f"tx-{key}", "userId": member.id, "userEmail": member.email, "description": "测试流水",
                "amount": 1, "balanceAfter": 1, "type": kind, "createdAt": 200.0,
            })
        path = "/admin/credit-transactions?funding_only=true&limit=1"
        headers = self.auth_headers(admin.email)
        self.assertEqual(self.client.get(path, headers=headers).json()[0]["type"], "admin_grant")
        self.assertEqual(self.client.get(path + "&before=tx-1", headers=headers).json()[0]["type"], "recharge")
        self.assertEqual(self.client.get(path, headers=self.auth_headers(member.email)).status_code, 403)

    def test_ledger_pages_are_stable_across_new_entries_and_scoped_to_the_owner(self):
        member = self.add_user(user_id="ledger-owner", email="owner@example.org")
        other = self.add_user(user_id="ledger-other", email="other@example.org")
        store = main.get_state_store()

        def post_row(user, key):
            store.append_credit_transaction({
                "id": key, "userId": user.id, "userEmail": user.email, "description": "测试流水",
                "amount": 1, "balanceAfter": 1, "type": "bonus", "createdAt": 200.0,
            })

        for number in range(41):
            post_row(member, f"tx-{number}")
        post_row(other, "private")
        headers = self.auth_headers(member.email)
        first = self.client.get("/billing/me", headers=headers).json()
        self.assertTrue(first["hasMoreTransactions"])
        self.assertEqual(len(first["transactions"]), 20)
        ids = [row["id"] for row in first["transactions"]]
        post_row(member, "arrived-later")
        for has_more in (True, False):
            response = self.client.get("/billing/transactions", params={"before": ids[-1]}, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            page = response.json()
            ids.extend(row["id"] for row in page["transactions"])
            self.assertEqual(page["hasMoreTransactions"], has_more)
        self.assertEqual(ids, [f"tx-{number}" for number in reversed(range(41))])
        foreign = self.client.get("/billing/transactions?before=private", headers=headers)
        self.assertEqual(foreign.json(), {"transactions": [], "hasMoreTransactions": False})
        self.assertEqual(self.client.get("/billing/transactions").status_code, 401)

    def test_recharge_codes_credit_once_and_keep_issued_package_values(self):
        admin = self.add_user(user_id="code-admin", email="code-admin@example.com", role="super_admin")
        buyer = self.add_user(user_id="code-buyer", email="code-buyer@example.com")
        other = self.add_user(user_id="code-other", email="code-other@example.com")
        admin_headers = self.auth_headers(admin.email)
        buyer_headers = self.auth_headers(buyer.email)
        other_headers = self.auth_headers(other.email)
        batches_path = "/admin/recharge-codes/batches"
        product_url = "https://wzyp.cn/item/example"
        products = json.dumps({"starter_100": {"credits": 100, "priceCny": 4, "url": product_url}})
        payload = {"packageId": "starter_100", "quantity": 2, "credits": 100, "priceCny": 4}
        price_path = "/admin/recharge-packages/starter_100"
        self.assertEqual(self.client.put(price_path, headers=admin_headers, json={"credits": 100, "priceCny": 4}).status_code, 200)

        with patch.object(app_config, "ENABLE_REDEEM_RECHARGE", True), patch.object(app_config, "LDXP_PRODUCTS", products):
            billing = self.client.get("/billing/me", headers=buyer_headers).json()
            self.assertTrue(billing["redeemRechargeEnabled"])
            self.assertFalse(billing["workspacePetAwake"])
            self.assertEqual(billing["rechargeProductUrls"], {"starter_100": product_url})
            # The retired manual review endpoint no longer exists.
            legacy = self.client.post("/billing/recharge", headers=buyer_headers, json={"packageId": "starter_100"})
            self.assertEqual(legacy.status_code, 404)
            self.assertEqual(self.client.post(batches_path, headers=buyer_headers, json=payload).status_code, 403)
            trial = self.client.post(batches_path, headers=admin_headers, json={**payload, "packageId": "first_trial_50"})
            self.assertEqual(trial.status_code, 400)

            issued = self.client.post(batches_path, headers=admin_headers, json=payload)
            self.assertEqual(issued.status_code, 201, issued.text)
            self.assertEqual(issued.headers["cache-control"], "no-store")
            code, refundable_code = issued.json()["codes"]
            with main.get_state_store().connection() as connection:
                stored_digests = {row[0] for row in connection.execute("SELECT code_digest FROM recharge_codes")}
            self.assertIn(hashlib.sha256(code.encode("ascii")).hexdigest(), stored_digests)

            self.assertEqual(self.client.put(price_path, headers=admin_headers, json={"credits": 120, "priceCny": 5}).status_code, 200)
            self.assertEqual(self.client.post(batches_path, headers=admin_headers, json=payload).status_code, 409)
            new_billing = self.client.get("/billing/me", headers=buyer_headers).json()
            self.assertEqual(new_billing["rechargeProductUrls"], {})
            paused = self.client.put("/admin/submission-control", headers=admin_headers, json={"rechargeEnabled": False})
            self.assertEqual(paused.status_code, 200, paused.text)

            def redeem():
                return self.client.post("/billing/redeem", headers=buyer_headers, json={"code": f" {code.lower()} "})

            with ThreadPoolExecutor(max_workers=2) as executor:
                submissions = [executor.submit(redeem), executor.submit(redeem)]
                results = [submission.result() for submission in submissions]
            self.assertEqual([result.status_code for result in results], [200, 200])
            redemptions = [result.json() for result in results]
            self.assertEqual({item["alreadyRedeemed"] for item in redemptions}, {True, False})
            self.assertEqual(redemptions[0]["transaction"], redemptions[1]["transaction"])
            self.assertEqual(redemptions[0]["transaction"]["amount"], 100)
            self.assertEqual(redemptions[0]["transaction"]["priceCny"], 4)
            self.assertEqual(redemptions[0]["billing"]["balance"], 115)
            self.assertTrue(all(item["billing"]["workspacePetAwake"] for item in redemptions))
            self.assertEqual(len(redemptions[0]["billing"]["transactions"]), 1)
            self.assertEqual(self.client.post("/billing/redeem", headers=other_headers, json={"code": code}).status_code, 409)

            lookup = self.client.post("/admin/recharge-codes/lookup", headers=admin_headers, json={"code": code})
            self.assertEqual(lookup.json()["redeemedBy"], buyer.id)
            self.assertEqual(self.client.post("/admin/recharge-codes/revoke", headers=admin_headers, json={"code": code}).status_code, 409)
            revoked = self.client.post("/admin/recharge-codes/revoke", headers=admin_headers, json={"code": refundable_code})
            self.assertEqual(revoked.status_code, 200)
            self.assertEqual(self.client.post("/billing/redeem", headers=buyer_headers, json={"code": refundable_code}).status_code, 409)
            batch = self.client.get(batches_path, headers=admin_headers).json()[0]
            self.assertEqual((batch["quantity"], batch["redeemed"], batch["revoked"]), (2, 1, 1))
            self.assertNotIn(code, json.dumps(batch))

    def test_retired_trial_only_recovers_previously_assigned_checkout(self):
        admin = self.add_user(user_id="trial-admin", email="trial-admin@example.com", role="super_admin")
        alice = self.add_user(user_id="trial-alice", email="trial-alice@example.com")
        bob = self.add_user(user_id="trial-bob", email="trial-bob@example.com")
        alice_headers = self.auth_headers(alice.email)
        bob_headers = self.auth_headers(bob.email)
        checkout_path = "/billing/first-trial/checkout"
        legacy = billing_models.LEGACY_FIRST_TRIAL_PACKAGE.model_copy(update={"priceCny": 1})
        with main.get_state_store().transaction() as connection:
            _, [(assigned_id, code), (unassigned_id, unassigned_code)] = recharge_codes._issue_codes(
                connection, legacy, 2, admin,
            )
            connection.executemany(
                """INSERT INTO first_trial_checkout_slots
                   (code_id, product_url, purchase_pass, active_at, user_id, assigned_at)
                   VALUES (?, ?, ?, 1, ?, ?)""",
                [(assigned_id, "https://wzyp.cn/item/one", "once-one", alice.id, 1),
                 (unassigned_id, "https://wzyp.cn/item/two", "once-two", None, None)],
            )

        products = json.dumps({"starter_50": {"credits": 50, "priceCny": 2.5, "url": "https://wzyp.cn/item/regular"}})
        with patch.object(app_config, "ENABLE_REDEEM_RECHARGE", True), patch.object(app_config, "LDXP_PRODUCTS", products):
            overview = self.client.get("/billing/me", headers=alice_headers)
            self.assertTrue(overview.json()["firstTrialCheckoutAvailable"])
            self.assertNotIn("once-one", overview.text)
            self.assertNotIn("first_trial_50", {item["id"] for item in overview.json()["packages"]})
            self.assertFalse(self.client.get("/billing/me", headers=bob_headers).json()["firstTrialCheckoutAvailable"])
            self.assertEqual(self.client.post(checkout_path, headers=bob_headers).status_code, 409)
            checkout = self.client.post(checkout_path, headers=alice_headers)
            self.assertEqual(checkout.headers["cache-control"], "no-store")
            self.assertEqual(checkout.json(), {"productUrl": "https://wzyp.cn/item/one", "purchasePass": "once-one",
                                               "credits": 50, "priceFen": 100})
            for unavailable_code in (code, unassigned_code):
                self.assertEqual(self.client.post("/billing/redeem", headers=bob_headers,
                                                 json={"code": unavailable_code}).status_code, 409)
            for already_redeemed in (False, True):
                redeemed = self.client.post("/billing/redeem", headers=alice_headers, json={"code": code})
                self.assertEqual(redeemed.status_code, 200, redeemed.text)
                self.assertEqual(redeemed.json()["alreadyRedeemed"], already_redeemed)
                self.assertEqual(redeemed.json()["billing"]["balance"], 65)
                self.assertFalse(redeemed.json()["billing"]["firstTrialCheckoutAvailable"])
            self.assertEqual(self.client.post(checkout_path, headers=alice_headers).status_code, 409)

            issued = self.client.post("/admin/recharge-codes/batches", headers=self.auth_headers(admin.email),
                                      json={"packageId": "starter_50", "quantity": 2, "credits": 50, "priceCny": 2.5})
            self.assertEqual(issued.status_code, 201, issued.text)
            for regular_code in issued.json()["codes"]:
                redeemed = self.client.post("/billing/redeem", headers=alice_headers, json={"code": regular_code})
                self.assertEqual(redeemed.status_code, 200, redeemed.text)
                self.assertEqual(redeemed.json()["transaction"]["priceCny"], 2.5)
                self.assertFalse(redeemed.json()["alreadyRedeemed"])
            self.assertEqual(redeemed.json()["billing"]["balance"], 165)
            self.assertEqual(redeemed.json()["billing"]["rechargeProductUrls"], {"starter_50": "https://wzyp.cn/item/regular"})

    def test_uploaded_reference_can_only_be_read_by_its_owner(self):
        owner = self.add_user(
            user_id="reference-owner",
            email="reference-owner@example.com",
        )
        other_user = self.add_user(
            user_id="reference-other",
            email="reference-other@example.com",
        )
        image_id = "ref-owner-image"
        image_bytes = b"\x89PNG\r\n\x1a\nprivate-reference"
        image_path = self.data_dir / "uploads" / owner.id / f"{image_id}.png"
        image_path.parent.mkdir(parents=True)
        image_path.write_bytes(image_bytes)
        main.uploaded_references[image_id] = main.UploadedReference(
            id=image_id,
            userId=owner.id,
            name="reference.png",
            path=str(image_path),
        )

        unauthenticated = self.client.get(f"/agent/uploads/{image_id}")
        forbidden = self.client.get(
            f"/agent/uploads/{image_id}",
            headers=self.auth_headers(other_user.email),
        )
        downloaded = self.client.get(
            f"/agent/uploads/{image_id}",
            headers=self.auth_headers(owner.email),
        )

        self.assertEqual(unauthenticated.status_code, 401)
        self.assertEqual(forbidden.status_code, 404)
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        self.assertEqual(downloaded.content, image_bytes)
        self.assertEqual(downloaded.headers["content-type"], "image/png")
        self.assertEqual(downloaded.headers["x-content-type-options"], "nosniff")

    def test_reference_upload_uses_detected_type_when_browser_mime_is_wrong(self):
        owner = self.add_user(
            user_id="reference-mime-owner",
            email="reference-mime-owner@example.com",
        )
        image_bytes = b"\x89PNG\r\n\x1a\nvalid-reference"

        uploaded = self.client.post(
            "/agent/uploads",
            headers=self.auth_headers(owner.email),
            files={"image": ("qq-export.jpg", image_bytes, "image/jpeg")},
        )

        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        image_id = uploaded.json()["id"]
        reference = main.uploaded_references[image_id]
        stored_path = Path(reference.path)
        self.assertEqual(stored_path.suffix, ".png")
        self.assertEqual(reference.name, "qq-export.png")
        self.assertEqual(stored_path.read_bytes(), image_bytes)

        downloaded = self.client.get(
            f"/agent/uploads/{image_id}",
            headers=self.auth_headers(owner.email),
        )
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        self.assertEqual(downloaded.headers["content-type"], "image/png")

    def test_reference_upload_still_rejects_non_image_content(self):
        owner = self.add_user(
            user_id="reference-invalid-owner",
            email="reference-invalid-owner@example.com",
        )

        uploaded = self.client.post(
            "/agent/uploads",
            headers=self.auth_headers(owner.email),
            files={"image": ("fake.png", b"not-an-image", "image/png")},
        )

        self.assertEqual(uploaded.status_code, 400, uploaded.text)
        self.assertIn("参考素材必须是有效的图片", uploaded.json()["detail"])
        self.assertEqual(main.uploaded_references, {})

    def test_reference_upload_accepts_video_and_audio_by_magic_bytes(self):
        owner = self.add_user(
            user_id="reference-media-owner",
            email="reference-media-owner@example.com",
        )
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 24
        mp3_bytes = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 24

        video_upload = self.client.post(
            "/agent/uploads",
            headers=self.auth_headers(owner.email),
            files={"image": ("clip.bin", mp4_bytes, "application/octet-stream")},
        )
        audio_upload = self.client.post(
            "/agent/uploads",
            headers=self.auth_headers(owner.email),
            files={"image": ("voice.bin", mp3_bytes, "application/octet-stream")},
        )

        self.assertEqual(video_upload.status_code, 200, video_upload.text)
        self.assertEqual(video_upload.json()["mediaType"], "video")
        self.assertEqual(audio_upload.status_code, 200, audio_upload.text)
        self.assertEqual(audio_upload.json()["mediaType"], "audio")
        video_reference = main.uploaded_references[video_upload.json()["id"]]
        audio_reference = main.uploaded_references[audio_upload.json()["id"]]
        self.assertEqual(Path(video_reference.path).suffix, ".mp4")
        self.assertEqual(video_reference.mediaType, "video")
        self.assertEqual(Path(audio_reference.path).suffix, ".mp3")
        self.assertEqual(audio_reference.mediaType, "audio")

        downloaded = self.client.get(
            f"/agent/uploads/{video_upload.json()['id']}",
            headers=self.auth_headers(owner.email),
        )
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        self.assertEqual(downloaded.headers["content-type"], "video/mp4")

    def test_admin_can_pause_registration_and_recharge_entrance(self):
        admin = self.add_user(
            user_id="admin-site-controls",
            email="admin-site-controls@example.com",
            role="admin",
        )
        user = self.add_user(
            user_id="user-site-controls",
            email="user-site-controls@example.com",
            balance=100,
        )
        admin_headers = self.auth_headers(admin.email)
        user_headers = self.auth_headers(user.email)

        with patch.object(app_config, "ALLOW_PUBLIC_REGISTRATION", True):
            disabled = self.client.put(
                "/admin/submission-control",
                headers=admin_headers,
                json={
                    "registrationEnabled": False,
                    "rechargeEnabled": False,
                },
            )
            self.assertEqual(disabled.status_code, 200, disabled.text)
            self.assertFalse(disabled.json()["registrationEnabled"])
            self.assertFalse(disabled.json()["rechargeEnabled"])

            public_control = self.client.get("/submission-control")
            self.assertEqual(public_control.status_code, 200, public_control.text)
            self.assertFalse(public_control.json()["registrationEnabled"])
            self.assertFalse(public_control.json()["rechargeEnabled"])

            registration_code = self.client.post(
                "/auth/register/code",
                json={"email": "new-user@example.com"},
            )
            self.assertEqual(registration_code.status_code, 503, registration_code.text)
            self.assertEqual(
                registration_code.json()["detail"],
                main.REGISTRATION_CLOSED_MESSAGE,
            )

            forbidden = self.client.put(
                "/admin/submission-control",
                headers=user_headers,
                json={"registrationEnabled": True},
            )
            self.assertEqual(forbidden.status_code, 403, forbidden.text)

            restored = self.client.put(
                "/admin/submission-control",
                headers=admin_headers,
                json={
                    "registrationEnabled": True,
                    "rechargeEnabled": True,
                },
            )
            self.assertEqual(restored.status_code, 200, restored.text)
            self.assertTrue(restored.json()["registrationEnabled"])
            self.assertTrue(restored.json()["rechargeEnabled"])

    def test_admin_self_grant_is_super_admin_only_audited_and_idempotent(self):
        super_admin = self.add_user(
            user_id="super-admin-self-grant",
            email="super-admin-grant@example.com",
            role="super_admin",
            balance=10,
        )
        regular_admin = self.add_user(
            user_id="regular-admin-no-self-grant",
            email="regular-admin-grant@example.com",
            role="admin",
            balance=10,
        )
        user = self.add_user(
            user_id="user-cannot-grant",
            email="user-grant@example.com",
            balance=15,
        )
        payload = {
            "amount": 250,
            "reason": "运营测试补充",
            "idempotencyKey": "grant-test-001",
        }

        denied = self.client.post(
            "/admin/billing/self-grant",
            json=payload,
            headers=self.auth_headers(user.email),
        )
        denied_regular_admin = self.client.post(
            "/admin/billing/self-grant",
            json=payload,
            headers=self.auth_headers(regular_admin.email),
        )
        granted = self.client.post(
            "/admin/billing/self-grant",
            json=payload,
            headers=self.auth_headers(super_admin.email),
        )
        repeated = self.client.post(
            "/admin/billing/self-grant",
            json=payload,
            headers=self.auth_headers(super_admin.email),
        )
        conflict = self.client.post(
            "/admin/billing/self-grant",
            json={**payload, "amount": payload["amount"] + 1},
            headers=self.auth_headers(super_admin.email),
        )
        self.assertEqual(conflict.status_code, 409)
        second_grant = self.client.post(
            "/admin/billing/self-grant",
            json={**payload, "amount": 5, "idempotencyKey": "grant-test-002"},
            headers=self.auth_headers(super_admin.email),
        )
        records = self.client.get(
            "/admin/credit-transactions",
            params={"transaction_type": "admin_grant"},
            headers=self.auth_headers(regular_admin.email),
        )
        records_denied = self.client.get(
            "/admin/credit-transactions",
            headers=self.auth_headers(user.email),
        )

        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(denied_regular_admin.status_code, 403, denied_regular_admin.text)
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(second_grant.status_code, 200, second_grant.text)
        self.assertEqual(records.status_code, 200, records.text)
        self.assertEqual(records_denied.status_code, 403, records_denied.text)
        self.assertEqual(granted.json()["billing"]["balance"], 260)
        self.assertEqual(repeated.json()["billing"]["balance"], 260)
        self.assertEqual(second_grant.json()["billing"]["balance"], 265)
        self.assertEqual(granted.json()["transaction"]["type"], "admin_grant")
        self.assertEqual(len(records.json()), 2)
        self.assertEqual(
            main.get_state_store().get_user(user_id=user.id)["creditBalance"],
            15,
        )
        self.assertEqual(
            main.get_state_store().get_user(user_id=regular_admin.id)["creditBalance"],
            10,
        )
        stored_admin = main.get_state_store().get_user(user_id=super_admin.id)
        self.assertEqual(stored_admin["creditBalance"], 265)
        self.assertEqual(stored_admin["rechargeCount"], 0)
        self.assertEqual(stored_admin["lifetimeRechargeCny"], 0)

    def test_admin_can_grant_audited_credits_to_a_selected_user(self):
        admin = self.add_user(
            user_id="admin-user-grant",
            email="operator@example.com",
            role="admin",
            balance=20,
        )
        target = self.add_user(
            user_id="selected-user-grant",
            email="selected@example.com",
            balance=15,
        )
        ordinary_user = self.add_user(
            user_id="ordinary-user-grant",
            email="ordinary@example.com",
            balance=5,
        )
        payload = {
            "amount": 120,
            "reason": "活动补发积分",
            "idempotencyKey": "selected-user-grant-001",
        }
        path = f"/admin/users/{target.id}/credits"

        denied = self.client.post(
            path,
            json=payload,
            headers=self.auth_headers(ordinary_user.email),
        )
        granted = self.client.post(
            path,
            json=payload,
            headers=self.auth_headers(admin.email),
        )
        repeated = self.client.post(
            path,
            json=payload,
            headers=self.auth_headers(admin.email),
        )
        missing = self.client.post(
            "/admin/users/missing-user/credits",
            json={**payload, "idempotencyKey": "selected-user-grant-002"},
            headers=self.auth_headers(admin.email),
        )

        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(granted.json()["user"]["creditBalance"], 135)
        self.assertEqual(repeated.json()["user"]["creditBalance"], 135)
        self.assertEqual(granted.json()["transaction"]["amount"], 120)
        self.assertEqual(granted.json()["transaction"]["type"], "admin_grant")
        self.assertIn("operator@example.com", granted.json()["transaction"]["description"])
        user_ledger = self.client.get("/billing/me", headers=self.auth_headers(target.email))
        self.assertNotIn("operator@example.com", user_ledger.json()["transactions"][0]["description"])
        self.assertIn(payload["reason"], user_ledger.json()["transactions"][0]["description"])
        self.assertEqual(
            main.get_state_store().get_user(user_id=target.id)["creditBalance"],
            135,
        )
        self.assertEqual(
            main.get_state_store().get_user(user_id=admin.id)["creditBalance"],
            20,
        )
        stored_target = main.get_state_store().get_user(user_id=target.id)
        self.assertEqual(stored_target["rechargeCount"], 0)
        self.assertEqual(stored_target["lifetimeRechargeCny"], 0)
        billing = self.client.get("/billing/me", headers=self.auth_headers(target.email)).json()
        self.assertFalse(billing["workspacePetAwake"])

        # Ordinary admin must not bypass self-grant restrictions via the user list.
        self_via_user_list = self.client.post(
            f"/admin/users/{admin.id}/credits",
            json={**payload, "idempotencyKey": "admin-self-bypass-001"},
            headers=self.auth_headers(admin.email),
        )
        self.assertEqual(self_via_user_list.status_code, 403, self_via_user_list.text)
        self.assertEqual(
            main.get_state_store().get_user(user_id=admin.id)["creditBalance"],
            20,
        )

    def test_super_admin_role_management_and_uniqueness_invariants(self):
        super_admin = self.add_user(
            user_id="sole-super-admin",
            email="admin@dreamina.local",
            role="admin",
            balance=100,
        )
        stray_super = self.add_user(
            user_id="stray-super-admin",
            email="stray@example.com",
            role="super_admin",
            balance=50,
        )
        member = self.add_user(
            user_id="promotable-member",
            email="member-role@example.com",
            role="user",
            balance=30,
        )

        # Startup migration promotes DEFAULT_ADMIN_EMAIL to sole super_admin and demotes strays.
        main.billing_service.ensure_default_admin()
        store = main.get_state_store()
        self.assertEqual(store.get_user(user_id=super_admin.id)["role"], "super_admin")
        self.assertEqual(store.get_user(user_id=stray_super.id)["role"], "admin")

        # Ordinary admin and regular user cannot promote or demote anyone.
        for caller_email in (member.email, stray_super.email):
            denied_role = self.client.put(
                f"/admin/users/{member.id}/role",
                json={"role": "admin"},
                headers=self.auth_headers(caller_email),
            )
            self.assertEqual(denied_role.status_code, 403, denied_role.text)

        # Super admin promotes member -> admin.
        promoted = self.client.put(
            f"/admin/users/{member.id}/role",
            json={"role": "admin"},
            headers=self.auth_headers(super_admin.email),
        )
        self.assertEqual(promoted.status_code, 200, promoted.text)
        self.assertEqual(promoted.json()["user"]["role"], "admin")
        self.assertEqual(store.get_user(user_id=member.id)["role"], "admin")

        # Nobody can assign 'super_admin' via API or demote the sole super_admin.
        cannot_assign_super = self.client.put(
            f"/admin/users/{member.id}/role",
            json={"role": "super_admin"},
            headers=self.auth_headers(super_admin.email),
        )
        self.assertEqual(cannot_assign_super.status_code, 422, cannot_assign_super.text)
        cannot_demote_self = self.client.put(
            f"/admin/users/{super_admin.id}/role",
            json={"role": "admin"},
            headers=self.auth_headers(super_admin.email),
        )
        self.assertEqual(cannot_demote_self.status_code, 403, cannot_demote_self.text)

        # Ordinary admin cannot revoke super_admin sessions.
        revoke_super = self.client.post(
            f"/admin/users/{super_admin.id}/revoke-sessions",
            headers=self.auth_headers(member.email),
        )
        self.assertEqual(revoke_super.status_code, 403, revoke_super.text)

        # Super admin can demote admin -> user, immediately revoking console access.
        demoted = self.client.put(
            f"/admin/users/{member.id}/role",
            json={"role": "user"},
            headers=self.auth_headers(super_admin.email),
        )
        self.assertEqual(demoted.status_code, 200, demoted.text)
        self.assertEqual(demoted.json()["user"]["role"], "user")
        stats_after_demote = self.client.get(
            "/admin/stats",
            headers=self.auth_headers(member.email),
        )
        self.assertEqual(stats_after_demote.status_code, 403, stats_after_demote.text)

    def test_admin_can_send_targeted_and_broadcast_notifications(self):
        admin = self.add_user(
            user_id="notification-admin",
            email="notification-admin@example.com",
            role="admin",
        )
        target = self.add_user(
            user_id="notification-target",
            email="notification-target@example.com",
        )
        ordinary_user = self.add_user(
            user_id="notification-ordinary",
            email="notification-ordinary@example.com",
        )
        targeted_payload = {
            "audience": "user",
            "recipientUserId": target.id,
            "title": "任务处理提醒",
            "message": "你的任务已经恢复，可以继续创作。",
            "idempotencyKey": "targeted-notification-001",
        }

        denied = self.client.post(
            "/admin/notifications",
            json=targeted_payload,
            headers=self.auth_headers(ordinary_user.email),
        )
        sent = self.client.post(
            "/admin/notifications",
            json=targeted_payload,
            headers=self.auth_headers(admin.email),
        )
        repeated = self.client.post(
            "/admin/notifications",
            json=targeted_payload,
            headers=self.auth_headers(admin.email),
        )
        missing = self.client.post(
            "/admin/notifications",
            json={
                **targeted_payload,
                "recipientUserId": "missing-user",
                "idempotencyKey": "targeted-notification-002",
            },
            headers=self.auth_headers(admin.email),
        )
        invalid = self.client.post(
            "/admin/notifications",
            json={
                **targeted_payload,
                "recipientUserId": None,
                "idempotencyKey": "targeted-notification-003",
            },
            headers=self.auth_headers(admin.email),
        )

        targeted_notifications = self.client.get(
            "/notifications",
            headers=self.auth_headers(target.email),
        )
        changed_count = self.client.post(
            "/admin/notifications",
            json={"audience": "all", "expectedRecipientCount": 1000, "title": "范围已变化",
                  "message": "该内容不应送达", "idempotencyKey": "broadcast-count-changed"},
            headers=self.auth_headers(admin.email),
        )
        self.assertEqual(changed_count.status_code, 409)
        broadcast = self.client.post(
            "/admin/notifications",
            json={
                "audience": "all",
                "title": "全站服务公告",
                "message": "今晚将进行短时维护，请提前保存创作内容。",
                "idempotencyKey": "broadcast-notification-001",
            },
            headers=self.auth_headers(admin.email),
        )
        target_after_broadcast = self.client.get(
            "/notifications",
            headers=self.auth_headers(target.email),
        )
        ordinary_after_broadcast = self.client.get(
            "/notifications",
            headers=self.auth_headers(ordinary_user.email),
        )
        admin_after_broadcast = self.client.get(
            "/notifications",
            headers=self.auth_headers(admin.email),
        )

        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(sent.status_code, 200, sent.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertEqual(sent.json()["audience"], "user")
        self.assertEqual(sent.json()["recipientUserId"], target.id)
        self.assertEqual(sent.json()["notifiedUsers"], 1)
        self.assertEqual(repeated.json()["batchId"], sent.json()["batchId"])
        self.assertEqual(len(targeted_notifications.json()), 1)
        self.assertEqual(targeted_notifications.json()[0]["type"], "admin_message")
        self.assertEqual(targeted_notifications.json()[0]["title"], targeted_payload["title"])
        self.assertEqual(targeted_notifications.json()[0]["message"], targeted_payload["message"])
        self.assertEqual(broadcast.status_code, 200, broadcast.text)
        self.assertEqual(broadcast.json()["audience"], "all")
        self.assertEqual(broadcast.json()["notifiedUsers"], 3)
        self.assertEqual(len(target_after_broadcast.json()), 2)
        self.assertEqual(len(ordinary_after_broadcast.json()), 1)
        self.assertEqual(len(admin_after_broadcast.json()), 1)
        self.assertEqual(ordinary_after_broadcast.json()[0]["title"], "全站服务公告")

    def test_banner_delivery_and_dismissal_are_persistent_per_recipient(self):
        admin = self.add_user(user_id="banner-admin", email="banner-admin@example.com", role="admin")
        member = self.add_user(user_id="banner-member", email="banner-member@example.com")
        admin_headers = self.auth_headers(admin.email)
        member_headers = self.auth_headers(member.email)
        payload = {
            "presentation": "banner",
            "audience": "all",
            "title": "维护公告",
            "message": "请提前保存创作内容。",
            "actionLabel": "查看详情",
            "actionPath": "#/create",
            "bannerColor": "#8b3589",
            "idempotencyKey": "banner-maintenance",
        }

        for invalid in (
            {"actionPath": "javascript:alert(1)"}, {"actionLabel": None}, {"message": "长" * 161},
            {"bannerColor": "red"}, {"bannerColor": "#abc"},
            {"presentation": "message", "actionLabel": None, "actionPath": None},
        ):
            response = self.client.post("/admin/notifications", json={**payload, **invalid}, headers=admin_headers)
            self.assertEqual(response.status_code, 422, response.text)

        sent = self.client.post("/admin/notifications", json=payload, headers=admin_headers)
        self.assertEqual(sent.status_code, 200, sent.text)
        self.assertEqual(sent.json()["notifiedUsers"], 2)
        banner = self.client.get("/notifications/banner", headers=member_headers).json()
        self.assertEqual((banner["title"], banner["actionLabel"], banner["actionPath"]),
                         ("维护公告", "查看详情", "#/create"))
        self.assertEqual(banner["bannerColor"], "#8b3589")
        self.assertEqual(self.client.get("/notifications", headers=member_headers).json(), [])
        self.assertEqual(self.client.post("/notifications/read-all", headers=member_headers).json(), {"updated": 0})
        self.assertEqual(self.client.get("/notifications/banner", headers=member_headers).json()["id"], banner["id"])

        next_payload = {**payload, "audience": "user", "recipientUserId": member.id,
                        "title": "恢复公告", "idempotencyKey": "banner-restored"}
        next_payload.pop("bannerColor")
        next_sent = self.client.post("/admin/notifications", json=next_payload, headers=admin_headers)
        self.assertEqual(next_sent.status_code, 200, next_sent.text)
        self.assertEqual(self.client.get("/notifications/banner", headers=member_headers).json()["id"], banner["id"])

        dismissal = f"/notifications/banner/{banner['id']}/dismiss"
        self.assertEqual(self.client.post(dismissal, headers=admin_headers).status_code, 404)
        self.assertEqual(self.client.post(dismissal, headers=member_headers).status_code, 204)
        self.assertEqual(self.client.post(dismissal, headers=member_headers).status_code, 204)
        resent = self.client.post("/admin/notifications", json=payload, headers=admin_headers)
        self.assertEqual(resent.json()["batchId"], sent.json()["batchId"])
        app_config._state_store_cache = None
        fresh_headers = self.auth_headers(member.email)
        next_banner = self.client.get("/notifications/banner", headers=fresh_headers).json()
        self.assertEqual(next_banner["title"], "恢复公告")
        self.assertIsNone(next_banner["bannerColor"])
        self.assertEqual(self.client.post(f"/notifications/banner/{next_banner['id']}/dismiss", headers=fresh_headers).status_code, 204)
        self.assertIsNone(self.client.get("/notifications/banner", headers=fresh_headers).json())
        self.assertEqual(self.client.get("/notifications/banner", headers=admin_headers).json()["title"], "维护公告")

        history_path = "/admin/notifications/banners"
        self.assertEqual(self.client.get(history_path, headers=member_headers).status_code, 403)
        latest = self.client.get(history_path, params={"limit": 1}, headers=admin_headers).json()
        self.assertTrue(latest["hasMore"])
        self.assertEqual(len(latest["items"]), 1)
        targeted = latest["items"][0]
        self.assertEqual(targeted["batchId"], next_sent.json()["batchId"])
        self.assertEqual(targeted["recipientUserId"], member.id)
        self.assertEqual((targeted["notifiedUsers"], targeted["pendingUsers"], targeted["bannerColor"]), (1, 0, None))
        older = self.client.get(history_path, params={"limit": 1, "offset": 1}, headers=admin_headers).json()
        self.assertFalse(older["hasMore"])
        self.assertEqual(len(older["items"]), 1)
        broadcast = older["items"][0]
        self.assertEqual(broadcast["batchId"], sent.json()["batchId"])
        self.assertEqual((broadcast["notifiedUsers"], broadcast["pendingUsers"]), (2, 1))
        self.assertEqual((broadcast["bannerColor"], broadcast["actionLabel"], broadcast["actionPath"]),
                         ("#8b3589", "查看详情", "#/create"))

    def test_password_reset_binds_email_and_purpose_and_revokes_sessions(self):
        user = self.add_user(user_id="reset", email="reset@example.com")
        user.emailVerifiedAt = time.time()
        main.save_users({user.email: user})
        old = self.auth_headers(user.email)
        self.assertEqual(self.client.get("/auth/me", headers=old).status_code, 200)
        with patch.object(email_service, "send_verification_email", return_value=None) as send:
            response = self.client.post("/auth/password-reset/code", json={"email": user.email})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(send.call_args.kwargs["purpose"], "reset_password")
            code = send.call_args.kwargs["code"]
            unknown = self.client.post("/auth/password-reset/code", json={"email": "unknown@example.com"})
            self.assertEqual(unknown.json()["message"], response.json()["message"])
            send.assert_called_once()
            self.assertEqual(self.client.post("/auth/password-reset/code", json={"email": user.email}).status_code, 429)
        reset = {"email": user.email, "newPassword": "Replaced123", "challengeId": response.json()["challengeId"],
                 "verificationCode": code}
        def submit(**changes):
            return self.client.post("/auth/password-reset", json={**reset, **changes})
        self.assertEqual(submit(email="other@example.com").status_code, 400)
        self.assertEqual(submit(verificationCode=f"{(int(code)+1)%1000000:06d}").status_code, 400)
        challenge = main.get_state_store().get_email_verification_challenge(reset["challengeId"])
        self.assertEqual(challenge["attemptCount"], 1)
        self.assertEqual(submit().status_code, 204)
        self.assertEqual(submit().status_code, 400)
        self.assertEqual(self.client.get("/auth/me", headers=old).status_code, 401)
        for password, status in (("CorrectPassword123", 401), ("Replaced123", 200)):
            login = self.client.post("/auth/login", json={"email": user.email, "password": password})
            self.assertEqual(login.status_code, status, login.text)

    def test_reset_code_attempt_limit_revocation_and_mfa(self):
        store = main.get_state_store()
        for case in ("attempts", "revoked", "mfa"):
            user = self.add_user(user_id=case, email=f"{case}@example.com")
            user.emailVerifiedAt = time.time()
            main.save_users({user.email: user})
            with patch.object(email_service, "send_verification_email", return_value=None) as send:
                response = self.client.post("/auth/password-reset/code", json={"email": user.email})
                code = send.call_args.kwargs["code"]
            reset = {"email": user.email, "newPassword": "Changed123", "challengeId": response.json()["challengeId"],
                     "verificationCode": code}
            if case == "attempts":
                wrong = {**reset, "verificationCode": f"{(int(code)+1)%1000000:06d}"}
                limit = store.get_email_verification_challenge(reset["challengeId"])["maxAttempts"]
                for _ in range(limit):
                    self.assertEqual(self.client.post("/auth/password-reset", json=wrong).status_code, 400)
            elif case == "revoked":
                store.update_user_metadata(user.id, increments=("tokenVersion",))
            else:
                store.upsert_user_totp_setup(user.id, secret_enc="test", recovery_hashes=[], now=time.time())
                store.enable_user_totp(user.id, last_used_step=None, now=time.time())
            result = self.client.post("/auth/password-reset", json=reset)
            if case == "mfa":
                self.assertEqual(result.status_code, 204)
                login = self.client.post("/auth/login", json={"email": user.email, "password": "Changed123"})
                self.assertEqual(login.status_code, 401)
                self.assertEqual(login.headers.get("X-MFA-Required"), "totp")
            else:
                self.assertEqual(result.status_code, 400)
                self.assertEqual(store.get_user(email=user.email)["passwordHash"], user.passwordHash)

    def test_registration_code_cannot_reset_password(self):
        with patch.object(app_config, "ALLOW_PUBLIC_REGISTRATION", True), patch.object(
            email_service, "send_verification_email", return_value=None,
        ) as send:
            email = "new@example.com"
            response = self.client.post("/auth/register/code", json={"email": email})
            reset = {"email": email, "newPassword": "Replaced123", "challengeId": response.json()["challengeId"],
                     "verificationCode": send.call_args.kwargs["code"]}
            self.assertEqual(self.client.post("/auth/password-reset", json=reset).status_code, 400)

    def test_public_email_registration_creates_one_user_and_bonus(self):
        payload = {
            "name": "New Creator",
            "email": "  NEW-CREATOR@example.com ",
            "password": "CorrectPassword123",
        }
        delivered = {}

        def capture_code(**kwargs):
            delivered[kwargs["recipient"]] = kwargs["code"]
            return EmailDeliveryReceipt(
                provider="tencent_ses",
                message_id="qcloud-message-123",
                request_id="qcloud-request-456",
            )

        with (
            patch.object(app_config, "ALLOW_PUBLIC_REGISTRATION", True),
            patch.object(email_service, "send_verification_email", side_effect=capture_code),
        ):
            code_response = self.client.post(
                "/auth/register/code",
                json={"email": payload["email"]},
            )
            with self.assertRaises(main.RecordNotFoundError):
                main.get_state_store().get_user(email="new-creator@example.com")
            verified_payload = {
                **payload,
                "challengeId": code_response.json()["challengeId"],
                "verificationCode": delivered["new-creator@example.com"],
            }
            registered = self.client.post("/auth/register", json=verified_payload)
            duplicate = self.client.post("/auth/register", json=verified_payload)

        self.assertEqual(code_response.status_code, 200, code_response.text)
        self.assertEqual(registered.status_code, 200, registered.text)
        self.assertEqual(duplicate.status_code, 400, duplicate.text)
        body = registered.json()
        self.assertTrue(body["token"])
        self.assertEqual(body["user"]["email"], "new-creator@example.com")
        self.assertIsNotNone(body["user"]["emailVerifiedAt"])
        self.assertEqual(body["user"]["creditBalance"], main.FIRST_REGISTER_BONUS_CREDITS)
        challenge = main.get_state_store().get_email_verification_challenge(
            code_response.json()["challengeId"]
        )
        self.assertEqual(challenge["deliveryProvider"], "tencent_ses")
        self.assertEqual(challenge["providerMessageId"], "qcloud-message-123")
        self.assertEqual(challenge["providerRequestId"], "qcloud-request-456")

        stored_user = main.get_state_store().get_user(email="new-creator@example.com")
        self.assertIsNotNone(stored_user)
        self.assertEqual(stored_user["creditBalance"], main.FIRST_REGISTER_BONUS_CREDITS)
        registration_transactions = [
            transaction
            for transaction in main.load_credit_transactions()
            if transaction.runId == f"registration:{stored_user['id']}"
        ]
        self.assertEqual(len(registration_transactions), 1)
        self.assertEqual(
            registration_transactions[0].amount,
            main.FIRST_REGISTER_BONUS_CREDITS,
        )

        current_user = self.client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {body['token']}"},
        )
        self.assertEqual(current_user.status_code, 200, current_user.text)
        self.assertEqual(current_user.json()["email"], "new-creator@example.com")

    def test_public_email_registration_can_be_disabled(self):
        with patch.object(app_config, "ALLOW_PUBLIC_REGISTRATION", False):
            code_response = self.client.post(
                "/auth/register/code",
                json={"email": "blocked@example.com"},
            )
            register_response = self.client.post(
                "/auth/register",
                json={
                    "name": "Blocked Creator",
                    "email": "blocked@example.com",
                    "password": "CorrectPassword123",
                    "challengeId": "verify-disabled-request",
                    "verificationCode": "123456",
                },
            )

        self.assertEqual(code_response.status_code, 403, code_response.text)
        self.assertEqual(register_response.status_code, 403, register_response.text)
        with self.assertRaises(main.RecordNotFoundError):
            main.get_state_store().get_user(email="blocked@example.com")

    def test_registration_rejects_wrong_code_without_creating_user(self):
        delivered = {}

        def capture_code(**kwargs):
            delivered[kwargs["recipient"]] = kwargs["code"]

        with (
            patch.object(app_config, "ALLOW_PUBLIC_REGISTRATION", True),
            patch.object(email_service, "send_verification_email", side_effect=capture_code),
        ):
            code_response = self.client.post(
                "/auth/register/code",
                json={"email": "wrong-code@example.com"},
            )
            challenge_id = code_response.json()["challengeId"]
            wrong_code = "000000" if delivered["wrong-code@example.com"] != "000000" else "000001"
            rejected = self.client.post(
                "/auth/register",
                json={
                    "name": "Wrong Code",
                    "email": "wrong-code@example.com",
                    "password": "CorrectPassword123",
                    "challengeId": challenge_id,
                    "verificationCode": wrong_code,
                },
            )

        self.assertEqual(code_response.status_code, 200, code_response.text)
        self.assertNotEqual(delivered["wrong-code@example.com"], wrong_code)
        self.assertEqual(rejected.status_code, 400, rejected.text)
        challenge = main.get_state_store().get_email_verification_challenge(challenge_id)
        self.assertEqual(challenge["attemptCount"], 1)
        with self.assertRaises(main.RecordNotFoundError):
            main.get_state_store().get_user(email="wrong-code@example.com")

    def test_registration_email_failure_never_creates_user(self):
        with (
            patch.object(app_config, "ALLOW_PUBLIC_REGISTRATION", True),
            patch.object(
                email_service,
                "send_verification_email",
                side_effect=main.EmailDeliveryError("smtp unavailable"),
            ),
        ):
            response = self.client.post(
                "/auth/register/code",
                json={"email": "smtp-failure@example.net"},
            )

        self.assertEqual(response.status_code, 503, response.text)
        self.assertIsNone(
            main.get_state_store().latest_email_verification_challenge(
                email="smtp-failure@example.net",
                purpose="register",
            )
        )
        with self.assertRaises(main.RecordNotFoundError):
            main.get_state_store().get_user(email="smtp-failure@example.net")

    def test_password_whitespace_round_trips_and_blank_passwords_are_rejected(self):
        password = " 这是一个测试密码 "
        next_password = "  Another password  "
        user = self.add_user(user_id="space-owner", email="spaces@example.org", password=password)
        headers = self.auth_headers(user.email)
        blank = " " * 10
        challenge = {"email": "other@example.org", "challengeId": "unused-code-challenge", "verificationCode": "012345"}
        with patch.object(app_config, "ALLOW_PUBLIC_REGISTRATION", True):
            for result in (
                self.client.post("/auth/register", json={**challenge, "name": "Other", "password": blank}),
                self.client.post("/auth/password-reset", json={**challenge, "newPassword": blank}),
                self.client.patch("/auth/me", headers=headers, json={"currentPassword": password, "newPassword": blank}),
            ):
                self.assertEqual(result.status_code, 400)
                self.assertIn("空格", result.json()["detail"])
        changed = self.client.patch(
            "/auth/me", headers=headers, json={"currentPassword": password, "newPassword": next_password},
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        for candidate, expected in ((next_password.strip(), 401), (next_password, 200)):
            result = self.client.post("/auth/login", json={"email": user.email, "password": candidate})
            self.assertEqual(result.status_code, expected)

    def test_legacy_pbkdf2_password_is_upgraded_after_login(self):
        password = "CorrectPassword123"
        salt = "legacy-login-salt"
        iterations = 120000
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        )
        legacy_hash = (
            f"pbkdf2_sha256${iterations}${salt}$"
            f"{base64.b64encode(digest).decode('ascii')}"
        )
        user = main.UserRecord(
            id="legacy-password-user",
            name="Legacy Password",
            email="legacy-password@example.com",
            passwordHash=legacy_hash,
            creditBalance=15,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})

        response = self.client.post(
            "/auth/login",
            json={"email": user.email, "password": password},
        )

        self.assertEqual(response.status_code, 200, response.text)
        stored_user = main.get_state_store().get_user(email=user.email)
        self.assertTrue(stored_user["passwordHash"].startswith("$argon2id$"))

    def test_allowed_web_client_can_validate_the_range_of_a_signed_download(self):
        output = self.outputs_dir / "range.mp4"
        output.write_bytes(b"full content")
        url = main.sign_output_url("/api/outputs/range.mp4").removeprefix("/api")
        origin = "http://localhost:5173"
        preflight = self.client.options(url, headers={
            "Origin": origin, "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,range",
        })
        self.assertEqual(preflight.status_code, 200)
        for offset, expected in ((0, b"full content"), (5, b"content")):
            response = self.client.get(url, headers={"Origin": origin, "Range": f"bytes={offset}-"})
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.content, expected)
            self.assertEqual(response.headers["content-range"], f"bytes {offset}-11/12")
            self.assertEqual(response.headers["access-control-allow-origin"], origin)
            exposed = response.headers.get("access-control-expose-headers", "").lower()
            self.assertIn("content-range", {header.strip() for header in exposed.split(",")})
        other = self.client.get(url, headers={"Origin": "https://other.example", "Range": "bytes=0-"})
        self.assertNotIn("access-control-allow-origin", other.headers)

    def test_output_url_accepts_valid_signature_and_rejects_expired_or_tampered(self):
        output_file = self.outputs_dir / "nested" / "final.mp4"
        output_file.parent.mkdir(parents=True)
        output_file.write_bytes(b"test-video-bytes")

        signed_url = main.sign_output_url("/api/outputs/nested/final.mp4")
        self.assertIsNotNone(signed_url)
        client_url = signed_url.replace("/api/outputs/", "/outputs/", 1)

        valid = self.client.get(client_url)
        self.assertEqual(valid.status_code, 200, valid.text)
        self.assertEqual(valid.content, b"test-video-bytes")
        self.assertNotIn("attachment", valid.headers.get("content-disposition", ""))

        download = self.client.get(f"{client_url}&download=true")
        self.assertEqual(download.status_code, 200, download.text)
        self.assertIn("attachment", download.headers.get("content-disposition", ""))
        self.assertIn("final.mp4", download.headers.get("content-disposition", ""))

        parsed = urlsplit(client_url)
        query = parse_qs(parsed.query)
        tampered_query = urlencode(
            {
                "expires": query["expires"][0],
                "signature": "0" * 64,
            }
        )
        tampered_url = urlunsplit(parsed._replace(query=tampered_query))
        tampered = self.client.get(tampered_url)
        self.assertEqual(tampered.status_code, 403, tampered.text)

        tampered_path = self.client.get(
            client_url.replace("nested/final.mp4", "nested/other.mp4", 1)
        )
        self.assertEqual(tampered_path.status_code, 403, tampered_path.text)

        from backend import auth
        expired_at = int(time.time()) - 1
        expired_signature = main.sign_download_path(
            "nested/final.mp4",
            expired_at,
            auth.output_url_signing_key(),
        )
        expired = self.client.get(
            "/outputs/nested/final.mp4",
            params={"expires": expired_at, "signature": expired_signature},
        )
        self.assertEqual(expired.status_code, 403, expired.text)

    def test_forged_x_forwarded_for_does_not_bypass_login_rate_limit(self):
        user = self.add_user(
            user_id="user-rate-limit",
            email="rate-limit@example.com",
        )

        with (
            patch.object(app_config, "TRUST_PROXY_HEADERS", False),
            patch.object(app_config, "LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 2),
            patch.object(app_config, "LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900),
        ):
            for forged_ip in ("198.51.100.10", "203.0.113.20"):
                failed = self.client.post(
                    "/auth/login",
                    json={"email": user.email, "password": "wrong-password"},
                    headers={"X-Forwarded-For": forged_ip},
                )
                self.assertEqual(failed.status_code, 401, failed.text)

            blocked = self.client.post(
                "/auth/login",
                json={"email": user.email, "password": "CorrectPassword123"},
                headers={"X-Forwarded-For": "192.0.2.30"},
            )

        self.assertEqual(blocked.status_code, 429, blocked.text)


if __name__ == "__main__":
    unittest.main()

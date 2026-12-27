"""Tests for externalized runtime pricing, production safeguards, and snapshots."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

try:
    from backend import app_config, billing, billing_service, main
except ImportError:  # pragma: no cover - flat container layout
    import app_config
    import billing
    import billing_service
    import main

try:
    from scripts import sync_live_pricing
except ImportError:  # pragma: no cover - container image without repo scripts/
    sync_live_pricing = None


def _sample_live_pricing() -> dict:
    pricing = billing.default_generation_pricing().model_dump()
    pricing["videoModels"]["seedance2.5"] = 115
    pricing["arkCreditsPerYuan"] = 27.0
    pricing["minimaxCreditsPerYuan"] = 27.0
    pricing["creditYuanHint"] = 0.049
    return pricing


def _sample_live_packages() -> list[dict]:
    return [
        {"id": "starter_50", "label": "Light", "credits": 100, "priceCny": 6, "originalPriceCny": None},
        {"id": "starter_100", "label": "Standard", "credits": 300, "priceCny": 16, "originalPriceCny": None},
        {"id": "creator_500", "label": "Plus", "credits": 800, "priceCny": 39, "originalPriceCny": None},
        {"id": "studio_1000", "label": "Pro", "credits": 2000, "priceCny": 92, "originalPriceCny": None},
        {"id": "team_3000", "label": "Max", "credits": 5000, "priceCny": 220, "originalPriceCny": None, "badge": "长期创作"},
    ]


class PricingExternalizationTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            # Never read the developer's own users.json, and create the admin these tests sign in as.
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(billing_service, "DEFAULT_ADMIN_PASSWORD", "pricing-test-admin-password"),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "PRICING_FILE", ""),
            patch.object(app_config, "REQUIRE_STORED_PRICING", False),
            patch.object(app_config, "IS_PRODUCTION", False),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for p in self.patches:
            p.start()
        self.store = app_config.get_state_store()
        billing_service.ensure_default_admin()
        self.admin = billing_service.load_users()[app_config.DEFAULT_ADMIN_EMAIL]
        self.client = TestClient(main.app)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp_dir.cleanup()

    def _admin_headers(self) -> dict[str, str]:
        token = main.create_auth_token(self.admin.email, self.admin.tokenVersion)
        return {"Authorization": f"Bearer {token}"}

    def test_external_pricing_file_overrides_bootstrap_and_db_overrides_file(self):
        pricing_file = self.data_dir / "pricing.json"
        pricing_file.write_text(
            json.dumps({
                "version": 1,
                "pricing": _sample_live_pricing(),
                "packages": _sample_live_packages(),
            }),
            encoding="utf-8",
        )

        # Public endpoints read from external pricing.json when SQLite has no metadata yet.
        pricing_res = self.client.get("/pricing")
        self.assertEqual(pricing_res.status_code, 200)
        self.assertEqual(pricing_res.json()["videoModels"]["seedance2.5"], 115)
        self.assertEqual(pricing_res.json()["arkCreditsPerYuan"], 27.0)

        packages_res = self.client.get("/billing/packages")
        self.assertEqual(packages_res.status_code, 200)
        by_id = {item["id"]: (item["credits"], item["priceCny"]) for item in packages_res.json()}
        self.assertEqual(by_id["starter_50"], (100, 6))
        self.assertEqual(by_id["team_3000"], (5000, 220))

        snapshot = self.client.get("/admin/pricing/snapshot", headers=self._admin_headers()).json()
        self.assertEqual(snapshot["pricingSource"], "file")
        self.assertEqual(snapshot["packagesSource"], "file")
        self.assertEqual(snapshot["unconfiguredPackages"], [])

        # Saving in SQLite takes precedence over pricing.json.
        updated = self.client.put(
            "/admin/recharge-packages/team_3000",
            json={"credits": 5200, "priceCny": "228", "originalPriceCny": None},
            headers=self._admin_headers(),
        )
        self.assertEqual(updated.status_code, 200)
        packages_after = {item["id"]: item for item in self.client.get("/billing/packages").json()}
        self.assertEqual(packages_after["team_3000"]["credits"], 5200)
        self.assertEqual(packages_after["team_3000"]["priceCny"], 228.0)

    def test_strict_mode_blocks_bootstrap_fallback_and_fails_readiness(self):
        with patch.object(app_config, "REQUIRE_STORED_PRICING", True):
            self.assertEqual(self.client.get("/pricing").status_code, 503)
            self.assertEqual(self.client.get("/billing/packages").status_code, 503)
            readiness = billing_service.pricing_readiness_status()
            self.assertFalse(readiness["ok"])
            self.assertFalse(readiness["pricingConfigured"])

            # Importing a full snapshot via admin endpoint satisfies strict mode immediately.
            imported = self.client.put(
                "/admin/pricing/snapshot",
                json={"pricing": _sample_live_pricing(), "packages": _sample_live_packages()},
                headers=self._admin_headers(),
            )
            self.assertEqual(imported.status_code, 200, imported.text)
            self.assertEqual(imported.json()["pricingSource"], "database")
            self.assertEqual(imported.json()["packagesSource"], "database")
            self.assertEqual(self.client.get("/pricing").status_code, 200)
            self.assertEqual(self.client.get("/billing/packages").status_code, 200)
            readiness_after = billing_service.pricing_readiness_status()
            self.assertTrue(readiness_after["ok"])
            self.assertTrue(readiness_after["pricingConfigured"])

    def test_corrupted_db_pricing_never_falls_back_silently_in_production(self):
        self.store.set_metadata(
            billing_service.GENERATION_PRICING_METADATA_KEY,
            {"videoModels": {"seedance2.5": -999}},
        )
        with patch.object(app_config, "IS_PRODUCTION", True):
            res = self.client.get("/pricing")
            self.assertEqual(res.status_code, 503)

    def test_partial_import_preserves_other_prices_and_rejects_stale_confirmation(self):
        path = "/admin/pricing/snapshot"
        headers = self._admin_headers()
        packages = _sample_live_packages()
        packages[0].update(label="保留档位", enabled=False, originalPriceCny=10, purchaseUrl="https://wzyp.cn/item/Test1")
        original = self.client.put(path, json={"pricing": _sample_live_pricing(), "packages": packages}, headers=headers)
        self.assertEqual(original.status_code, 200, original.text)
        revision = original.json()["revision"]
        self.assertEqual(self.client.get(path, headers=headers).json()["revision"], revision)
        change = {
            "expectedRevision": revision, "pricing": {"arkCreditsPerYuan": 28},
            "packages": {"starter_50": {"credits": 110, "priceCny": 7}},
        }
        applied = self.client.put(path, json=change, headers=headers)
        self.assertEqual(applied.status_code, 200, applied.text)
        result = applied.json()
        self.assertEqual(result["pricing"]["videoModels"]["seedance2.5"], 115)
        self.assertEqual(result["pricing"]["arkCreditsPerYuan"], 28)
        first = result["packages"][0]
        self.assertEqual((first["credits"], first["label"], first["enabled"]), (110, "保留档位", False))
        self.assertEqual((first["originalPriceCny"], first["purchaseUrl"]), (10, "https://wzyp.cn/item/Test1"))
        self.assertNotEqual(result["revision"], revision)
        self.assertEqual(self.client.put(path, json=change, headers=headers).status_code, 409)
        for invalid in ({"pricing": {}}, {"pricing": {"typo": 25}}, {"version": 2, "pricing": _sample_live_pricing()}):
            with self.subTest(keys=invalid.keys()):
                self.assertIn(self.client.put(path, json=invalid, headers=headers).status_code, (400, 422))
        self.assertEqual(self.client.get(path, headers=headers).json()["revision"], result["revision"])

    def test_incomplete_first_import_in_strict_mode_is_atomic(self):
        with patch.object(app_config, "REQUIRE_STORED_PRICING", True):
            response = self.client.put(
                "/admin/pricing/snapshot", json={"pricing": _sample_live_pricing()}, headers=self._admin_headers(),
            )
        self.assertEqual(response.status_code, 503)
        self.assertIsNone(self.store.get_metadata(billing_service.GENERATION_PRICING_METADATA_KEY))

    def test_snapshot_export_import_roundtrip_is_atomic_and_mirrors_file(self):
        # Reject unknown package without partial write to model pricing.
        bad = self.client.put(
            "/admin/pricing/snapshot",
            json={
                "pricing": _sample_live_pricing(),
                "packages": [{"id": "nonexistent", "credits": 100, "priceCny": 10}],
            },
            headers=self._admin_headers(),
        )
        self.assertEqual(bad.status_code, 400)
        self.assertIsNone(self.store.get_metadata(billing_service.GENERATION_PRICING_METADATA_KEY))

        # Valid import commits both and mirrors pricing.json in DATA_DIR.
        good = self.client.put(
            "/admin/pricing/snapshot",
            json={"pricing": _sample_live_pricing(), "packages": _sample_live_packages()},
            headers=self._admin_headers(),
        )
        self.assertEqual(good.status_code, 200, good.text)
        exported = self.client.get("/admin/pricing/snapshot", headers=self._admin_headers())
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(exported.json()["pricing"]["arkCreditsPerYuan"], 27.0)
        self.assertEqual(len(exported.json()["packages"]), 5)

        mirror = self.data_dir / "pricing.json"
        self.assertTrue(mirror.is_file())
        mirror_data = json.loads(mirror.read_text(encoding="utf-8"))
        self.assertEqual(mirror_data["pricing"]["arkCreditsPerYuan"], 27.0)
        self.assertEqual(len(mirror_data["packages"]), 5)

        # Re-importing the exact exported JSON succeeds seamlessly.
        reimported = self.client.put(
            "/admin/pricing/snapshot",
            json=exported.json(),
            headers=self._admin_headers(),
        )
        self.assertEqual(reimported.status_code, 200, reimported.text)

    def _create_regular_user_headers(self, email: str = "buyer@example.com") -> dict[str, str]:
        user = billing_service.UserRecord(
            id="user-buyer-test",
            name="Buyer",
            email=email,
            passwordHash=billing_service.hash_password("BuyerPass123!"),
            role="user",
            status="active",
            creditBalance=10,
            createdAt=1.0,
            emailVerifiedAt=1.0,
        )
        billing_service.save_users({**billing_service.load_users(), email: user})
        token = main.create_auth_token(user.email, user.tokenVersion)
        return {"Authorization": f"Bearer {token}"}

    def test_recharge_package_name_badge_enabled_and_purchase_url_controls(self):
        admin_headers = self._admin_headers()
        buyer_headers = self._create_regular_user_headers()
        env_url = "https://wzyp.cn/item/fqo4eg"
        new_url = "https://ldxp.cn/item/newlink99"
        env_products = json.dumps({
            "starter_50": {"credits": 50, "priceCny": 2.5, "url": env_url},
        })

        with patch.object(app_config, "ENABLE_REDEEM_RECHARGE", True), patch.object(app_config, "LDXP_PRODUCTS", env_products):
            # 1. Admin snapshot exposes envPurchaseUrls for 1-click quick fill.
            snap = self.client.get("/admin/pricing/snapshot", headers=admin_headers)
            self.assertEqual(snap.status_code, 200)
            self.assertEqual(snap.json()["envPurchaseUrls"], {"starter_50": env_url})

            # 2. Rename tier, set badge, change price to Option B without purchaseUrl -> .env mismatch disables link.
            renamed = self.client.put(
                "/admin/recharge-packages/starter_50",
                headers=admin_headers,
                json={"credits": 100, "priceCny": "5.90", "label": "新手体验", "badge": "尝鲜"},
            )
            self.assertEqual(renamed.status_code, 200, renamed.text)
            self.assertEqual(renamed.json()["label"], "新手体验")
            self.assertEqual(renamed.json()["badge"], "尝鲜")
            self.assertTrue(renamed.json()["enabled"])

            buyer_billing = self.client.get("/billing/me", headers=buyer_headers).json()
            self.assertEqual(buyer_billing["rechargeProductUrls"], {})
            public_packages = {p["id"]: p for p in self.client.get("/billing/packages").json()}
            self.assertEqual(public_packages["starter_50"]["label"], "新手体验")
            self.assertEqual(public_packages["starter_50"]["badge"], "尝鲜")
            self.assertTrue(public_packages["starter_50"]["enabled"])

            # 3. Validation rejects empty label or non-shop URL.
            self.assertEqual(
                self.client.put(
                    "/admin/recharge-packages/starter_50",
                    headers=admin_headers,
                    json={"credits": 100, "priceCny": "5.90", "label": "   "},
                ).status_code,
                400,
            )
            self.assertEqual(
                self.client.put(
                    "/admin/recharge-packages/starter_50",
                    headers=admin_headers,
                    json={"credits": 100, "priceCny": "5.90", "purchaseUrl": "https://evil.example/item/1"},
                ).status_code,
                400,
            )

            # 4. Saving valid purchaseUrl overrides stale .env mismatch; regular user doesn't see raw purchaseUrl field on packages.
            bound = self.client.put(
                "/admin/recharge-packages/starter_50",
                headers=admin_headers,
                json={"credits": 100, "priceCny": "5.90", "purchaseUrl": new_url, "badge": ""},
            )
            self.assertEqual(bound.status_code, 200, bound.text)
            self.assertEqual(bound.json()["label"], "新手体验")  # preserved from prior save
            self.assertIsNone(bound.json()["badge"])  # cleared by empty string
            self.assertEqual(bound.json()["purchaseUrl"], new_url)

            buyer_billing = self.client.get("/billing/me", headers=buyer_headers).json()
            self.assertEqual(buyer_billing["rechargeProductUrls"], {"starter_50": new_url})
            buyer_pkg = next(p for p in buyer_billing["packages"] if p["id"] == "starter_50")
            self.assertIsNone(buyer_pkg["purchaseUrl"])

            admin_billing = self.client.get("/billing/me", headers=admin_headers).json()
            admin_pkg = next(p for p in admin_billing["packages"] if p["id"] == "starter_50")
            self.assertEqual(admin_pkg["purchaseUrl"], new_url)

            # 5. Regular user cannot toggle enabled; admin instant PATCH disables & hides link.
            self.assertEqual(
                self.client.patch(
                    "/admin/recharge-packages/starter_50/enabled",
                    headers=buyer_headers,
                    json={"enabled": False},
                ).status_code,
                403,
            )
            disabled = self.client.patch(
                "/admin/recharge-packages/starter_50/enabled",
                headers=admin_headers,
                json={"enabled": False},
            )
            self.assertEqual(disabled.status_code, 200, disabled.text)
            self.assertFalse(disabled.json()["enabled"])
            self.assertEqual(disabled.json()["label"], "新手体验")
            self.assertEqual(disabled.json()["purchaseUrl"], new_url)

            buyer_after_disable = self.client.get("/billing/me", headers=buyer_headers).json()
            self.assertEqual(buyer_after_disable["rechargeProductUrls"], {})
            pub_after_disable = {p["id"]: p for p in self.client.get("/billing/packages").json()}
            self.assertFalse(pub_after_disable["starter_50"]["enabled"])

            # 6. Snapshot roundtrip preserves label, enabled=False, purchaseUrl.
            exported = self.client.get("/admin/pricing/snapshot", headers=admin_headers).json()
            reimported = self.client.put("/admin/pricing/snapshot", headers=admin_headers, json=exported)
            self.assertEqual(reimported.status_code, 200, reimported.text)
            re_pkg = next(p for p in reimported.json()["packages"] if p["id"] == "starter_50")
            self.assertEqual(re_pkg["label"], "新手体验")
            self.assertFalse(re_pkg["enabled"])
            self.assertEqual(re_pkg["purchaseUrl"], new_url)

            # 7. Re-enabling restores active purchase URL immediately.
            reenabled = self.client.patch(
                "/admin/recharge-packages/starter_50/enabled",
                headers=admin_headers,
                json={"enabled": True},
            )
            self.assertEqual(reenabled.status_code, 200)
            self.assertTrue(reenabled.json()["enabled"])
            self.assertEqual(
                self.client.get("/billing/me", headers=buyer_headers).json()["rechargeProductUrls"],
                {"starter_50": new_url},
            )

        # 8. Without the redeem entrance the credits page publishes no purchase links, and the retired POST /billing/recharge is gone.
        with patch.object(app_config, "ENABLE_REDEEM_RECHARGE", False):
            self.client.patch(
                "/admin/recharge-packages/starter_50/enabled",
                headers=admin_headers,
                json={"enabled": False},
            )
            overview = self.client.get("/billing/me", headers=buyer_headers).json()
            self.assertFalse(overview["redeemRechargeEnabled"])
            self.assertEqual(overview["rechargeProductUrls"], {})
            retired = self.client.post(
                "/billing/recharge",
                headers=buyer_headers,
                json={"packageId": "starter_50"},
            )
            self.assertEqual(retired.status_code, 404)

    @unittest.skipIf(sync_live_pricing is None, "scripts package not present in container")
    def test_sync_live_pricing_script_writes_snapshot_file(self):
        out = self.data_dir / "synced.json"
        responses = {
            "https://example.test/api/pricing": _sample_live_pricing(),
            "https://example.test/api/billing/packages": _sample_live_packages(),
        }
        with patch.object(sync_live_pricing, "_fetch_json", side_effect=lambda url, timeout=15.0: responses[url]):
            payload = sync_live_pricing.sync_live_pricing("https://example.test", out)
        self.assertEqual(payload["pricing"]["arkCreditsPerYuan"], 27.0)
        self.assertEqual(len(payload["packages"]), 5)
        written = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(written["sourceUrl"], "https://example.test")


if __name__ == "__main__":
    unittest.main()

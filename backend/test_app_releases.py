"""Tests for Android app release publishing, version resolution, and APK downloads."""
import hashlib
import io
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import app_config, app_release_service as releases, main


def build_fake_apk(payload: bytes = b"fake-dex-bytes", include_manifest: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if include_manifest:
            archive.writestr("AndroidManifest.xml", b"<manifest package='xyz.dreaminastudio.app'/>")
        archive.writestr("classes.dex", payload)
    return buf.getvalue()


def build_fake_dmg(payload: bytes = b"DREAMINA_MACOS_DMG") -> bytes:
    body = payload.ljust(2048, b"\x00")
    trailer = b"koly" + (b"\x00" * 508)
    return body + trailer


def build_fake_macos_zip(include_app_bundle: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if include_app_bundle:
            archive.writestr("Dreamina Studio.app/Contents/Info.plist", b"<plist></plist>")
            archive.writestr("Dreamina Studio.app/Contents/MacOS/DreaminaStudio", b"macho-stub")
        else:
            archive.writestr("README.txt", b"not an app bundle")
    return buf.getvalue()


class AppReleasesTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(app_config, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(app_config, "OUTPUTS_DIR", self.data_dir / "outputs"),
            patch.object(app_config, "APP_RELEASES_DIR", self.data_dir / "app_releases"),
            patch.object(app_config, "APP_OTA_DIR", self.data_dir / "app_ota"),
            patch.object(app_config, "WEB_DIST_DIR", self.data_dir / "web_dist"),
            patch.object(app_config, "APP_RELEASE_UPLOAD_TOKEN", "ci-super-secret-release-token-123456"),
            patch.object(app_config, "MAX_APK_UPLOAD_BYTES", 5 * 1024 * 1024),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()
        self.client = TestClient(main.app)
        self.admin = self._add_user("rel-admin", "rel-admin@example.com", role="admin")
        self.member = self._add_user("rel-user", "rel-user@example.com", role="user")

    def tearDown(self):
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def _add_user(self, user_id: str, email: str, role: str = "user") -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name="Release Test User",
            email=email,
            passwordHash=main.hash_password("CorrectPassword123"),
            role=role,
            creditBalance=10,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})
        return user

    def _headers(self, email: str) -> dict:
        return {"Authorization": f"Bearer {main.create_auth_token(email)}"}

    def _publish_apk(self, headers=None, version=2, apk=None):
        return self.client.post(
            "/admin/app-releases/android",
            headers=headers or self._headers(self.admin.email),
            data={"versionCode": str(version), "versionName": f"1.{version}"},
            files={"apk": ("test.apk", apk or build_fake_apk(), "application/octet-stream")},
        )

    def test_admin_revoked_while_checking_a_package_cannot_publish(self):
        for index, (platform, field, blob, validator) in enumerate((
            ("android", "apk", build_fake_apk(), "_validate_apk_archive"),
            ("desktop", "exe", b"MZ" + b"test" * 128, "_validate_exe_binary"),
            ("desktop/macos", "dmg", build_fake_dmg(), "_validate_macos_package"),
        )):
            with self.subTest(platform=platform):
                original = getattr(releases, validator)

                def revoke(*args):
                    original(*args)
                    app_config.get_state_store().update_user_metadata(self.admin.id, increments=("tokenVersion",))

                with patch.object(releases, validator, side_effect=revoke) as check:
                    result = self.client.post(
                        f"/admin/app-releases/{platform}",
                        headers={"Authorization": f"Bearer {main.create_auth_token(self.admin.email, index)}"},
                        data={"versionCode": "2", "versionName": "1.2"},
                        files={field: (f"test.{field}", blob, "application/octet-stream")},
                    )
                check.assert_called_once()
                self.assertEqual(result.status_code, 401, result.text)
                self.assertEqual(list(app_config.APP_RELEASES_DIR.iterdir()), [])

    def test_rotated_ci_key_cannot_publish_an_in_flight_upload(self):
        headers = {"X-Release-Token": app_config.APP_RELEASE_UPLOAD_TOKEN}

        def rotate(_):
            app_config.APP_RELEASE_UPLOAD_TOKEN = "rotated-during-ci-upload"

        with patch.object(releases, "_validate_apk_archive", side_effect=rotate):
            result = self._publish_apk(headers=headers)
        self.assertEqual(result.status_code, 401, result.text)
        self.assertEqual(list(app_config.APP_RELEASES_DIR.iterdir()), [])

    def test_late_apk_publication_cannot_erase_a_concurrent_web_update(self):
        self._populate_web_dist()

        def publish_web(_):
            result = self.client.post(
                "/admin/app-releases/android/ota/publish-live",
                headers=self._headers(self.admin.email), json={},
            )
            self.assertEqual(result.status_code, 200, result.text)

        with patch.object(releases, "_validate_apk_archive", side_effect=publish_web):
            stale = self._publish_apk()
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(list(app_config.APP_RELEASES_DIR.iterdir()), [])
        fresh = self._publish_apk()
        self.assertEqual(fresh.status_code, 200, fresh.text)
        self.assertEqual(fresh.json()["otaCurrent"]["bundleVersion"], 1)
        self.assertEqual(fresh.json()["current"]["versionCode"], 2)

    def test_failed_release_write_leaves_only_the_previous_public_package(self):
        package = build_fake_apk()
        previous = self._publish_apk(apk=package)
        self.assertEqual(previous.status_code, 200)
        filename = previous.json()["current"]["fileName"]
        with patch.object(app_config.get_state_store(), "set_metadata", side_effect=OSError("no space")):
            with self.assertRaisesRegex(OSError, "no space"):
                self._publish_apk(version=3)
            with self.assertRaisesRegex(OSError, "no space"):
                self._publish_apk(version=2, apk=package)
        self.assertEqual([p.name for p in app_config.APP_RELEASES_DIR.iterdir()], [filename])
        self.assertEqual(self.client.get("/app/android/latest").json()["latest"]["versionCode"], 2)
        self.assertEqual(self.client.get(f"/app/android/download/{filename}").status_code, 200)

    def test_uncommitted_package_stays_private_and_outside_the_pruning_set(self):
        app_config.APP_RELEASES_DIR.mkdir()
        orphan = app_config.APP_RELEASES_DIR / "interrupted.apk"
        orphan.write_bytes(build_fake_apk())
        self.assertEqual(self.client.get("/app/android/download/interrupted.apk").status_code, 404)
        first = self._publish_apk().json()["current"]["fileName"]
        for version in range(3, 6):
            self.assertEqual(self._publish_apk(version=version).status_code, 200)
        self.assertFalse((app_config.APP_RELEASES_DIR / first).exists())
        self.assertTrue(orphan.is_file())
        self.assertEqual(len(list(app_config.APP_RELEASES_DIR.iterdir())), 4)

    def test_cloud_build_rechecks_admin_before_dispatch(self):
        client = AsyncMock()

        async def demote():
            app_config.get_state_store().update_user_role(self.admin.id, "user")
            return client

        client.__aenter__.side_effect = demote
        with (
            patch.object(app_config, "GITHUB_RELEASE_TOKEN", "synthetic"),
            patch.object(app_config, "GITHUB_RELEASE_REPO", "test/local"),
            patch.object(releases.httpx, "AsyncClient", return_value=client),
        ):
            result = self.client.post(
                "/admin/app-releases/desktop/cloud-build",
                headers=self._headers(self.admin.email), json={"versionName": "2.0"},
            )
        client.post.assert_not_awaited()
        self.assertEqual(result.status_code, 403, result.text)

    def test_ota_package_checks_publisher_role_after_zipping(self):
        self._populate_web_dist()
        stream = releases._stream_web_dist

        def demote(root, files, archive=None):
            result = stream(root, files, archive)
            if archive:
                app_config.get_state_store().update_user_role(self.admin.id, "user")
            return result

        with patch.object(releases, "_stream_web_dist", demote):
            result = self.client.post(
                "/admin/app-releases/android/ota/publish-live",
                headers=self._headers(self.admin.email), json={},
            )
        self.assertEqual(result.status_code, 403, result.text)
        self.assertEqual(list(app_config.APP_OTA_DIR.iterdir()), [])

    def test_ota_does_not_publish_a_mixed_build_if_files_change_during_packaging(self):
        self._populate_web_dist()
        collect = releases._collect_web_dist_files

        def replace_dist(*args, **kwargs):
            result = collect(*args, **kwargs)
            self._populate_web_dist("<html>v2</html>")
            return result

        with patch.object(releases, "_collect_web_dist_files", side_effect=replace_dist):
            result = self.client.post(
                "/admin/app-releases/android/ota/publish-live",
                headers=self._headers(self.admin.email), json={},
            )
        self.assertEqual(result.status_code, 409, result.text)
        self.assertEqual(list(app_config.APP_OTA_DIR.iterdir()), [])
        self.assertIsNone(releases.get_admin_android_release_state()["otaCurrent"])

    def test_ota_skips_files_resolving_outside_the_distribution_root(self):
        self._populate_web_dist()
        root = app_config.WEB_DIST_DIR.resolve()
        linked = root / "linked.txt"
        linked.write_text("placeholder")
        outside = self.data_dir / "other.txt"
        outside.write_text("not a web asset")
        resolve = Path.resolve

        # Simulate a mounted link also on Windows hosts without symlink privileges.
        def resolve_link(path, *args, **kwargs):
            return outside if path == linked else resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", resolve_link):
            result = self.client.post(
                "/admin/app-releases/android/ota/publish-live",
                headers=self._headers(self.admin.email), json={},
            )
        self.assertEqual(result.status_code, 200, result.text)
        with zipfile.ZipFile(app_config.APP_OTA_DIR / result.json()["otaCurrent"]["fileName"]) as archive:
            self.assertEqual(sorted(archive.namelist()), ["assets/index-abc.js", "index.html"])

    def test_ota_rollback_rejects_an_incomplete_bundle(self):
        self._populate_web_dist()
        headers = self._headers(self.admin.email)
        root = "/admin/app-releases/android/ota/"
        v1 = self.client.post(root + "publish-live", headers=headers, json={}).json()["otaCurrent"]
        self._populate_web_dist("<html>v2</html>")
        v2 = self.client.post(root + "publish-live", headers=headers, json={}).json()["otaCurrent"]
        (app_config.APP_OTA_DIR / v1["fileName"]).write_bytes(b"incomplete")
        rollback = self.client.post(root + "rollback", headers=headers, json={"bundleVersion": 1})
        self.assertEqual(rollback.status_code, 409, rollback.text)
        self.assertEqual(releases.get_admin_android_release_state()["otaCurrent"], v2)
        self.assertEqual(len(list(app_config.APP_OTA_DIR.iterdir())), 2)

    def test_public_latest_empty_initially(self):
        resp = self.client.get("/app/android/latest?currentVersionCode=1")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertFalse(body["available"])
        self.assertIsNone(body["latest"])
        self.assertFalse(body["hasUpdate"])
        self.assertFalse(body["mustUpdate"])

    def test_admin_endpoints_require_admin_role(self):
        resp_unauth = self.client.get("/admin/app-releases/android")
        self.assertEqual(resp_unauth.status_code, 401)

        resp_member = self.client.get(
            "/admin/app-releases/android",
            headers=self._headers(self.member.email),
        )
        self.assertEqual(resp_member.status_code, 403)

    def test_publish_hosted_apk_download_and_version_resolution(self):
        apk_bytes = build_fake_apk(b"v1.1.0-content")
        expected_sha = hashlib.sha256(apk_bytes).hexdigest()

        resp = self.client.post(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "2",
                "versionName": "1.1.0",
                "minSupportedVersionCode": "1",
                "forceUpdate": "false",
                "releaseNotes": "- 新增应用内检查更新\n- 修复若干界面问题",
            },
            files={"apk": ("dreamina-1.1.0.apk", apk_bytes, "application/vnd.android.package-archive")},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        admin_body = resp.json()
        current = admin_body["current"]
        self.assertEqual(current["versionCode"], 2)
        self.assertEqual(current["versionName"], "1.1.0")
        self.assertEqual(current["sourceType"], "hosted")
        self.assertEqual(current["sha256"], expected_sha)
        self.assertEqual(current["fileSize"], len(apk_bytes))
        self.assertTrue(current["downloadUrl"].startswith("/api/app/android/download/"))

        # Client on versionCode 1 gets optional update
        check_old = self.client.get("/app/android/latest?currentVersionCode=1")
        self.assertEqual(check_old.status_code, 200)
        old_data = check_old.json()
        self.assertTrue(old_data["available"])
        self.assertTrue(old_data["hasUpdate"])
        self.assertFalse(old_data["mustUpdate"])
        self.assertEqual(old_data["latest"]["sha256"], expected_sha)

        # Client on versionCode 2 is up to date
        check_same = self.client.get("/app/android/latest?currentVersionCode=2")
        self.assertEqual(check_same.status_code, 200)
        self.assertFalse(check_same.json()["hasUpdate"])
        self.assertFalse(check_same.json()["mustUpdate"])

        # Download APK and verify bytes & MIME type
        download_path = current["downloadUrl"].removeprefix("/api")
        dl_resp = self.client.get(download_path)
        self.assertEqual(dl_resp.status_code, 200)
        self.assertEqual(dl_resp.content, apk_bytes)
        self.assertIn("application/vnd.android.package-archive", dl_resp.headers.get("content-type", ""))

    def test_force_update_and_min_supported_version_code(self):
        apk_bytes = build_fake_apk(b"v2.0.0-content")
        resp = self.client.post(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "5",
                "versionName": "2.0.0",
                "minSupportedVersionCode": "3",
                "forceUpdate": "false",
                "releaseNotes": "重大协议升级",
            },
            files={"apk": ("app.apk", apk_bytes, "application/vnd.android.package-archive")},
        )
        self.assertEqual(resp.status_code, 200, resp.text)

        # v2 < minSupported (3) => mustUpdate = True
        r_v2 = self.client.get("/app/android/latest?currentVersionCode=2").json()
        self.assertTrue(r_v2["hasUpdate"])
        self.assertTrue(r_v2["mustUpdate"])

        # v3 >= minSupported (3) and forceUpdate=False => optional update
        r_v3 = self.client.get("/app/android/latest?currentVersionCode=3").json()
        self.assertTrue(r_v3["hasUpdate"])
        self.assertFalse(r_v3["mustUpdate"])

        # Edit metadata in-place without re-uploading APK to enable forceUpdate
        edit_resp = self.client.post(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "5",
                "versionName": "2.0.0",
                "minSupportedVersionCode": "3",
                "forceUpdate": "true",
                "releaseNotes": "紧急修复，强制更新",
            },
        )
        self.assertEqual(edit_resp.status_code, 200, edit_resp.text)
        self.assertEqual(edit_resp.json()["current"]["sourceType"], "hosted")

        r_v4 = self.client.get("/app/android/latest?currentVersionCode=4").json()
        self.assertTrue(r_v4["hasUpdate"])
        self.assertTrue(r_v4["mustUpdate"])

    def test_invalid_apk_and_path_traversal_rejected(self):
        # Not a zip
        r_bad_zip = self.client.post(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
            data={"versionCode": "2", "versionName": "1.1.0"},
            files={"apk": ("bad.apk", b"not-a-zip", "application/octet-stream")},
        )
        self.assertEqual(r_bad_zip.status_code, 400)

        # Zip missing AndroidManifest.xml
        no_manifest = build_fake_apk(b"hello", include_manifest=False)
        r_no_manifest = self.client.post(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
            data={"versionCode": "2", "versionName": "1.1.0"},
            files={"apk": ("nomani.apk", no_manifest, "application/octet-stream")},
        )
        self.assertEqual(r_no_manifest.status_code, 400)

        # Path traversal attempt on download endpoint
        r_trav = self.client.get("/app/android/download/..%2Fusers.json")
        self.assertEqual(r_trav.status_code, 404)
        r_non_apk = self.client.get("/app/android/download/users.json")
        self.assertEqual(r_non_apk.status_code, 404)

    def test_external_url_and_withdraw_release(self):
        fake_sha = "a" * 64
        resp = self.client.post(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "3",
                "versionName": "1.2.0",
                "externalUrl": "https://cdn.example.com/releases/DreaminaStudio-1.2.0.apk",
                "sha256": fake_sha,
                "fileSize": "25165824",
                "releaseNotes": "CDN 分发测试",
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        current = resp.json()["current"]
        self.assertEqual(current["sourceType"], "external")
        self.assertEqual(current["downloadUrl"], "https://cdn.example.com/releases/DreaminaStudio-1.2.0.apk")
        self.assertEqual(current["sha256"], fake_sha)
        self.assertEqual(current["fileSize"], 25165824)

        # Invalid sha256 rejected
        bad_sha = self.client.post(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "4",
                "versionName": "1.3.0",
                "externalUrl": "https://cdn.example.com/app.apk",
                "sha256": "not-hex",
            },
        )
        self.assertEqual(bad_sha.status_code, 400)

        # Withdraw release
        del_resp = self.client.delete(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
        )
        self.assertEqual(del_resp.status_code, 200, del_resp.text)
        self.assertIsNone(del_resp.json()["current"])

        after_withdraw = self.client.get("/app/android/latest?currentVersionCode=1").json()
        self.assertFalse(after_withdraw["available"])
        self.assertFalse(after_withdraw["hasUpdate"])

    def _populate_web_dist(self, html: str = "<html><body>v1</body></html>", js: str = "console.log('v1');"):
        dist = self.data_dir / "web_dist"
        (dist / "assets").mkdir(parents=True, exist_ok=True)
        (dist / "index.html").write_text(html, encoding="utf-8")
        (dist / "assets" / "index-abc.js").write_text(js, encoding="utf-8")
        # Large background wallpaper video should be excluded from OTA zip (served via APK fallback).
        (dist / "assets" / "auth-wallpaper-ijCVjpjK.mp4").write_bytes(b"0" * 4096)

    def test_ota_publish_from_web_dist_download_and_rollback(self):
        self._populate_web_dist("<html>v1</html>", "console.log('v1');")

        # Admin state detects unpublished web dist changes
        admin_before = self.client.get(
            "/admin/app-releases/android",
            headers=self._headers(self.admin.email),
        ).json()
        self.assertTrue(admin_before["webDist"]["available"])
        self.assertTrue(admin_before["webDist"]["hasUnpublishedChanges"])
        self.assertEqual(admin_before["webDist"]["fileCount"], 2)

        # One-click publish OTA #1
        pub1 = self.client.post(
            "/admin/app-releases/android/ota/publish-live",
            headers=self._headers(self.admin.email),
            json={"releaseNotes": "修复工作台排版", "forceReload": False, "minNativeVersionCode": 2, "label": "2026.12.01"},
        )
        self.assertEqual(pub1.status_code, 200, pub1.text)
        body1 = pub1.json()
        ota1 = body1["otaCurrent"]
        self.assertEqual(ota1["bundleVersion"], 1)
        self.assertEqual(ota1["fileCount"], 2)
        self.assertFalse(body1["webDist"]["hasUnpublishedChanges"])

        # Old native Build 1 does NOT receive OTA (below minNativeVersionCode=2)
        old_native = self.client.get("/app/android/latest?currentVersionCode=1&currentWebVersion=0").json()
        self.assertTrue(old_native["ota"]["available"])
        self.assertFalse(old_native["ota"]["hasUpdate"])

        # OTA-capable Build 2 on webVersion=0 receives OTA #1
        b2_check = self.client.get("/app/android/latest?currentVersionCode=2&currentWebVersion=0").json()
        self.assertTrue(b2_check["ota"]["hasUpdate"])
        self.assertFalse(b2_check["ota"]["mustReload"])
        self.assertEqual(b2_check["ota"]["latest"]["bundleVersion"], 1)

        # Already on webVersion=1 => up to date
        b2_same = self.client.get("/app/android/latest?currentVersionCode=2&currentWebVersion=1").json()
        self.assertFalse(b2_same["ota"]["hasUpdate"])

        # Download OTA zip & verify contents and SHA-256 (excluding large wallpaper video)
        ota_path = ota1["downloadUrl"].removeprefix("/api")
        dl = self.client.get(ota_path)
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(hashlib.sha256(dl.content).hexdigest(), ota1["sha256"])
        with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("index.html", names)
            self.assertIn("assets/index-abc.js", names)
            self.assertNotIn("assets/auth-wallpaper-ijCVjpjK.mp4", names)

        # Publish OTA #2 after updating web dist
        self._populate_web_dist("<html>v2</html>", "console.log('v2');")
        pub2 = self.client.post(
            "/admin/app-releases/android/ota/publish-live",
            headers=self._headers(self.admin.email),
            json={"releaseNotes": "v2 改动", "forceReload": True, "minNativeVersionCode": 2},
        )
        self.assertEqual(pub2.status_code, 200)
        self.assertEqual(pub2.json()["otaCurrent"]["bundleVersion"], 2)

        # Rollback to OTA #1 creates monotonically increasing bundleVersion #3 with v1 bytes
        rb = self.client.post(
            "/admin/app-releases/android/ota/rollback",
            headers=self._headers(self.admin.email),
            json={"bundleVersion": 1},
        )
        self.assertEqual(rb.status_code, 200, rb.text)
        ota3 = rb.json()["otaCurrent"]
        self.assertEqual(ota3["bundleVersion"], 3)
        self.assertEqual(ota3["sha256"], ota1["sha256"])
        self.assertTrue(ota3["forceReload"])

        # Path traversal blocked on OTA download
        self.assertEqual(self.client.get("/app/android/ota/..%2Fusers.json").status_code, 404)

    def test_release_upload_token_allows_ci_apk_and_ota_publish(self):
        apk_bytes = build_fake_apk(b"ci-release-apk")
        bad_token = self.client.post(
            "/admin/app-releases/android",
            headers={"X-Release-Token": "wrong-token"},
            data={"versionCode": "2", "versionName": "1.1.0"},
            files={"apk": ("app.apk", apk_bytes, "application/vnd.android.package-archive")},
        )
        self.assertEqual(bad_token.status_code, 401)

        ok_ci = self.client.post(
            "/admin/app-releases/android",
            headers={"X-Release-Token": "ci-super-secret-release-token-123456"},
            data={"versionCode": "2", "versionName": "1.1.0", "releaseNotes": "CI 自动发布"},
            files={"apk": ("app.apk", apk_bytes, "application/vnd.android.package-archive")},
        )
        self.assertEqual(ok_ci.status_code, 200, ok_ci.text)
        self.assertEqual(ok_ci.json()["current"]["publishedBy"], "ci-release-bot")

        self._populate_web_dist("<html>ci-ota</html>", "console.log('ci');")
        ok_ota = self.client.post(
            "/admin/app-releases/android/ota/publish-live",
            headers={"X-Release-Token": "ci-super-secret-release-token-123456"},
            json={"releaseNotes": "CI 自动热更"},
        )
        self.assertEqual(ok_ota.status_code, 200, ok_ota.text)
        self.assertEqual(ok_ota.json()["otaCurrent"]["publishedBy"], "ci-release-bot")

    def test_desktop_exe_publish_download_and_ota_excludes_downloads_dir(self):
        # Empty desktop state initially
        empty = self.client.get("/app/desktop/latest?currentVersionCode=1")
        self.assertEqual(empty.status_code, 200)
        self.assertFalse(empty.json()["available"])

        # Reject non-PE binary
        bad = self.client.post(
            "/admin/app-releases/desktop",
            headers=self._headers(self.admin.email),
            data={"versionCode": "1", "versionName": "1.0.0"},
            files={"exe": ("bad.exe", b"NOT_AN_EXE_PAYLOAD", "application/octet-stream")},
        )
        self.assertEqual(bad.status_code, 400)

        # Publish valid PE stub
        exe_bytes = b"MZ" + b"\x90\x00" + b"DREAMINA_DESKTOP_TEST_PAYLOAD" * 64
        expected_sha = hashlib.sha256(exe_bytes).hexdigest()
        pub = self.client.post(
            "/admin/app-releases/desktop",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "2",
                "versionName": "1.0.0",
                "releaseNotes": "- 首发极简 Windows 桌面客户端\n- 支持本地一键保存与多通道创作",
            },
            files={"exe": ("DreaminaStudio.exe", exe_bytes, "application/vnd.microsoft.portable-executable")},
        )
        self.assertEqual(pub.status_code, 200, pub.text)
        current = pub.json()["current"]
        self.assertEqual(current["versionCode"], 2)
        self.assertEqual(current["sha256"], expected_sha)
        self.assertTrue(current["downloadUrl"].startswith("/api/app/desktop/download/"))

        latest = self.client.get("/app/desktop/latest?currentVersionCode=1")
        self.assertEqual(latest.status_code, 200)
        latest_body = latest.json()
        self.assertTrue(latest_body["available"])
        self.assertTrue(latest_body["hasUpdate"])
        self.assertEqual(latest_body["latest"]["sha256"], expected_sha)

        dl_path = latest_body["latest"]["downloadUrl"].removeprefix("/api")
        dl = self.client.get(dl_path)
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.content, exe_bytes)

        # Path traversal blocked
        self.assertEqual(self.client.get("/app/desktop/download/..%2Fusers.json").status_code, 404)

        # OTA packaging ignores dist/downloads/* so desktop .exe never enters Android OTA zip
        self._populate_web_dist("<html>ota-clean</html>", "console.log('clean');")
        downloads_dir = self.data_dir / "web_dist" / "downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        (downloads_dir / "DreaminaStudio.exe").write_bytes(exe_bytes)
        ota_resp = self.client.post(
            "/admin/app-releases/android/ota/publish-live",
            headers=self._headers(self.admin.email),
            json={"releaseNotes": "skip downloads check"},
        )
        self.assertEqual(ota_resp.status_code, 200, ota_resp.text)
        ota_name = ota_resp.json()["otaCurrent"]["fileName"]
        with zipfile.ZipFile(self.data_dir / "app_ota" / ota_name, "r") as zf:
            self.assertFalse(any(name.startswith("downloads/") for name in zf.namelist()))

        # Withdraw desktop release
        wd = self.client.delete("/admin/app-releases/desktop", headers=self._headers(self.admin.email))
        self.assertEqual(wd.status_code, 200)
        self.assertIsNone(wd.json()["current"])

    def test_desktop_latest_includes_shared_ota_for_v2_clients(self):
        self._populate_web_dist("<html>desktop-ota-v1</html>", "console.log('desktop-ota');")
        ota_resp = self.client.post(
            "/admin/app-releases/android/ota/publish-live",
            headers=self._headers(self.admin.email),
            json={"releaseNotes": "桌面同步热更", "forceReload": False, "minNativeVersionCode": 2, "label": "2026.12.02"},
        )
        self.assertEqual(ota_resp.status_code, 200, ota_resp.text)
        ota_info = ota_resp.json()["otaCurrent"]

        # Build 1 has no OTA support
        b1 = self.client.get("/app/desktop/latest?currentVersionCode=1&currentWebVersion=0").json()
        self.assertTrue(b1["ota"]["available"])
        self.assertFalse(b1["ota"]["hasUpdate"])

        # Build 2 on webVersion=0 gets OTA #1 and can download via either endpoint
        b2 = self.client.get("/app/desktop/latest?currentVersionCode=2&currentWebVersion=0").json()
        self.assertTrue(b2["ota"]["available"])
        self.assertTrue(b2["ota"]["hasUpdate"])
        self.assertFalse(b2["ota"]["mustReload"])
        self.assertEqual(b2["ota"]["latest"]["bundleVersion"], 1)

        dl_shared = self.client.get(b2["ota"]["latest"]["downloadUrl"].removeprefix("/api"))
        self.assertEqual(dl_shared.status_code, 200)
        self.assertEqual(hashlib.sha256(dl_shared.content).hexdigest(), ota_info["sha256"])

        dl_desktop_alias = self.client.get(f"/app/desktop/ota/{ota_info['fileName']}")
        self.assertEqual(dl_desktop_alias.status_code, 200)
        self.assertEqual(dl_desktop_alias.content, dl_shared.content)

        # Already on currentWebVersion=1 -> up to date
        b2_current = self.client.get("/app/desktop/latest?currentVersionCode=2&currentWebVersion=1").json()
        self.assertFalse(b2_current["ota"]["hasUpdate"])

        # Forced EXE update suppresses OTA so user upgrades EXE first
        exe_bytes = b"MZ" + b"\x90\x00" + b"FORCE_UPDATE_EXE" * 16
        pub = self.client.post(
            "/admin/app-releases/desktop",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "3",
                "versionName": "1.2.0",
                "forceUpdate": "true",
                "releaseNotes": "强制底层升级",
            },
            files={"exe": ("DreaminaStudio.exe", exe_bytes, "application/vnd.microsoft.portable-executable")},
        )
        self.assertEqual(pub.status_code, 200, pub.text)
        forced = self.client.get("/app/desktop/latest?currentVersionCode=2&currentWebVersion=0").json()
        self.assertTrue(forced["hasUpdate"])
        self.assertTrue(forced["mustUpdate"])
        self.assertFalse(forced["ota"]["hasUpdate"])

    def test_desktop_macos_dmg_zip_publish_isolation_and_ota(self):
        # Empty initially via both unified and dedicated routes
        empty_query = self.client.get("/app/desktop/latest?platform=macos&currentVersionCode=1")
        self.assertEqual(empty_query.status_code, 200)
        self.assertFalse(empty_query.json()["available"])

        empty_direct = self.client.get("/app/desktop/macos/latest?currentVersionCode=1")
        self.assertEqual(empty_direct.status_code, 200)
        self.assertFalse(empty_direct.json()["available"])

        # Unsupported platform rejected
        bad_platform = self.client.get("/app/desktop/latest?platform=linux")
        self.assertEqual(bad_platform.status_code, 400)

        # Reject invalid .dmg and invalid .zip without .app bundle
        bad_dmg = self.client.post(
            "/admin/app-releases/desktop/macos",
            headers=self._headers(self.admin.email),
            data={"versionCode": "2", "versionName": "1.1.0"},
            files={"dmg": ("bad.dmg", b"NOT_A_DMG", "application/x-apple-diskimage")},
        )
        self.assertEqual(bad_dmg.status_code, 400)

        bad_zip = self.client.post(
            "/admin/app-releases/desktop/macos",
            headers=self._headers(self.admin.email),
            data={"versionCode": "2", "versionName": "1.1.0"},
            files={"dmg": ("bad.zip", build_fake_macos_zip(include_app_bundle=False), "application/zip")},
        )
        self.assertEqual(bad_zip.status_code, 400)

        # Publish Windows EXE first to ensure macOS operations stay isolated
        exe_bytes = b"MZ" + b"\x90\x00" + b"WIN_STUB" * 32
        win_pub = self.client.post(
            "/admin/app-releases/desktop",
            headers=self._headers(self.admin.email),
            data={"versionCode": "2", "versionName": "1.1.0"},
            files={"exe": ("DreaminaStudio-win.exe", exe_bytes, "application/vnd.microsoft.portable-executable")},
        )
        self.assertEqual(win_pub.status_code, 200, win_pub.text)

        # Publish valid macOS Universal DMG via CI release token
        dmg_bytes = build_fake_dmg(b"MACOS_UNIVERSAL_DMG_V2")
        expected_dmg_sha = hashlib.sha256(dmg_bytes).hexdigest()
        mac_pub = self.client.post(
            "/admin/app-releases/desktop/macos",
            headers={"X-Release-Token": "ci-super-secret-release-token-123456"},
            data={
                "versionCode": "2",
                "versionName": "1.1.0",
                "minSupportedVersionCode": "1",
                "arch": "universal",
                "releaseNotes": "- 新增 macOS 通用版 (.dmg)\n- 原生支持 Apple Silicon 与 Intel",
            },
            files={"dmg": ("DreaminaStudio-v1.1.0-macos-universal.dmg", dmg_bytes, "application/x-apple-diskimage")},
        )
        self.assertEqual(mac_pub.status_code, 200, mac_pub.text)
        mac_current = mac_pub.json()["current"]
        self.assertEqual(mac_current["platform"], "macos")
        self.assertEqual(mac_current["arch"], "universal")
        self.assertEqual(mac_current["sha256"], expected_dmg_sha)
        self.assertEqual(mac_current["publishedBy"], "ci-release-bot")
        self.assertTrue(mac_current["fileName"].endswith(".dmg"))

        # Check /app/desktop/latest?platform=macos and /app/desktop/macos/latest
        latest_q = self.client.get("/app/desktop/latest?platform=macos&currentVersionCode=1").json()
        self.assertTrue(latest_q["available"])
        self.assertTrue(latest_q["hasUpdate"])
        self.assertFalse(latest_q["mustUpdate"])
        self.assertEqual(latest_q["latest"]["platform"], "macos")
        self.assertEqual(latest_q["latest"]["arch"], "universal")
        self.assertEqual(latest_q["latest"]["sha256"], expected_dmg_sha)

        latest_d = self.client.get("/app/desktop/macos/latest?currentVersionCode=2").json()
        self.assertTrue(latest_d["available"])
        self.assertFalse(latest_d["hasUpdate"])

        # Download via both /app/desktop/download/{filename} and /app/desktop/macos/download/{filename}
        dl_1 = self.client.get(mac_current["downloadUrl"].removeprefix("/api"))
        self.assertEqual(dl_1.status_code, 200)
        self.assertEqual(dl_1.content, dmg_bytes)
        self.assertIn("application/x-apple-diskimage", dl_1.headers.get("content-type", ""))

        dl_2 = self.client.get(f"/app/desktop/macos/download/{mac_current['fileName']}")
        self.assertEqual(dl_2.status_code, 200)
        self.assertEqual(dl_2.content, dmg_bytes)

        # Path traversal rejected
        self.assertEqual(self.client.get("/app/desktop/macos/download/..%2Fusers.json").status_code, 404)

        # Shared OTA appears on macOS latest endpoint for Build 2+
        self._populate_web_dist("<html>mac-ota</html>", "console.log('mac-ota');")
        ota_pub = self.client.post(
            "/admin/app-releases/android/ota/publish-live",
            headers=self._headers(self.admin.email),
            json={"releaseNotes": "macOS 同步热更", "minNativeVersionCode": 2, "label": "2026.12.03"},
        )
        self.assertEqual(ota_pub.status_code, 200)
        mac_with_ota = self.client.get("/app/desktop/latest?platform=macos&currentVersionCode=2&currentWebVersion=0").json()
        self.assertTrue(mac_with_ota["ota"]["available"])
        self.assertTrue(mac_with_ota["ota"]["hasUpdate"])

        # Publish valid macOS .zip bundle via `package` field & arm64 arch
        zip_bytes = build_fake_macos_zip(include_app_bundle=True)
        zip_pub = self.client.post(
            "/admin/app-releases/desktop/macos",
            headers=self._headers(self.admin.email),
            data={"versionCode": "3", "versionName": "1.2.0", "arch": "arm64"},
            files={"package": ("DreaminaStudio-arm64.zip", zip_bytes, "application/zip")},
        )
        self.assertEqual(zip_pub.status_code, 200, zip_pub.text)
        self.assertEqual(zip_pub.json()["current"]["arch"], "arm64")
        self.assertTrue(zip_pub.json()["current"]["fileName"].endswith(".zip"))

        # Withdraw macOS release leaves Windows release intact
        wd_mac = self.client.delete("/admin/app-releases/desktop/macos", headers=self._headers(self.admin.email))
        self.assertEqual(wd_mac.status_code, 200)
        self.assertIsNone(wd_mac.json()["current"])

        win_still_active = self.client.get("/app/desktop/latest?currentVersionCode=1").json()
        self.assertTrue(win_still_active["available"])
        self.assertEqual(win_still_active["latest"]["platform"], "windows")

        # External URL publish for macOS
        ext_pub = self.client.post(
            "/admin/app-releases/desktop/macos",
            headers=self._headers(self.admin.email),
            data={
                "versionCode": "4",
                "versionName": "1.3.0",
                "arch": "universal",
                "externalUrl": "https://cdn.example.com/DreaminaStudio-v1.3.0-macos-universal.dmg",
                "sha256": "b" * 64,
                "fileSize": "12345678",
            },
        )
        self.assertEqual(ext_pub.status_code, 200, ext_pub.text)
        self.assertEqual(ext_pub.json()["current"]["sourceType"], "external")
        self.assertEqual(ext_pub.json()["current"]["platform"], "macos")


if __name__ == "__main__":
    unittest.main()

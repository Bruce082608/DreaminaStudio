"""Tests for Android app release publishing, version resolution, and APK downloads."""
import hashlib
import io
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app_config, main


def build_fake_apk(payload: bytes = b"fake-dex-bytes", include_manifest: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if include_manifest:
            archive.writestr("AndroidManifest.xml", b"<manifest package='xyz.dreaminastudio.app'/>")
        archive.writestr("classes.dex", payload)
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


if __name__ == "__main__":
    unittest.main()

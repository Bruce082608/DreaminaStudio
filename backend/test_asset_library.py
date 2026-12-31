import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import agent_service, app_config, auth, main, media_thumbs, upload_service

PNG_BYTES = b"\x89PNG\r\n\x1a\nasset-library-test"
TEN_DAYS = 10 * 24 * 3600
HAS_FFMPEG = bool(shutil.which("ffmpeg"))


def make_large_png(directory: Path, name: str = "large.png") -> bytes:
    path = directory / name
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x346abf:s=1600x900", "-frames:v", "1", str(path)],
        check=True,
    )
    return path.read_bytes()


class AssetLibraryTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(app_config, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(app_config, "OUTPUTS_DIR", self.data_dir / "outputs"),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()
        main.uploaded_references.clear()
        self.client = TestClient(main.app)
        self.owner = self.add_user("asset-owner", "asset-owner@example.com")
        self.other = self.add_user("asset-other", "asset-other@example.com")
        self.store = main.get_state_store()

    def tearDown(self):
        main.uploaded_references.clear()
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def add_user(self, user_id, email):
        user = main.UserRecord(
            id=user_id,
            name="Asset User",
            email=email,
            passwordHash="not-used",
            creditBalance=10,
            createdAt=time.time(),
        )
        users = main.load_users() if (self.data_dir / "users.json").exists() else {}
        users[user.email] = user
        main.save_users(users)
        return user

    @staticmethod
    def headers(user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def upload(self, user=None, name="hero.png", content=PNG_BYTES):
        return self.client.post(
            "/agent/assets",
            headers=self.headers(user or self.owner),
            files={"image": (name, content, "image/png")},
        )

    def age_record(self, asset_id):
        record = self.store.get_uploaded_reference(asset_id)
        record["createdAt"] = time.time() - TEN_DAYS
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE uploaded_references SET created_at = ? WHERE id = ?",
                (record["createdAt"], asset_id),
            )

    def test_upload_list_and_owner_isolation(self):
        uploaded = self.upload()
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        asset = uploaded.json()
        self.assertEqual(asset["name"], "hero.png")
        self.assertEqual(asset["size"], len(PNG_BYTES))

        listed = self.client.get("/agent/assets", headers=self.headers(self.owner)).json()
        self.assertEqual([item["id"] for item in listed], [asset["id"]])
        self.assertEqual(self.client.get("/agent/assets", headers=self.headers(self.other)).json(), [])

        # The asset is an ordinary upload, readable by its owner only.
        self.assertEqual(
            self.client.get(f"/agent/uploads/{asset['id']}", headers=self.headers(self.owner)).content,
            PNG_BYTES,
        )
        self.assertEqual(
            self.client.delete(f"/agent/assets/{asset['id']}", headers=self.headers(self.other)).status_code,
            404,
        )

    def test_plain_reference_uploads_are_not_listed(self):
        self.client.post(
            "/agent/uploads",
            headers=self.headers(self.owner),
            files={"image": ("draft.png", PNG_BYTES, "image/png")},
        )
        self.assertEqual(self.client.get("/agent/assets", headers=self.headers(self.owner)).json(), [])

    def test_library_rejects_non_images(self):
        mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 16
        response = self.upload(name="clip.mp4", content=mp4)
        self.assertEqual(response.status_code, 400)
        self.assertIn("资产库只支持", response.json()["detail"])

    def test_library_assets_survive_orphan_cleanup(self):
        asset_id = self.upload().json()["id"]
        self.age_record(asset_id)

        removed = agent_service.cleanup_orphaned_references(user_id=self.owner.id)

        self.assertEqual(removed, 0)
        self.assertIn(asset_id, main.uploaded_references)

    def test_rename(self):
        asset_id = self.upload().json()["id"]
        renamed = self.client.patch(
            f"/agent/assets/{asset_id}",
            headers=self.headers(self.owner),
            json={"name": "  主角\n设定  "},
        )
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["name"], "主角设定")
        self.assertEqual(main.uploaded_references[asset_id].name, "主角设定")

    def test_late_operations_do_not_recreate_a_detached_asset_from_cache(self):
        for action in ("rename", "reorder", "agent_update", "agent_save"):
            with self.subTest(action=action):
                asset_id = self.upload(name=action + ".png").json()["id"]
                # Simulate deletion committed just before the cache and
                # file have been removed by the other request.
                self.assertTrue(self.store.delete_uploaded_reference(asset_id))
                self.assertIn(asset_id, main.uploaded_references)
                if action == "rename":
                    response = self.client.patch(
                        f"/agent/assets/{asset_id}", headers=self.headers(self.owner), json={"name": "晚到"},
                    )
                    self.assertEqual(response.status_code, 404, response.text)
                elif action == "reorder":
                    response = self.client.put(
                        "/agent/assets/order", headers=self.headers(self.owner),
                        json={"category": "scene", "ids": [asset_id]},
                    )
                    self.assertEqual(response.status_code, 404, response.text)
                else:
                    with self.assertRaises(HTTPException) as stale:
                        if action == "agent_update":
                            upload_service.update_user_library_asset(self.owner.id, asset_id, name="晚到")
                        else:
                            upload_service.save_image_to_library(self.owner, reference_id=asset_id)
                    self.assertEqual(stale.exception.status_code, 404)
                self.assertNotIn(asset_id, {item["id"] for item in self.store.list_uploaded_references()})

    def test_rename_preserves_category_and_order_committed_by_another_editor(self):
        asset_id = self.upload().json()["id"]
        record = self.store.get_uploaded_reference(asset_id)
        self.store.upsert_uploaded_reference({**record, "libraryCategory": "scene", "libraryOrder": 7})
        response = self.client.patch(
            f"/agent/assets/{asset_id}", headers=self.headers(self.owner), json={"name": "海边"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["category"], "scene")
        self.assertEqual(self.store.get_uploaded_reference(asset_id)["libraryOrder"], 7)
        self.assertEqual(main.uploaded_references[asset_id].libraryOrder, 7)

    def test_failed_rename_does_not_leak_uncommitted_changes_to_the_cache(self):
        asset_id = self.upload().json()["id"]
        with patch.object(self.store, "upsert_uploaded_reference", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                upload_service.update_user_library_asset(self.owner.id, asset_id, name="未保存")
        self.assertEqual(main.uploaded_references[asset_id].name, "hero.png")
        self.assertEqual(self.store.get_uploaded_reference(asset_id)["name"], "hero.png")

    def test_delete_removes_unused_file(self):
        asset_id = self.upload().json()["id"]
        path = Path(main.uploaded_references[asset_id].path)

        response = self.client.delete(f"/agent/assets/{asset_id}", headers=self.headers(self.owner))

        self.assertEqual(response.status_code, 204)
        self.assertFalse(path.exists())
        self.assertNotIn(asset_id, main.uploaded_references)
        self.assertEqual(self.client.get("/agent/assets", headers=self.headers(self.owner)).json(), [])

    def test_delete_keeps_file_used_by_a_task(self):
        asset_id = self.upload().json()["id"]
        path = Path(main.uploaded_references[asset_id].path)
        now = time.time()
        self.store.upsert_agent_run({
            "id": "run-uses-asset",
            "userId": self.owner.id,
            "userEmail": self.owner.email,
            "status": "completed",
            "imageIds": [asset_id],
            "createdAt": now,
            "updatedAt": now,
        })

        self.client.delete(f"/agent/assets/{asset_id}", headers=self.headers(self.owner))

        self.assertTrue(path.exists())
        self.assertFalse(main.uploaded_references[asset_id].inLibrary)
        self.assertEqual(self.client.get("/agent/assets", headers=self.headers(self.owner)).json(), [])

    def test_library_has_its_own_count_cap(self):
        with patch.object(app_config, "MAX_LIBRARY_ASSETS_PER_USER", 1):
            self.assertEqual(self.upload().status_code, 200)
            capped = self.upload(name="second.png")
        self.assertEqual(capped.status_code, 429)
        self.assertIn("资产库最多保存 1 张图片", capped.json()["detail"])
        # Library images do not use up the ordinary reference cap.
        with patch("backend.routes.agent_routes.MAX_UPLOADS_PER_USER", 1):
            reference = self.client.post(
                "/agent/uploads",
                headers=self.headers(self.owner),
                files={"image": ("draft.png", PNG_BYTES, "image/png")},
            )
        self.assertEqual(reference.status_code, 200, reference.text)

    def listed(self, user=None):
        response = self.client.get("/agent/assets", headers=self.headers(user or self.owner))
        self.assertEqual(response.status_code, 200, response.text)
        return [(item["id"], item["category"]) for item in response.json()]

    def upload_in(self, category, name):
        response = self.client.post(
            "/agent/assets",
            headers=self.headers(self.owner),
            files={"image": (name, PNG_BYTES, "image/png")},
            data={"category": category},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_assets_without_a_category_read_as_characters(self):
        asset_id = self.upload().json()["id"]
        # A record saved before categories existed has neither field.
        record = self.store.get_uploaded_reference(asset_id)
        record.pop("libraryCategory", None)
        record.pop("libraryOrder", None)
        self.store.upsert_uploaded_reference(record)
        main.uploaded_references.clear()
        agent_service.restore_persistent_state()

        self.assertEqual(self.listed(), [(asset_id, "character")])
        renamed = self.client.patch(f"/agent/assets/{asset_id}", headers=self.headers(self.owner), json={"name": "旧图"})
        self.assertEqual(renamed.json()["category"], "character")

    def test_upload_into_a_category_and_reject_unknown_ones(self):
        scene = self.upload_in("scene", "street.png")
        self.assertEqual(scene["category"], "scene")
        self.assertEqual(self.upload().json()["category"], "character")
        bad = self.client.post(
            "/agent/assets",
            headers=self.headers(self.owner),
            files={"image": ("x.png", PNG_BYTES, "image/png")},
            data={"category": "prop"},
        )
        self.assertEqual(bad.status_code, 400)

    def test_change_category(self):
        asset_id = self.upload().json()["id"]
        moved = self.client.patch(f"/agent/assets/{asset_id}", headers=self.headers(self.owner), json={"category": "scene"})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(moved.json()["category"], "scene")
        self.assertEqual(moved.json()["name"], "hero.png")
        self.assertEqual(self.listed(), [(asset_id, "scene")])
        for body in ({}, {"category": "prop"}, {"name": "x", "extra": 1}):
            response = self.client.patch(f"/agent/assets/{asset_id}", headers=self.headers(self.owner), json=body)
            self.assertEqual(response.status_code, 422, body)

    def test_reorder_persists_and_moves_between_categories(self):
        first = self.upload_in("character", "a.png")["id"]
        second = self.upload_in("character", "b.png")["id"]
        street = self.upload_in("scene", "street.png")["id"]
        # Newest first before the user orders anything.
        self.assertEqual([item for item, _ in self.listed()], [street, second, first])

        response = self.client.put(
            "/agent/assets/order",
            headers=self.headers(self.owner),
            json={"category": "character", "ids": [first, street, second]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        expected = [(first, "character"), (street, "character"), (second, "character")]
        self.assertEqual([(item["id"], item["category"]) for item in response.json()], expected)

        # Saved on the server: a restart (or another device) sees the same order.
        main.uploaded_references.clear()
        agent_service.restore_persistent_state()
        self.assertEqual(self.listed(), expected)

        # A new upload goes to the top of its category.
        newest = self.upload_in("character", "c.png")["id"]
        self.assertEqual(self.listed()[0], (newest, "character"))

    def test_moved_asset_goes_to_the_top_of_its_new_category(self):
        hero = self.upload_in("character", "hero.png")["id"]
        old_scene = self.upload_in("scene", "old.png")["id"]
        new_scene = self.upload_in("scene", "new.png")["id"]
        moved = self.client.patch(
            f"/agent/assets/{hero}", headers=self.headers(self.owner), json={"category": "scene", "name": "主角"},
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(moved.json()["name"], "主角")
        # Above the newer, never-ordered scenes too; they keep their order.
        self.assertEqual(self.listed(), [(hero, "scene"), (new_scene, "scene"), (old_scene, "scene")])

    def test_reorder_rejects_assets_of_other_users(self):
        mine = self.upload().json()["id"]
        theirs = self.upload(user=self.other).json()["id"]
        response = self.client.put(
            "/agent/assets/order",
            headers=self.headers(self.owner),
            json={"category": "scene", "ids": [mine, theirs]},
        )
        self.assertEqual(response.status_code, 404)
        # Nothing changed.
        self.assertEqual(self.listed(), [(mine, "character")])
        self.assertEqual(self.listed(self.other), [(theirs, "character")])

    def test_ai_director_accepts_library_images(self):
        from backend.routes.studio_agent_routes import attachment_lines

        asset_id = self.upload(name="主角.png").json()["id"]
        lines = attachment_lines([asset_id], self.owner)
        self.assertEqual(len(lines), 1)
        self.assertIn(asset_id, lines[0])
        self.assertIn("主角.png", lines[0])

    def test_upload_response_returns_stable_bucketed_thumb_url_and_long_cache_headers(self):
        with patch.object(app_config, "THUMB_URL_BUCKET_SECONDS", 86400), patch.object(auth.time, "time", return_value=86400 * 20 + 10):
            asset = self.upload(name="hero.png").json()
        with patch.object(app_config, "THUMB_URL_BUCKET_SECONDS", 86400), patch.object(auth.time, "time", return_value=86400 * 21 - 10):
            listed = self.client.get("/agent/assets", headers=self.headers(self.owner)).json()
        self.assertTrue(asset["thumbUrl"].startswith(f"/api/thumbs/_assets/{asset['id']}?expires="))
        self.assertEqual(listed[0]["thumbUrl"], asset["thumbUrl"])

        original = self.client.get(f"/agent/uploads/{asset['id']}", headers=self.headers(self.owner))
        self.assertEqual(original.status_code, 200)
        self.assertIn("immutable", original.headers["cache-control"])
        self.assertIn("max-age=86400", original.headers["cache-control"])

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg is required for asset thumbnails")
    def test_asset_thumbnail_routes_cache_isolation_and_cleanup(self):
        large_png = make_large_png(self.data_dir)
        asset = self.upload(name="poster.png", content=large_png).json()
        asset_id = asset["id"]
        thumb_path = asset["thumbUrl"].removeprefix("/api")

        # Background task pre-generated the thumbnail on upload; serving reuses it.
        with patch.object(media_thumbs, "_encode_upload_thumbnail", wraps=media_thumbs._encode_upload_thumbnail) as encode:
            signed_resp = self.client.get(thumb_path)
            auth_resp = self.client.get(f"/agent/uploads/{asset_id}/thumb", headers=self.headers(self.owner))
        self.assertEqual(signed_resp.status_code, 200, signed_resp.text)
        self.assertEqual(auth_resp.status_code, 200, auth_resp.text)
        self.assertEqual(encode.call_count, 0)
        self.assertIn(signed_resp.headers["content-type"], {"image/webp", "image/jpeg"})
        self.assertIn("immutable", signed_resp.headers["cache-control"])
        self.assertLess(len(signed_resp.content), len(large_png))
        self.assertEqual(signed_resp.content, auth_resp.content)

        # Auth endpoint isolates users and requires login.
        self.assertEqual(self.client.get(f"/agent/uploads/{asset_id}/thumb").status_code, 401)
        self.assertEqual(self.client.get(f"/agent/uploads/{asset_id}/thumb", headers=self.headers(self.other)).status_code, 404)

        # Bad/expired/wrong-domain signatures are rejected.
        self.assertEqual(
            self.client.get(f"/thumbs/_assets/{asset_id}", params={"expires": int(time.time()) + 3600, "signature": "bad"}).status_code,
            403,
        )
        expired_at = int(time.time()) - 10
        expired_sig = main.sign_download_path(
            f"{auth.ASSET_THUMB_SIGNATURE_PREFIX}{asset_id}", expired_at, auth.asset_thumb_url_signing_key(),
        )
        self.assertEqual(
            self.client.get(f"/thumbs/_assets/{asset_id}", params={"expires": expired_at, "signature": expired_sig}).status_code,
            403,
        )
        wrong_key_sig = main.sign_download_path(
            f"{auth.ASSET_THUMB_SIGNATURE_PREFIX}{asset_id}", int(time.time()) + 3600, auth.thumb_url_signing_key(),
        )
        self.assertEqual(
            self.client.get(f"/thumbs/_assets/{asset_id}", params={"expires": int(time.time()) + 3600, "signature": wrong_key_sig}).status_code,
            403,
        )

        # Deleting the unused asset removes both the original and cached thumbnail.
        thumb_dir = self.data_dir / "uploads" / self.owner.id / media_thumbs.THUMB_DIR_NAME
        self.assertTrue(any(thumb_dir.glob(f"{asset_id}.*")))
        self.assertEqual(self.client.delete(f"/agent/assets/{asset_id}", headers=self.headers(self.owner)).status_code, 204)
        self.assertFalse(any(thumb_dir.glob(f"{asset_id}.*")))
        self.assertEqual(self.client.get(thumb_path).status_code, 404)

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg is required for asset thumbnails")
    def test_backfill_uploads_generates_missing_thumbnails(self):
        large_png = make_large_png(self.data_dir, "backfill.png")
        asset = self.upload(name="backfill.png", content=large_png).json()
        media_thumbs.remove_upload_thumbnail(self.owner.id, asset["id"])
        first = media_thumbs.backfill_uploads()
        second = media_thumbs.backfill_uploads()
        self.assertEqual(first, {"made": 1, "skipped": 0, "failed": 0})
        self.assertEqual(second, {"made": 0, "skipped": 1, "failed": 0})


if __name__ == "__main__":
    unittest.main()

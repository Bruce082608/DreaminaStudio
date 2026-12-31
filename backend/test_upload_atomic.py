import asyncio
import hashlib
import io
import os
import tempfile
import time
import threading
import json
import subprocess
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient
from starlette.requests import Request, ClientDisconnect
from starlette import formparsers
from backend import app_config, main, runtime_state, upload_service, video_service
from backend.security_utils import detect_media_type
from backend.routes import agent_routes
from backend.schemas import UserRecord
from backend.state_store import StateStore

PNG = bytes([137,80,78,71,13,10,26,10]) + b'test-image'


class AtomicUploadTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name, value in {'DATA_DIR': self.root, 'UPLOADS_DIR': self.root / 'uploads',
                            'DATABASE_URL': '', '_state_store_cache': None, '_migrated_store_paths': set()}.items():
            mocked = patch.object(app_config, name, value)
            mocked.start()
            self.addCleanup(mocked.stop)
        runtime_state.uploaded_references.clear()
        self.addCleanup(runtime_state.uploaded_references.clear)
        self.store = app_config.get_state_store()
        self.user = UserRecord(id='upload-owner', email='upload@example.com', name='Tester',
                               passwordHash='unused', createdAt=time.time())
        self.store.upsert_user(self.user.model_dump())

    def file(self, data=PNG):
        return UploadFile(filename='reference.png', file=io.BytesIO(data))

    async def upload(self, data=PNG, **kwargs):
        return await agent_routes._store_upload(self.file(data), self.user, **kwargs)

    def assert_clean(self):
        self.assertEqual(list(upload_service.staging_directory().glob('upload-*.part')), [])

    def test_video_snapshot_copies_exact_bytes_across_chunk_boundaries(self):
        chunk = upload_service.CHUNK_BYTES
        path = self.root / "input.mp4"
        for size in (0, 7, chunk - 1, chunk, chunk + 1, 2 * chunk + 37):
            with self.subTest(size=size):
                data = (bytes(range(256)) * (size // 256 + 1))[:size]
                path.write_bytes(data)
                output = io.BytesIO()
                digest, identity = upload_service.fingerprint_video(path, output)
                self.assertEqual(output.getvalue(), data)
                self.assertEqual(identity, upload_service.video_file_identity(path))
                self.assertEqual(digest, hashlib.sha256(data).hexdigest())

    def test_video_snapshot_refuses_short_io_even_when_file_metadata_is_unchanged(self):
        path = self.root / "input.mp4"
        path.write_bytes(b"full-input")
        for data in (b"short", b"full-input-extra"):
            with self.subTest(data=data), patch.object(Path, "open", return_value=io.BytesIO(data)):
                with self.assertRaises(OSError):
                    upload_service.fingerprint_video(path)

        class ShortWrite(io.BytesIO):
            def write(self, data):
                return super().write(data[:-1])

        with self.assertRaises(OSError):
            upload_service.fingerprint_video(path, ShortWrite())

    def test_iso_media_brands_are_scoped_to_ftyp(self):
        for brands, mime in [
            (b'heicmif1heic', 'image/heic'), (b'mif1heixmiaf', 'image/heic'),
            (b'mif1miafmif1', 'image/heif'), (b'avifmif1miaf', 'image/avif'),
            (b'mif1avifmiaf', 'image/avif'), (b'mp42isomhvc1', 'video/mp4'),
            (b'qt  isommp42', 'video/quicktime'), (b'M4A isommp42', 'audio/mp4'),
        ]:
            header = b'\x00\x00\x00\x18ftyp' + brands[:4] + b'heic' + brands[4:] + b'avif'
            self.assertEqual(detect_media_type(header), mime, brands)

    async def test_camera_photo_becomes_a_real_jpeg_and_can_be_submitted(self):
        from PIL import Image
        import pillow_heif
        photo = Image.new('RGB', (64, 48), 'blue')
        exif = Image.Exif()
        exif[274] = 6
        exif[271] = "Camera"
        data = io.BytesIO()
        pillow_heif.from_pillow(photo).save(data, exif=exif.tobytes())
        async def upload():
            file = UploadFile(filename="1000162256.mp4", file=io.BytesIO(data.getvalue()))
            return await agent_routes._store_upload(file, self.user, idempotency_key="camera")
        reference = await upload()
        self.assertEqual(reference.name, "1000162256.jpg")
        self.assertEqual(reference.mediaType, "image")
        self.assertIsNone(reference.durationSeconds)
        video_service.assert_owned_references([reference.id], 'image', self.user.id)
        stored = Path(reference.path).read_bytes()
        with Image.open(io.BytesIO(stored)) as image:
            image.load()
            self.assertEqual(image.format, 'JPEG')
            self.assertEqual(image.size, (48, 64))
            self.assertFalse(image.getexif())
        self.assertEqual(reference.sizeBytes, len(stored))
        self.assertEqual(reference.contentSha256, hashlib.sha256(stored).hexdigest())
        self.assertEqual((await upload()).id, reference.id)
        self.assert_clean()

    async def test_avif_library_and_invalid_heic(self):
        from PIL import Image
        data = io.BytesIO()
        Image.new('RGB', (40, 60), 'red').save(data, format='AVIF')
        asset = await self.upload(data.getvalue(), in_library=True)
        self.assertEqual(asset.mediaType, 'image')
        self.assertTrue(Path(asset.path).read_bytes().startswith(b'\xff\xd8\xff'))
        with self.assertRaises(HTTPException) as caught:
            await self.upload(b'\x00\x00\x00\x18ftypheic' + bytes(12))
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn('HEIC', caught.exception.detail)
        self.assertEqual(len(self.store.list_uploaded_references()), 1)
        self.assert_clean()

    def test_phone_upload_http_ignores_wrong_multipart_type(self):
        from PIL import Image
        import pillow_heif
        source = io.BytesIO()
        pillow_heif.from_pillow(Image.new('RGB', (40, 60), 'red')).save(source)
        client = TestClient(main.app)
        self.addCleanup(client.close)
        headers = {'Authorization': f'Bearer {main.create_auth_token(self.user.email)}'}
        files = {'image': ('camera.mp4', source.getvalue(), 'video/mp4')}
        for endpoint in ('/agent/uploads', '/agent/assets'):
            result = client.post(endpoint, headers=headers, files=files)
            self.assertEqual(result.status_code, 200)
            item = result.json()
            self.assertEqual(item['mediaType'], 'image')
            self.assertEqual(item['name'], 'camera.jpg')
            download = client.get(f"/agent/uploads/{item['id']}", headers=headers)
            self.assertEqual(download.headers['content-type'], 'image/jpeg')
            self.assertTrue(download.content.startswith(b'\xff\xd8\xff'))

    async def test_atomic_count_and_byte_admission(self):
        with patch.object(agent_routes, 'MAX_UPLOADS_PER_USER', 1):
            # Different files: the same file would reuse the first upload.
            results = await asyncio.gather(self.upload(), self.upload(PNG + b'2'), return_exceptions=True)
        self.assertEqual(sum(not isinstance(item, Exception) for item in results), 1)
        self.assertEqual(next(item for item in results if isinstance(item, HTTPException)).status_code, 429)
        self.assertEqual(len(self.store.list_uploaded_references()), 1)
        self.assert_clean()
        with patch.object(agent_routes, 'MAX_UPLOAD_TOTAL_BYTES_PER_USER', len(PNG) * 2 - 1):
            with self.assertRaises(HTTPException) as caught:
                await self.upload(in_library=True)
        self.assertEqual(caught.exception.status_code, 429)
        self.assert_clean()

    async def test_concurrent_byte_cap_across_reference_and_library(self):
        with patch.object(agent_routes, 'MAX_UPLOAD_TOTAL_BYTES_PER_USER', len(PNG) + 1):
            results = await asyncio.gather(self.upload(), self.upload(in_library=True), return_exceptions=True)
        self.assertEqual(sum(not isinstance(item, Exception) for item in results), 1)
        self.assertEqual(sum(row['sizeBytes'] for row in self.store.list_uploaded_references()), len(PNG))

    async def test_concurrent_idempotency_ignores_full_quota_and_conflicts_on_content(self):
        with patch.object(agent_routes, 'MAX_UPLOADS_PER_USER', 1):
            first, second = await asyncio.gather(self.upload(idempotency_key='same'), self.upload(idempotency_key='same'))
            self.assertEqual(first.id, second.id)
            third = await self.upload(idempotency_key='same')
            self.assertEqual(first.id, third.id)
            with self.assertRaises(HTTPException) as caught:
                await self.upload(PNG + b'different', idempotency_key='same')
            self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(len(self.store.list_uploaded_references()), 1)
        self.assertEqual(first.contentSha256, hashlib.sha256(PNG).hexdigest())
        self.assertEqual(len(list((self.root / 'uploads' / self.user.id).glob('*'))), 1)
        self.assert_clean()

    async def test_new_upload_does_not_reuse_a_truncated_reference(self):
        old = await self.upload(idempotency_key='original')
        Path(old.path).write_bytes(PNG[:8])
        with self.assertRaises(HTTPException) as caught:
            await self.upload(idempotency_key='original')
        self.assertEqual(caught.exception.status_code, 409)
        fresh = await self.upload(idempotency_key='fresh')
        self.assertNotEqual(old.id, fresh.id)
        self.assertEqual(Path(fresh.path).read_bytes(), PNG)

    async def test_same_size_damaged_upload_is_not_reused_as_the_original(self):
        old = await self.upload(idempotency_key='original')
        Path(old.path).write_bytes(PNG[::-1])
        with self.assertRaises(HTTPException) as caught:
            await self.upload(idempotency_key='original')
        self.assertEqual(caught.exception.status_code, 409)
        fresh = await self.upload(idempotency_key='fresh')
        self.assertNotEqual(old.id, fresh.id)
        self.assertEqual(Path(fresh.path).read_bytes(), PNG)

    async def test_idempotency_is_scoped_to_user_and_endpoint(self):
        first = await self.upload(idempotency_key='same')
        library = await self.upload(in_library=True, idempotency_key='same')
        other = self.user.model_copy(update={'id': 'other', 'email': 'other@example.com'})
        self.store.upsert_user(other.model_dump())
        theirs = await agent_routes._store_upload(self.file(), other, idempotency_key='same')
        self.assertEqual(len({first.id, library.id, theirs.id}), 3)

    async def test_exact_size_limit_chunk_bound_and_empty_or_wrong_types(self):
        data = PNG + b'x' * (2 * 1024 * 1024)
        upload = self.file(data)
        sizes = []
        original = upload.read
        async def tracked(size):
            sizes.append(size)
            return await original(size)
        with patch.object(upload, 'read', side_effect=tracked), patch.object(agent_routes, 'MAX_UPLOAD_BYTES', len(data)):
            reference = await agent_routes._store_upload(upload, self.user)
        self.assertEqual(reference.sizeBytes, len(data))
        self.assertLessEqual(max(sizes), 1024 * 1024)
        self.assertTrue(upload.file.closed)
        with patch.object(agent_routes, 'MAX_UPLOAD_BYTES', len(PNG) - 1):
            with self.assertRaises(HTTPException) as caught:
                await self.upload()
        self.assertEqual(caught.exception.status_code, 413)
        for invalid in (b'', b'not-media'):
            with self.assertRaises(HTTPException) as caught:
                await self.upload(invalid)
            self.assertEqual(caught.exception.status_code, 400)
        self.assert_clean()

    async def test_cancel_during_read_cleans_staging_and_closes_file(self):
        upload = self.file(PNG + b'x' * 100)
        original = upload.read
        reads = 0
        async def cancel_read(size):
            nonlocal reads
            reads += 1
            if reads > 1:
                raise asyncio.CancelledError()
            return await original(size)
        with patch.object(upload, 'read', side_effect=cancel_read):
            with self.assertRaises(asyncio.CancelledError):
                await agent_routes._store_upload(upload, self.user)
        self.assertTrue(upload.file.closed)
        self.assertEqual(self.store.list_uploaded_references(), [])
        self.assert_clean()

    async def test_write_and_commit_failures_leave_no_material(self):
        original_create = upload_service.create_staging_file
        class BrokenWriter:
            def __init__(self, file): self.file = file
            def write(self, data): raise OSError('disk full')
            def close(self): self.file.close()
        def broken_create():
            path, file = original_create()
            return path, BrokenWriter(file)
        with patch.object(upload_service, 'create_staging_file', side_effect=broken_create):
            with self.assertRaises(OSError): await self.upload()
        self.assert_clean()
        original_transaction = self.store.transaction
        @contextmanager
        def failed_commit():
            with original_transaction() as conn:
                yield conn
                raise OSError('commit failed')
        with patch.object(self.store, 'transaction', failed_commit):
            with self.assertRaises(OSError): await self.upload()
        self.assertEqual(self.store.list_uploaded_references(), [])
        self.assertEqual(runtime_state.uploaded_references, {})
        self.assertEqual(list((self.root / 'uploads').rglob('*.png')), [])
        self.assert_clean()

    async def test_lower_quota_keeps_existing_uploads(self):
        reference = await self.upload()
        with patch.object(agent_routes, 'MAX_UPLOAD_TOTAL_BYTES_PER_USER', 1):
            with self.assertRaises(HTTPException): await self.upload(PNG + b'new')
        self.assertEqual(self.store.get_uploaded_reference(reference.id)['sizeBytes'], len(PNG))
        self.assertTrue(Path(reference.path).is_file())

    def test_policy_requires_auth_and_reports_explicit_limits(self):
        client = TestClient(main.app, raise_server_exceptions=True)
        try:
            self.assertEqual(client.get('/agent/upload-policy').status_code, 401)
            with patch.object(agent_routes, 'MAX_UPLOAD_TOTAL_BYTES_PER_USER', 100):
                result = client.get('/agent/upload-policy', headers={'Authorization': f'Bearer {main.create_auth_token(self.user.email)}'})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()['maxTotalBytes'], 100)
        finally:
            client.close()

    def test_migration_backfills_once_preserves_ids_and_metadata_edits(self):
        path = self.root / 'old.png'
        path.write_bytes(PNG)
        self.store.upsert_uploaded_reference({'id': 'legacy', 'userId': self.user.id, 'name': 'old.png', 'path': str(path)})
        with self.store.transaction() as conn:
            conn.execute("DELETE FROM schema_metadata WHERE key='upload-size-backfill-v1'")
            conn.execute('DROP INDEX ux_upload_idempotency')
            for column in ('size_bytes', 'content_sha256', 'upload_key', 'upload_scope'):
                conn.execute(f'ALTER TABLE uploaded_references DROP COLUMN {column}')
            conn.execute('PRAGMA user_version=9')
        restored = StateStore(self.store.database_path)
        self.assertEqual(restored.get_uploaded_reference('legacy')['sizeBytes'], len(PNG))
        self.assertEqual(StateStore(self.store.database_path).get_uploaded_reference('legacy')['sizeBytes'], len(PNG))
        self.assertEqual(restored.database_info()['user_version'], 15)

    def test_upload_session_rotation_before_admission_publishes_nothing_and_allows_a_fresh_retry(self):
        client = TestClient(main.app)
        self.addCleanup(client.close)
        accept = self.store.accept_uploaded_reference
        files = {"image": ("reference.png", PNG, "image/png")}

        def rotate_then_accept(*args, **kwargs):
            self.store.update_user_metadata(self.user.id, increments=["tokenVersion"])
            return accept(*args, **kwargs)

        for path in ("/agent/uploads", "/agent/assets"):
            with self.subTest(path=path):
                original = self.store.list_uploaded_references()
                cache = dict(runtime_state.uploaded_references)
                existing = set(app_config.UPLOADS_DIR.rglob("*.png"))
                version = self.store.get_user(user_id=self.user.id).get("tokenVersion", 0)
                headers = {"Authorization": f"Bearer {main.create_auth_token(self.user.email, version)}",
                           "Idempotency-Key": "rotating-upload"}
                with patch.object(self.store, "accept_uploaded_reference", side_effect=rotate_then_accept):
                    response = client.post(path, headers=headers, files=files)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(self.store.list_uploaded_references(), original)
                self.assertEqual(runtime_state.uploaded_references, cache)
                self.assertEqual(set(app_config.UPLOADS_DIR.rglob("*.png")), existing)
                self.assert_clean()
                headers["Authorization"] = f"Bearer {main.create_auth_token(self.user.email, version + 1)}"
                fresh = client.post(path, headers=headers, files=files)
                self.assertEqual(fresh.status_code, 200, fresh.text)
                retry = client.post(path, headers=headers, files=files)
                self.assertEqual(retry.json()["id"], fresh.json()["id"])

    async def test_http_retries_and_asset_rename_keep_idempotency(self):
        client = TestClient(main.app)
        self.addCleanup(client.close)
        headers = {'Authorization': f'Bearer {main.create_auth_token(self.user.email)}', 'Idempotency-Key': 'http-key'}
        files = {'image': ('old.png', PNG, 'image/png')}
        first = client.post('/agent/assets', headers=headers, files=files)
        self.assertEqual(first.status_code, 200)
        asset_id = first.json()['id']
        renamed = client.patch(f'/agent/assets/{asset_id}', headers=headers, json={'name': 'new.png'})
        self.assertEqual(renamed.status_code, 200)
        repeated = client.post('/agent/assets', headers=headers, files=files)
        self.assertEqual(repeated.json()['id'], asset_id)
        self.assertEqual(repeated.json()['name'], 'new.png')
        self.assertEqual(self.store.get_uploaded_reference(asset_id)['sizeBytes'], len(PNG))
        head=client.head(f'/agent/uploads/{asset_id}',headers=headers)
        self.assertEqual(head.status_code,200)
        self.assertEqual(head.content,b'')
        self.assertEqual(client.head(f'/agent/uploads/{asset_id}').status_code,401)

    async def test_cancel_during_commit_preserves_committed_file_for_idempotent_retry(self):
        started = threading.Event()
        release = threading.Event()
        accept = self.store.accept_uploaded_reference
        def slow_accept(*args, **kwargs):
            started.set()
            release.wait(timeout=5)
            return accept(*args, **kwargs)
        with patch.object(self.store, 'accept_uploaded_reference', side_effect=slow_accept):
            pending = asyncio.create_task(self.upload(idempotency_key='cancel-commit'))
            await asyncio.wait_for(asyncio.to_thread(started.wait), timeout=3)
            pending.cancel()
            release.set()
            with self.assertRaises(asyncio.CancelledError): await pending
        records = self.store.list_uploaded_references()
        self.assertEqual(len(records), 1)
        self.assertIn(records[0]['id'], runtime_state.uploaded_references)
        self.assertEqual((await self.upload(idempotency_key='cancel-commit')).id, records[0]['id'])
        self.assert_clean()

    def test_staging_cleanup_respects_active_and_recent_files(self):
        active, writer = upload_service.create_staging_file()
        old = upload_service.staging_directory() / 'upload-old.part'
        recent = upload_service.staging_directory() / 'upload-recent.part'
        abandoned = upload_service.staging_directory() / 'upload-upscale-fixture.part.mp4'
        unrelated = upload_service.staging_directory() / 'upload-unrelated.part.txt'
        old.write_bytes(b'x')
        recent.write_bytes(b'x')
        yesterday = time.time() - 90000
        for path in (abandoned, unrelated):
            path.write_bytes(b'x')
            os.utime(path, (yesterday, yesterday))
        os.utime(active, (yesterday, yesterday))
        os.utime(old, (yesterday, yesterday))
        self.assertEqual(upload_service.cleanup_staging_files(), 2)
        self.assertFalse(abandoned.exists())
        self.assertTrue(unrelated.exists())
        self.assertTrue(active.exists())
        self.assertTrue(recent.exists())
        writer.close()
        upload_service.release_staging_file(active)

    def test_multipart_spools_to_disk_volume(self):
        from tempfile import SpooledTemporaryFile
        upload_service.configure_multipart_directory()
        try:
            self.assertEqual(Path(tempfile.gettempdir()), upload_service.staging_directory())
            with SpooledTemporaryFile(max_size=1) as file:
                file.write(b'large')
                self.assertTrue(file._rolled)
        finally:
            upload_service.restore_multipart_directory()

    async def test_disconnect_during_multipart_closes_spooled_file(self):
        files = []
        original = formparsers.SpooledTemporaryFile
        def tracked(*args, **kwargs):
            file = original(*args, **kwargs)
            files.append(file)
            return file
        body = b'--test-boundary\r\nContent-Disposition: form-data; name="image"; filename="test.png"\r\nContent-Type: image/png\r\n\r\n' + PNG
        sent = False
        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {'type': 'http.request', 'body': body, 'more_body': True}
            return {'type': 'http.disconnect'}
        request = Request({'type': 'http', 'method': 'POST', 'path': '/agent/uploads',
                           'headers': [(b'content-type', b'multipart/form-data; boundary=test-boundary')]}, receive)
        route = next(route for route in agent_routes.router.routes if route.path == '/agent/uploads' and 'POST' in route.methods)
        with patch.object(formparsers, 'SpooledTemporaryFile', side_effect=tracked):
            with self.assertRaises(ClientDisconnect):
                await route.get_route_handler()(request)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].closed)

    def test_environment_defaults_and_explicit_lower_limits(self):
        names = ['DREAMINA_MAX_UPLOAD_BYTES', 'DREAMINA_MAX_VIDEO_UPLOAD_BYTES', 'DREAMINA_MAX_AUDIO_UPLOAD_BYTES',
                 'DREAMINA_MAX_UPLOAD_TOTAL_BYTES_PER_USER', 'DREAMINA_MAX_UPLOADS_PER_USER', 'DREAMINA_MAX_LIBRARY_ASSETS_PER_USER']
        env = {key: value for key, value in os.environ.items() if key not in names}
        env.update(ENV='development', DREAMINA_DATA_DIR=str(self.root), DREAMINA_DATABASE_URL='')
        source = 'from backend import app_config as c; import json; print(json.dumps([c.MAX_UPLOAD_BYTES,c.MAX_VIDEO_UPLOAD_BYTES,c.MAX_AUDIO_UPLOAD_BYTES,c.MAX_UPLOAD_TOTAL_BYTES_PER_USER,c.MAX_UPLOADS_PER_USER,c.MAX_LIBRARY_ASSETS_PER_USER]))'
        def config():
            return json.loads(subprocess.check_output([sys.executable, '-c', source], env=env, cwd=Path(__file__).resolve().parent.parent, text=True))
        self.assertEqual(config(), [10485760, 209715200, 31457280, 524288000, 80, 200])
        env.update(DREAMINA_MAX_VIDEO_UPLOAD_BYTES='2048', DREAMINA_MAX_UPLOAD_TOTAL_BYTES_PER_USER='1024', DREAMINA_MAX_UPLOADS_PER_USER='2')
        configured = config()
        self.assertEqual((configured[1], configured[3], configured[4]), (2048, 1024, 2))

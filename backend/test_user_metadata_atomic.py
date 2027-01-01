import io
import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, UploadFile
from backend import app_config, billing_service, deps
from backend.routes import auth_routes
from backend.schemas import AuthPayload, ProfileUpdatePayload, UserRecord
from backend.state_store import StateStore, UserUpdateConflictError


class AtomicUserMetadataTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = StateStore(Path(self.temp.name) / 'state.sqlite3')
        self.users = {}
        for key in ('a', 'b'):
            user = UserRecord(id=key, email=f'{key}@example.com', name='Tester',
                              passwordHash='original-hash', createdAt=time.time(), creditBalance=100)
            self.store.upsert_user(user.model_dump())
            self.users[key] = user
        for module in (auth_routes, billing_service, deps):
            mocked = patch.object(module, 'get_state_store', return_value=self.store)
            mocked.start()
            self.addCleanup(mocked.stop)

    def change_balance(self, user_id='b', amount=-10):
        self.store.apply_credit_change(user_id=user_id, amount=amount, transaction={
            'id': f'tx-{uuid.uuid4().hex}', 'type': 'debit' if amount < 0 else 'refund',
            'amount': amount, 'description': 'regression', 'createdAt': time.time(),
        })

    def login(self):
        with patch.object(auth_routes, 'assert_login_allowed'), patch.object(auth_routes, 'clear_login_failures'), patch.object(auth_routes, 'password_hash_needs_rehash', return_value=False):
            return auth_routes.login_user(AuthPayload(email='a@example.com', password='test'), object())

    def test_login_does_not_overwrite_other_users_debit(self):
        def verify(*args):
            self.change_balance('b')
            return True
        with patch.object(auth_routes, 'verify_password', side_effect=verify):
            self.login()
        self.assertEqual(self.store.get_user(user_id='b')['creditBalance'], 90)
        self.assertEqual(self.store.list_credit_transactions(user_id='b')[0]['balanceAfter'], 90)

    def test_profile_changes_preserve_debit_and_reject_changed_password(self):
        def verify(*args):
            self.change_balance('a')
            return True
        with patch.object(auth_routes, 'verify_password', side_effect=verify), patch.object(auth_routes, 'hash_password', return_value='new-hash'):
            result = auth_routes.update_me(ProfileUpdatePayload(name='New name', currentPassword='test', newPassword='password123'), self.users['a'])
        self.assertEqual(result.user.creditBalance, 90)
        self.assertEqual(self.store.get_user(user_id='a')['passwordHash'], 'new-hash')
        with patch.object(auth_routes, 'verify_password', return_value=True), patch.object(auth_routes, 'hash_password', return_value='stale-change'):
            with self.assertRaises(HTTPException) as caught:
                auth_routes.update_me(ProfileUpdatePayload(currentPassword='test', newPassword='password123'), self.users['a'])
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self.store.get_user(user_id='a')['passwordHash'], 'new-hash')

    async def test_avatar_and_session_changes_preserve_refund(self):
        self.change_balance('a', 10)
        with patch.object(app_config, 'AVATARS_DIR', Path(self.temp.name) / 'avatars'):
            result = await auth_routes.upload_my_avatar(
                UploadFile(filename='avatar.png', file=io.BytesIO(bytes([137,80,78,71,13,10,26,10]) + b'image')), self.users['a'])
        self.assertEqual(result.user.creditBalance, 110)
        self.assertTrue(result.user.avatarUrl)
        self.assertEqual(billing_service.revoke_user_sessions('a').creditBalance, 110)

    async def test_failed_avatar_commit_keeps_original_images_and_metadata(self):
        folder = Path(self.temp.name) / 'avatars'
        folder.mkdir()
        transaction = self.store.transaction

        @contextmanager
        def failed_commit(*args, **kwargs):
            with transaction(*args, **kwargs) as connection:
                yield connection
                raise sqlite3.OperationalError('simulated commit failure')

        with patch.object(app_config, 'AVATARS_DIR', folder), patch.object(self.store, 'transaction', failed_commit):
            for user_id, extension in [('a', '.png'), ('b', '.jpg')]:
                with self.subTest(extension=extension):
                    original = folder / f'{user_id}{extension}'
                    original.write_bytes(b'old-avatar')
                    before = self.store.get_user(user_id=user_id)
                    files = {file.name: file.read_bytes() for file in folder.iterdir()}
                    upload = UploadFile(filename='new.png', file=io.BytesIO(b'\x89PNG\r\n\x1a\nnew'))
                    with self.assertRaisesRegex(sqlite3.OperationalError, 'simulated commit failure'):
                        await auth_routes.upload_my_avatar(upload, self.users[user_id])
                    self.assertEqual(self.store.get_user(user_id=user_id), before)
                    self.assertEqual({file.name: file.read_bytes() for file in folder.iterdir()}, files)

    async def test_readers_only_see_committed_avatar_while_replacing_a_legacy_image(self):
        folder = Path(self.temp.name) / 'avatars'
        folder.mkdir()
        legacy = folder / 'a.png'
        legacy.write_bytes(b'legacy')
        self.store.update_user_metadata('a', changes={'avatarUrl': '/api/auth/avatars/a?v=1234567890'})
        transaction = self.store.transaction
        observed = []

        @contextmanager
        def inspect_before_commit(*args, **kwargs):
            with transaction(*args, **kwargs) as connection:
                yield connection
                observed.append(auth_routes.avatar_path_for_user('a').read_bytes())

        with patch.object(app_config, 'AVATARS_DIR', folder), patch.object(self.store, 'transaction', inspect_before_commit):
            versions = []
            for suffix in (b'first', b'second'):
                data = b'\x89PNG\r\n\x1a\n' + suffix
                upload = UploadFile(filename='new.png', file=io.BytesIO(data))
                await auth_routes.upload_my_avatar(upload, self.users['a'])
                current = auth_routes.avatar_path_for_user('a')
                self.assertEqual(current.read_bytes(), data)
                self.assertEqual(list(folder.iterdir()), [current])
                versions.append(self.store.get_user(user_id='a')['avatarUrl'])
            self.assertNotEqual(*versions)
            self.assertEqual(observed, [b'legacy', b'\x89PNG\r\n\x1a\nfirst'])

    def test_parallel_counters_and_credits_are_not_lost(self):
        barrier = threading.Barrier(8)
        def update(index):
            barrier.wait(timeout=5)
            if index < 4:
                self.store.update_user_metadata('a', increments=('loginCount', 'tokenVersion'))
            else:
                self.change_balance('a')
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(update, range(8)))
        user = self.store.get_user(user_id='a')
        self.assertEqual((user['creditBalance'], user['loginCount'], user['tokenVersion']), (60, 4, 4))
        with self.store.connection() as conn:
            row = conn.execute("SELECT credit_balance, json_extract(payload, '$.creditBalance') FROM users WHERE id='a'").fetchone()
            self.assertEqual(tuple(row), (60, 60))

    def test_sensitive_fields_cannot_be_patched(self):
        for field in ('id', 'email', 'creditBalance', 'credit_balance', 'role', 'tokenVersion'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.store.update_user_metadata('a', changes={field: 999})
        with self.assertRaises(UserUpdateConflictError):
            self.store.update_user_metadata('a', expected_password_hash='stale')

    def test_out_of_order_logins_both_count_and_keep_the_latest_time(self):
        for login_at in (3000, 2000):
            self.store.update_user_metadata('a', changes={'lastLoginAt': login_at}, increments=('loginCount',))
        user = self.store.get_user(user_id='a')
        self.assertEqual((user['lastLoginAt'], user['loginCount']), (3000, 2))

    def test_authentication_never_lists_all_users(self):
        with patch.object(self.store, 'list_users', side_effect=AssertionError('full table read')), patch.object(deps, 'parse_auth_token_payload', return_value={'email': 'a@example.com', 'tv': 0}):
            self.assertEqual(deps.get_current_user('Bearer test').id, 'a')

    def test_metadata_waits_for_concurrent_financial_transaction(self):
        locked = threading.Event()
        release = threading.Event()
        def debit():
            with self.store.transaction() as conn:
                self.store.apply_credit_change(user_id='a', amount=-10, transaction={
                    'id': 'held-debit', 'type': 'debit', 'amount': -10,
                }, connection=conn)
                locked.set()
                release.wait(timeout=5)
        with ThreadPoolExecutor(max_workers=2) as pool:
            debit_job = pool.submit(debit)
            self.assertTrue(locked.wait(timeout=5))
            update_job = pool.submit(self.store.update_user_metadata, 'a', changes={'name': 'Concurrent'})
            release.set()
            debit_job.result(timeout=5)
            self.assertEqual(update_job.result(timeout=5)['creditBalance'], 90)

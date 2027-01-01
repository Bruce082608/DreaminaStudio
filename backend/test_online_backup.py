"""The operator backup command must never replace a good snapshot with a failed copy."""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import backup_database as command


class OnlineBackupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / '创作台 #1'
        self.root.mkdir()
        self.target = self.root / 'snapshots'
        self.target.mkdir()
        self.source = self.root / 'state.sqlite3'
        self.populate(self.source, 100)

    def populate(self, database, balance):
        with closing(sqlite3.connect(database)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS accounts (balance INTEGER NOT NULL)')
            db.execute('DELETE FROM accounts')
            db.execute('INSERT INTO accounts VALUES (?)', (balance,))

    def balance(self, database):
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            return db.execute('SELECT balance FROM accounts').fetchone()[0]

    def backup(self, stamp='20261229-010101', keep=7, *, failure=False):
        stream = io.StringIO()
        with patch.dict(os.environ, DREAMINA_DATABASE_URL='sqlite:///' + str(self.source)), \
                patch.object(sys, 'argv', ['backup_database.py', '--target', str(self.target), '--keep', str(keep)]), \
                patch.object(command.time, 'strftime', return_value=stamp), redirect_stdout(stream), redirect_stderr(stream):
            result = command.main()
        if failure:
            self.assertNotEqual(result, 0)
            self.assertNotIn('backup complete', stream.getvalue())
        else:
            self.assertEqual(result, 0, stream.getvalue())

    def snapshots(self):
        return sorted(self.target.glob('dreamina_state-*.sqlite3'))

    def test_two_successes_in_one_second_keep_both_committed_balances(self):
        self.backup()
        original, = self.snapshots()
        before = original.read_bytes()
        self.populate(self.source, 90)
        self.backup()
        self.assertEqual(original.read_bytes(), before)
        self.assertCountEqual([self.balance(path) for path in self.snapshots()], [100, 90])

    def test_rotation_never_prunes_the_live_source_or_unrelated_files(self):
        self.source = self.target / 'dreamina_state-20010101-010101.sqlite3'
        self.populate(self.source, 72)
        manual = self.target / 'dreamina_state-000-manual.sqlite3'
        manual.write_bytes(b'manual hold')
        self.backup(keep=1)
        self.assertTrue(self.source.is_file())
        self.assertEqual(self.balance(self.source), 72)
        self.assertEqual(manual.read_bytes(), b'manual hold')
        self.assertEqual(len(self.snapshots()), 3)

    def test_failure_during_copy_cannot_publish_a_partial_snapshot_or_prune_history(self):
        self.backup()
        before = {path.name: path.read_bytes() for path in self.snapshots()}
        original = sqlite3.connect

        class Interrupt(sqlite3.Connection):
            def backup(self, target, *args, **kwargs):
                target.execute('CREATE TABLE partial (missing_rows INTEGER)')
                raise sqlite3.OperationalError('simulated disk full')

        def connect(*args, **kwargs):
            return original(*args, **kwargs, factory=Interrupt)

        with patch.object(command.sqlite3, 'connect', side_effect=connect):
            self.backup('20261229-010102', keep=1, failure=True)
        self.assertEqual({path.name: path.read_bytes() for path in self.snapshots()}, before)

    def test_empty_file_does_not_retire_the_last_real_database(self):
        self.backup()
        original, = self.snapshots()
        self.source = self.root / 'empty.sqlite3'
        self.source.touch()
        self.backup('20261229-010102', keep=1, failure=True)
        self.assertEqual(self.snapshots(), [original])
        self.assertEqual(self.balance(original), 100)

    def test_clock_rollback_keeps_the_just_published_snapshot(self):
        self.backup('20261229-020101')
        self.populate(self.source, 75)
        self.backup('20261229-010101', keep=1)
        retained, = self.snapshots()
        self.assertEqual(self.balance(retained), 75)

    def test_rotation_skips_a_copy_with_a_wal_or_rollback_journal(self):
        for stamp, suffix in [('20010101-010101', '-wal'), ('20010101-010102', '-journal')]:
            path = self.target / f'dreamina_state-{stamp}.sqlite3'
            self.populate(path, 42)
            Path(str(path) + suffix).touch()
        self.backup(keep=1)
        self.assertEqual(len(self.snapshots()), 3)

    def test_invalid_retention_does_not_prune_anything(self):
        self.backup()
        self.backup('20261229-010102')
        before = self.snapshots()
        self.backup('20261229-010103', keep=0, failure=True)
        self.assertEqual(self.snapshots(), before)

    def test_overlapping_operator_command_cannot_rotate_while_another_job_holds_the_directory(self):
        self.backup()
        before = self.snapshots()
        with command.backup_lock(self.target):
            process = subprocess.run(
                [sys.executable, command.__file__, '--target', str(self.target), '--keep', '1'],
                env={**os.environ, 'DREAMINA_DATABASE_URL': 'sqlite:///' + str(self.source)},
                cwd=self.root, capture_output=True, text=True, timeout=12,
            )
        self.assertNotEqual(process.returncode, 0)
        self.assertIn('cannot lock', process.stderr)
        self.assertEqual(self.snapshots(), before)
        self.backup('20261229-010102', keep=1)
        self.assertEqual([path.name for path in self.snapshots()], ['dreamina_state-20261229-010102.sqlite3'])

    def test_pending_orphan_journal_also_reserves_the_public_name(self):
        name = self.target / 'dreamina_state-20261229-010101.sqlite3'
        journal = Path(str(name) + '-journal')
        journal.write_bytes(b'pending')
        self.backup()
        saved, = self.snapshots()
        self.assertNotEqual(name, saved)
        self.assertEqual(journal.read_bytes(), b'pending')
        self.assertEqual(self.balance(saved), 100)

    def test_keep_two_retains_newest_same_second_versions_and_filters_manual_copies(self):
        manual = self.target / 'dreamina_state-20261229-010101-old.sqlite3'
        self.populate(manual, 44)
        for amount in [90, 80, 70, 60]:
            self.populate(self.source, amount)
            self.backup(keep=2)
        self.assertCountEqual([self.balance(p) for p in self.snapshots()], [44, 70, 60])

    def test_disappearing_source_cannot_create_an_empty_database(self):
        self.backup()
        before = self.snapshots()
        original = command.copy_snapshot

        def disappear(path, target):
            path.rename(path.with_suffix('.moved'))
            return original(path, target)

        with patch.object(command, 'copy_snapshot', side_effect=disappear):
            self.backup(keep=1, failure=True)
        self.assertFalse(self.source.exists())
        self.assertEqual(self.snapshots(), before)

    def test_quick_check_failure_keeps_previous_backups_and_cleans_the_temporary_copy(self):
        self.backup()
        saved, = self.snapshots()
        with closing(sqlite3.connect(self.source)) as writer, writer:
            writer.execute("CREATE TABLE slots (active INTEGER CHECK(active >= 0))")
            writer.execute("PRAGMA ignore_check_constraints=ON")
            writer.execute("INSERT INTO slots VALUES (-1)")
        self.backup('20261229-010102', keep=1, failure=True)
        self.assertEqual(self.snapshots(), [saved])
        self.assertEqual(self.balance(saved), 100)
        self.assertEqual(list(self.target.glob('.copy-*')), [])

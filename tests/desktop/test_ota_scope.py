"""Offline Windows OTA regression. Run python tests/desktop/test_ota_scope.py -v."""
import contextlib
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import zipfile

from test_loopback_proxy import CSC, ROOT


def bundle(label):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        archive.writestr(zipfile.ZipInfo('index.html'), label)
    return stream.getvalue()


class Packages(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path.endswith('/delay'):
            self.server.started.set()
            self.server.resume.wait(8)
        body = bundle(self.server.label + self.path)
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(os.name == 'nt' and CSC.is_file(), 'Windows .NET Framework compiler required')
class OtaScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = Path(folder.name) / 'OtaHost.exe'
        embedded = Path(folder.name) / 'web-dist.zip'
        embedded.write_bytes(bundle('embedded'))
        src = ROOT / 'desktop/src'
        subprocess.run([
            str(CSC), '/nologo', '/target:exe', '/platform:x64', '/out:' + str(cls.exe),
            '/resource:' + str(embedded) + ',web-dist.zip',
            '/reference:System.Net.Http.dll', '/reference:System.Web.Extensions.dll',
            '/reference:System.IO.Compression.dll', '/reference:System.IO.Compression.FileSystem.dll',
            str(src / 'ServerConfigStore.cs'), str(src / 'LocalProxyServer.cs'),
            str(src / 'DesktopOtaManager.cs'), str(Path(__file__).with_name('OtaHost.cs')),
        ], check=True, timeout=40)
        cls.servers = {}
        for label in ('A', 'B'):
            server = ThreadingHTTPServer(('127.0.0.1', 0), Packages)
            server.label = label
            server.started = threading.Event()
            server.resume = threading.Event()
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cls.addClassCleanup(server.server_close)
            cls.addClassCleanup(server.shutdown)
            cls.servers[label] = server

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def url(self, label):
        return 'http://127.0.0.1:' + str(self.servers[label].server_port)

    @contextlib.contextmanager
    def host(self, label='A', prefix='/api', native=1):
        with subprocess.Popen([str(self.exe), str(self.root), self.url(label) if label else '', prefix, str(native)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            def command(*args):
                process.stdin.write(json.dumps(args) + '\n')
                process.stdin.flush()
                return json.loads(process.stdout.readline())
            try:
                yield command
            finally:
                process.stdin.close()
                process.wait(timeout=10)

    def stage(self, cmd, label, version=1, name='page', prefix='/api', delayed=False):
        path = '/ota/' + name
        digest = hashlib.sha256(bundle(label + prefix + path)).hexdigest()
        return cmd('begin' if delayed else 'stage', '/api' + path, str(version), label, digest)

    def check(self, state, expected, version=1):
        self.assertEqual(state['active'], version if expected else 0)
        self.check_page(state, expected)

    def check_page(self, state, expected):
        url = urlsplit(state['url'])
        self.assertEqual(url.hostname, '127.0.0.1')
        with contextlib.closing(http.client.HTTPConnection(url.hostname, url.port, timeout=5)) as conn:
            conn.request('GET', '/')
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read().decode(), expected or 'embedded')

    def test_first_configuration_requires_new_document_but_still_accepts_legacy_ota_calls(self):
        with self.host(label=None) as cmd:
            previous = cmd('status')['route']
            current = cmd('set', self.url('A'), '/api')['route']
            self.assertNotEqual(previous, current)
            self.assertIn('error', cmd('route', previous, ''))
            self.assertIn('error', cmd('route', current, previous))
            self.assertNotIn('error', cmd('route', current, ''))
            self.assertNotIn('error', cmd('route', current, current))
            self.assertEqual(self.stage(cmd, 'A')['pending'], 1)
        with self.host(label=None) as cmd:
            self.check(cmd('status'), 'A/api/ota/page')

    def test_pending_pack_cannot_boot_on_another_server_and_switching_back_restores_it(self):
        with self.host() as cmd:
            self.assertEqual(self.stage(cmd, 'A')['pending'], 1)
        with self.host('B', '') as cmd:
            self.check(cmd('status'), None)
            self.stage(cmd, 'B', prefix='')
            self.check(cmd('apply'), 'B/ota/page')
            cmd('confirm')
            self.check(cmd('set', self.url('A'), '/api'), 'A/api/ota/page')
            cmd('confirm')
            self.check(cmd('set', self.url('B'), ''), 'B/ota/page')
        with self.host() as cmd:
            self.check(cmd('status'), 'A/api/ota/page')

    def test_prefix_change_same_host_and_native_upgrade_are_isolated(self):
        with self.host() as cmd:
            self.stage(cmd, 'A')
            self.check(cmd('apply'), 'A/api/ota/page')
            cmd('confirm')
            self.check(cmd('set', self.url('A'), '/api/'), 'A/api/ota/page')
            self.check(cmd('set', self.url('A'), ''), None)
        with self.host(native=2) as cmd:
            self.check(cmd('status'), None)
            self.assertEqual(cmd('status')['pending'], 0)

    def test_unscoped_legacy_ota_is_never_assumed_to_belong_to_the_configured_server(self):
        old = self.root / 'ota_bundles/v7/index.html'
        old.parent.mkdir(parents=True)
        old.write_text('old-unowned')
        record = self.root / 'ota_state.json'
        record.write_text(json.dumps(dict(nativeVersionCode=1, activeVersion=7, confirmedVersion=7)))
        original = record.read_bytes()
        with self.host() as cmd:
            self.check(cmd('status'), None)
        self.assertEqual(record.read_bytes(), original)
        self.assertEqual(old.read_text(), 'old-unowned')

    def test_unwritable_ota_state_does_not_fail_an_already_committed_server_change(self):
        with self.host('B') as cmd:
            self.assertEqual(self.stage(cmd, 'B')['pending'], 1)
        # A temporary I/O failure when promoting B's pending update must not
        # report that the user's independently saved server switch failed.
        blocked = next(self.root.rglob('ota_state.json')).with_name('ota_state.json.tmp')
        blocked.mkdir()
        with self.host('A') as cmd:
            previous = cmd('status')['route']
            changed = cmd('set', self.url('B'), '/api')
            self.assertNotIn('error', changed)
            self.assertNotEqual(changed['route'], previous)
            self.check(changed, None)
            self.assertEqual(changed['pending'], 0)
        blocked.rmdir()
        with self.host('B') as cmd:
            self.check(cmd('status'), 'B/api/ota/page')

    def test_inflight_old_download_is_discarded_even_after_switching_back(self):
        server = self.servers['A']
        server.started.clear()
        server.resume.clear()
        with self.host() as cmd:
            self.stage(cmd, 'A', name='delay', delayed=True)
            try:
                self.assertTrue(server.started.wait(5))
                cmd('set', self.url('B'), '/api')
                cmd('set', self.url('A'), '/api')
            finally:
                server.resume.set()
            self.assertIn('error', cmd('finish'))
            self.assertEqual(cmd('status')['pending'], 0)

    def test_active_version_digest_conflict_is_not_reported_as_ready(self):
        with self.host() as cmd:
            self.stage(cmd, 'A')
            cmd('apply')
            first = self.stage(cmd, 'A')['reply']
            self.assertEqual(first['status'], 'ready')
            self.assertIn('error', self.stage(cmd, 'A', name='replacement'))
            self.check(cmd('status'), 'A/api/ota/page')

    def test_failed_publication_keeps_pending_files_and_record_consistent(self):
        with self.host() as cmd:
            digest = self.stage(cmd, 'A')['reply']['sha256']
            record = next(self.root.rglob('ota_state.json'))
            before = record.read_bytes()
            blocked = record.with_name('ota_state.json.tmp')
            blocked.mkdir()
            try:
                self.assertIn('error', self.stage(cmd, 'A', name='replacement'))
                self.assertIn('error', self.stage(cmd, 'A', version=2, name='upgrade'))
            finally:
                blocked.rmdir()
            self.assertEqual(record.read_bytes(), before)
            self.assertFalse((record.parent / 'ota_bundles/v2').exists())
            self.assertEqual(self.stage(cmd, 'A')['reply']['sha256'], digest)
            self.check(cmd('apply'), 'A/api/ota/page')
            self.assertEqual(self.stage(cmd, 'A', version=2, name='upgrade')['pending'], 2)
            self.check(cmd('apply'), 'A/api/ota/upgrade', version=2)

    def test_unconfirmed_upgrade_cannot_replace_the_last_confirmed_fallback(self):
        with self.host() as cmd:
            digest = self.stage(cmd, 'A')['reply']['sha256']
            cmd('apply')
            cmd('confirm')
            self.stage(cmd, 'A', version=2, name='trial')
            self.check(cmd('apply'), 'A/api/ota/trial', version=2)
            self.assertIn('error', self.stage(cmd, 'A', name='replacement'))
        with self.host() as cmd:
            self.check(cmd('status'), 'A/api/ota/trial', version=2)
        with self.host() as cmd:
            self.check(cmd('status'), 'A/api/ota/page')
            self.assertEqual(self.stage(cmd, 'A')['reply']['sha256'], digest)

    def test_static_read_in_progress_does_not_return_bytes_from_an_expired_route(self):
        with self.host() as cmd:
            self.stage(cmd, 'A')
            self.check(cmd('apply'), 'A/api/ota/page')
            cmd('confirm')
            changed = cmd('switchDuringRead', self.url('B'))
            self.assertIsNone(changed['reply'])
            self.check(changed, None)
            self.check(cmd('set', self.url('A'), '/api'), 'A/api/ota/page')
            returned = cmd('switchDuringRead', self.url('B'), self.url('A'))
            self.assertIsNone(returned['reply'])
            self.check(returned, 'A/api/ota/page')

    def test_truncated_cached_index_falls_back_to_embedded_on_disk_and_after_restart(self):
        with self.host() as cmd:
            self.stage(cmd, 'A')
            self.check(cmd('apply'), 'A/api/ota/page')
            active = cmd('confirm')
            next(self.root.rglob('index.html')).write_bytes(b'')
            self.check_page(active, None)
            self.check(cmd('status'), None)
            self.assertFalse(cmd('confirm')['reply']['confirmed'])
        with self.host() as cmd:
            self.check(cmd('status'), None)
            self.assertIn('error', self.stage(cmd, 'A', name='replacement'))
            self.assertEqual(self.stage(cmd, 'A')['pending'], 1)
            self.check(cmd('apply'), 'A/api/ota/page')

    def test_same_digest_cache_repair_restores_the_old_directory_on_commit_failure(self):
        with self.host() as cmd:
            self.stage(cmd, 'A')
            cmd('apply')
            index = next(self.root.rglob('index.html'))
            index.write_bytes(b'')
            asset = index.with_name('asset.css')
            asset.write_bytes(b'old asset')
            record = next(self.root.rglob('ota_state.json'))
            before = record.read_bytes()
            blocked = record.with_name('ota_state.json.tmp')
            blocked.mkdir()
            try:
                self.assertIn('error', self.stage(cmd, 'A'))
            finally:
                blocked.rmdir()
            self.assertEqual(record.read_bytes(), before)
            self.assertTrue(asset.is_file())
            self.assertEqual(asset.read_bytes(), b'old asset')
            self.check(cmd('status'), None)
            self.assertEqual(self.stage(cmd, 'A')['pending'], 1)
            self.check(cmd('apply'), 'A/api/ota/page')

    def test_pending_activation_mid_download_cannot_mix_old_files_with_new_digest(self):
        server = self.servers['A']
        server.started.clear()
        server.resume.clear()
        with self.host() as cmd:
            original = self.stage(cmd, 'A')['reply']
            self.stage(cmd, 'A', name='delay', delayed=True)
            try:
                self.assertTrue(server.started.wait(5))
                self.check(cmd('apply'), 'A/api/ota/page')
                cmd('confirm')
            finally:
                server.resume.set()
            self.assertIn('error', cmd('finish'))
            self.assertEqual(cmd('status')['pending'], 0)
            self.assertEqual(self.stage(cmd, 'A')['reply']['sha256'], original['sha256'])
        with self.host() as cmd:
            self.check(cmd('status'), 'A/api/ota/page')

    def test_cold_boot_rolls_back_to_last_confirmed_version_and_digest(self):
        with self.host() as cmd:
            digest = self.stage(cmd, 'A')['reply']['sha256']
            cmd('apply')
            cmd('confirm')
            self.stage(cmd, 'A', version=2, name='unconfirmed')
        for _ in range(2):
            with self.host() as cmd:
                self.check(cmd('status'), 'A/api/ota/unconfirmed', version=2)
        with self.host() as cmd:
            self.check(cmd('status'), 'A/api/ota/page')
            self.assertEqual(self.stage(cmd, 'A')['reply']['sha256'], digest)


if __name__ == '__main__':
    unittest.main()

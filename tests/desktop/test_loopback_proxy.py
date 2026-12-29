"""Run on Windows with python tests/desktop/test_loopback_proxy.py -v."""

import http.client
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
CSC = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def compile_host(directory, bundle=None):
    src = ROOT / "desktop/src"
    exe = Path(directory) / "ProxyHost.exe"
    subprocess.run([
        str(CSC), "/nologo", "/target:exe", "/platform:x64", "/out:" + str(exe),
        "/reference:System.Net.Http.dll", "/reference:System.Web.Extensions.dll",
        "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll",
        *([] if bundle is None else [f"/resource:{bundle},web-dist.zip"]),
        str(src / "ServerConfigStore.cs"), str(src / "LocalProxyServer.cs"),
        str(src / "DesktopOtaManager.cs"), str(Path(__file__).with_name("ProxyHost.cs")),
    ], check=True, timeout=40)
    return exe


class Recorder(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.records.append((self.path, self.headers, body))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


@unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework compiler is required")
class LoopbackProxyTest(unittest.TestCase):
    def start_backend(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
        server.records = []
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.one, self.two = self.start_backend(), self.start_backend()
        self.host = subprocess.Popen(
            [str(compile_host(folder.name)), folder.name], text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        self.addCleanup(self.stop_host)

    def stop_host(self):
        self.host.stdin.close()
        try:
            self.host.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.host.kill()
            self.host.wait()
        self.host.stdout.close()

    def select(self, server, prefix="/api"):
        self.host.stdin.write(f"{server.server_port}\t{prefix}\n")
        self.host.stdin.flush()
        reply = json.loads(self.host.stdout.readline())
        url = urlsplit(reply["url"])
        self.assertEqual(url.hostname, "127.0.0.1")
        self.proxy_port = url.port
        return reply["config"]["RouteId"]

    def send(self, route):
        conn = http.client.HTTPConnection("127.0.0.1", self.proxy_port, timeout=4)
        try:
            conn.request("POST", "/api/agent/runs", b"synthetic", {
                "Authorization": "Bearer mock-token", "Idempotency-Key": "synthetic-id",
                "X-Dreamina-Route": route,
            })
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()

    def test_a_queued_request_never_uses_another_server_or_prefix(self):
        first = self.select(self.one)
        self.assertEqual(self.send(first), 200)
        second = self.select(self.two)
        self.assertEqual(self.send(first), 409)
        self.assertEqual(self.two.records, [])
        self.assertEqual(self.send(second), 200)
        self.assertEqual(self.select(self.two), second)
        direct = self.select(self.two, "")
        self.assertEqual(self.send(second), 409)
        self.assertEqual(self.send(direct), 200)
        self.assertEqual([path for path, _, _ in self.two.records], ["/api/agent/runs", "/agent/runs"])
        for _, headers, body in self.one.records + self.two.records:
            self.assertIsNone(headers.get("X-Dreamina-Route"))
            self.assertEqual(headers.get("Idempotency-Key"), "synthetic-id")
            self.assertEqual(headers.get("Authorization"), "Bearer mock-token")
            self.assertEqual(body, b"synthetic")


if __name__ == "__main__":
    unittest.main()

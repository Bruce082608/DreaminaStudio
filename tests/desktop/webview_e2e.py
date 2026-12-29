"""Offline Windows WebView2 smoke test. Requires installed x64 WebView2,
an existing desktop SDK cache, and dist/ built with npm run build.
The hidden form, web profile, settings and downloads live only for this run.
Both local backends reject every submission. No account or generation provider is used.

    python tests/desktop/webview_e2e.py --sdk desktop/.cache/webview2
"""

import argparse
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from test_loopback_proxy import CSC, ROOT


# Two 1px GIF fixtures with different colours, no codecs or external media needed.
def fixture_media(account):
    colour = "ee0000" if account == "alice" else "0000ee"
    return bytes.fromhex(f"47494638396101000100800000{colour}0000002c00000000010001000002024401003b")


def compile_host(folder, sdk):
    if os.name != "nt" or not CSC.exists():
        raise RuntimeError("Windows x64 .NET Framework compiler required")
    bundle = folder / "web-dist.zip"
    dist = ROOT / "dist"
    if not (dist / "index.html").exists():
        raise RuntimeError("Run npm run build first")
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for f in dist.rglob("*"):
            name = f.relative_to(dist).as_posix()
            if f.is_file() and not re.search(r"^downloads/|\.map$|^assets/auth-wallpaper-[\w-]+\.mp4$", name):
                archive.write(f, name)
    libs = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]
    for name in [*libs, "WebView2Loader.dll"]:
        shutil.copyfile(sdk / name, folder / name)
    src = ROOT / "desktop/src"
    exe = folder / "WebViewHost.exe"
    compiled = subprocess.run([
        str(CSC), "/nologo", "/utf8output", "/codepage:65001", "/platform:x64", "/target:exe", "/out:" + str(exe),
        "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
        "/reference:System.Net.Http.dll", "/reference:System.Web.Extensions.dll",
        "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll",
        *["/reference:" + name for name in libs], f"/resource:{bundle},web-dist.zip",
        *[str(src / f"{name}.cs") for name in (
            "MainWindow", "ServerConfigStore", "LocalProxyServer", "DesktopOtaManager",
            "DesktopUpdateManager", "LocalDevUpdater", "MediaDownload",
        )],
        str(Path(__file__).with_name("WebViewHost.cs").resolve()),
    ], capture_output=True, cwd=folder, timeout=35, creationflags=subprocess.CREATE_NO_WINDOW)
    if compiled.returncode:
        raise RuntimeError((compiled.stdout + compiled.stderr).decode("utf8", errors="replace"))
    return exe


class Backend(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        self.respond(self.rfile.read(int(self.headers.get("Content-Length", "0"))))

    def do_GET(self):
        self.respond()

    def respond(self, payload=None):
        path = urlsplit(self.path).path
        account = self.server.account
        bearer = self.headers.get("Authorization", "")
        self.server.requests.append((self.command, path, bearer, self.headers.get("X-Dreamina-Route")))
        user = {"id": "desktop-user", "name": account, "email": "qa@example.test",
                "role": "user", "status": "active", "creditBalance": 500}
        session = {"token": "local-" + account, "user": user}

        def run(suffix):
            url = f"/api/outputs/{account}{suffix}.gif"
            return {"id": "media", "idea": "local", "creationMode": "single", "taskType": "text2image",
                    "mediaType": "image", "status": "completed", "stage": "completed", "createdAt": 1,
                    "updatedAt": 1, "scenes": [{"status": "completed", "mediaUrls": [url]}], "finalVideoUrl": url}

        preview = run("-preview")
        group = {"kind": "folder", "id": "folder:unfiled", "title": "local", "system": True,
                 "time": 1, "shotCount": 1, "counts": {"completed": 1, "active": 0, "failed": 0},
                 "downloadCount": 1, "plans": [], "covers": [preview], "runs": [preview]}
        responses = {
            "/health": {"status": "ok"}, "/auth/login": session, "/auth/me": user, "/auth/refresh": session,
            "/notifications": [], "/agent/runs": [], "/agent/assets": [], "/billing/me": {"balance": 500},
            "/agent/history": {"items": [dict(group, summaryOnly=True)], "counts": {"all": 1, "single": 1}, "total": 1},
            "/agent/history/group": dict(group, total=1), "/agent/runs/media": run(""),
            "/agent/folders": {"folders": [{"key": group["id"], "name": group["title"], "system": True,
                                            "runCount": 1}], "unfiledKey": group["id"]},
            "/models/availability": {"enabled": {}, "defaultVideoModel": "seedance2.0fast"},
            "/submission-control": {"paused": False},
            "/studio-agent/conversations": [],
        }
        submission = self.command == "POST" and path == "/agent/runs"
        director = self.command == "POST" and path == "/studio-agent/chat"
        if director:
            self.server.turns.append(json.loads(payload))
            mime, body = "text/event-stream", b'data: {"type":"start","messageId":"reply"}\n\n'
            if len(self.server.turns) > 1:
                body += b'data: {"type":"finish","finishReason":"stop"}\n\ndata: [DONE]\n\n'
        elif submission:
            self.server.submissions.append((self.headers.get("Idempotency-Key"), json.loads(payload)))
            mime, body = "application/json", json.dumps({"detail": "请确认任务状态"}).encode()
        elif path in ("/agent/events", "/notifications/stream"):
            mime, body = "text/event-stream", b": heartbeat\n\n"
        elif path.startswith("/outputs/"):
            mime, body = "image/gif", fixture_media(account)
        else:
            mime, body = "application/json", json.dumps(responses.get(path, {})).encode()
        self.send_response(409 if submission else 200)
        if director:
            self.send_header("x-vercel-ai-ui-message-stream", "v1")
        if submission:
            retired = account == "bob" and len(self.server.submissions) == 2
            self.send_header("X-Dreamina-Retired-Key", "1" if retired else "0")
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextlib.contextmanager
def backend(account):
    with ThreadingHTTPServer(("127.0.0.1", 0), Backend) as server:
        server.requests = []
        server.submissions = []
        server.turns = []
        server.account = account
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(2)


def check_requests(server, logins):
    expected = "Bearer local-" + server.account
    requests = server.requests
    for method, path, bearer, route in requests:
        if route is not None or path == "/qa-stale" or (bearer and bearer != expected):
            raise AssertionError(f"Wrong routing or session: {server.account} {method} {path}")
        if method == "POST" and path in ("/agent/runs", "/studio-agent/chat") and bearer != expected:
            raise AssertionError("Missing authorization on submission")
        if method == "POST" and path not in ("/auth/login", "/auth/refresh", "/agent/runs", "/studio-agent/chat"):
            raise AssertionError(f"Unexpected write: {server.account} {path}")
        if path.startswith("/outputs/") and not path.startswith(f"/outputs/{server.account}"):
            raise AssertionError(f"Wrong media: {server.account} {path}")
    login_requests = [req for req in requests if req[1] == "/auth/login"]
    if login_requests != [("POST", "/auth/login", "", None)] * logins:
        raise AssertionError(f"Unexpected login count for {server.account}")
    if requests.count(("GET", "/agent/history", expected, None)) < 2:
        raise AssertionError(f"History not recovered for {server.account}")
    for method, path in [("POST", "/auth/refresh"), ("GET", "/agent/runs/media"),
                         ("GET", f"/outputs/{server.account}.gif")]:
        if (method, path, expected, None) not in requests:
            raise AssertionError(f"Missing authenticated request: {server.account} {method} {path}")
    print(f"{server.account}: {len(requests)} requests, {logins} login(s), isolated session and media")


def check_submissions(a, b):
    if len(a.submissions) != 2 or len(b.submissions) != 3:
        raise AssertionError("Expected exactly five deliberate clicks across both services")
    (a_first, payload), (a_return, _) = a.submissions
    (b_first, _), (b_reload, _), (b_new, _) = b.submissions
    if not (a_first == a_return and b_first == b_reload and len({a_first, b_first, b_new}) == 3):
        raise AssertionError("Retry key lost on reload, shared across servers or reused after retirement")
    if payload.get("idea") != "shared prompt" or any(
            not key or body != payload for key, body in a.submissions + b.submissions):
        raise AssertionError("Expected identical generation parameters and nonempty keys")
    print("Five explicit submissions, two ordinary retries, three independent keys; no provider calls")
    if len(a.turns) != 3 or b.turns:
        raise AssertionError("Unexpected director submission count or destination")
    first, retry, fresh = a.turns
    if first != retry or first["id"] != fresh["id"] or first["messageId"] == fresh["messageId"]:
        raise AssertionError("Director retry changed its turn or a new turn reused a completed one")
    for turn in a.turns:
        message, = turn["messages"]
        if not turn["messageId"] or message["id"] != turn["messageId"] or message["role"] != "user":
            raise AssertionError("Mismatched director turn")
    print("Director reused one unconfirmed turn and released it after the terminal event")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sdk", type=Path, default=ROOT / "desktop/.cache/webview2")
    args = parser.parse_args()
    with (tempfile.TemporaryDirectory(prefix="dreamina-webview-") as tmp,
          backend("alice") as a, backend("bob") as b, socket.socket() as blocked):
        folder = Path(tmp)
        exe = compile_host(folder, args.sdk)
        # Bind but do not listen, so the background network proxy cannot connect to another service.
        blocked.bind(("127.0.0.1", 0))
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "WINDIR", "SYSTEMROOT", "SYSTEMDRIVE", "PATH", "TEMP", "TMP", "PROGRAMDATA", "PROGRAMFILES",
            "PROGRAMFILES(X86)", "PROGRAMW6432", "LOCALAPPDATA", "APPDATA", "USERPROFILE",
        }}
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
            '--disable-background-networking --disable-component-update --disable-sync --disable-gpu '
            '--disable-default-apps --no-first-run --disable-domain-reliability --disable-background-timer-throttling '
            f'--proxy-server=http://127.0.0.1:{blocked.getsockname()[1]} --proxy-bypass-list=127.0.0.1 '
            '--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"'
        )
        started = time.perf_counter()
        proc = subprocess.run(
            [str(exe), str(folder / "app"), str(a.server_port), str(b.server_port)],
            cwd=folder, env=env, timeout=55, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        print((proc.stdout + proc.stderr).decode("utf8", errors="replace").strip().replace("\r\n", "\n"), flush=True)
        proc.check_returncode()
        if b"HOST_COMPLETE" not in proc.stdout:
            raise AssertionError("Host did not complete")
        check_requests(a, 2)
        check_requests(b, 1)
        check_submissions(a, b)
        files = {f.name: f.read_bytes() for f in (folder / "app/downloads").iterdir()}
        if files != {"local.gif": fixture_media("alice"), "local_1.gif": fixture_media("bob")}:
            raise AssertionError(f"Unexpected downloads: {list(files)}")
        print(f"PASS: verified both downloads and no partial files in {time.perf_counter() - started:.2f}s")


if __name__ == "__main__":
    main()

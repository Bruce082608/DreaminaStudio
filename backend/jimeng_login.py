"""Browser login helper consumed by ``jimeng login``.

The bundled CLI looks for ``jimeng_login.py`` in its working directory.  The
account-pool service copies this file into each account's isolated home before
starting a login.  It intentionally uses only the Python standard library so
the production runner does not need Selenium or Playwright.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit


LOGIN_URL = "https://jimeng.jianying.com/ai-tool/home/"
CHROME_PROFILE_LOCKS = ("SingletonLock", "SingletonSocket", "SingletonCookie")
BROWSER_CONTEXT_COOKIE_NAMES = frozenset(
    {
        "_tea_web_id",
        "fpk1",
        "passport_csrf_token",
        "passport_csrf_token_default",
        "s_v_web_id",
        "ttwid",
        "uifid",
        "uifid_temp",
        "x-web-secsdk-uid",
    }
)


def find_chrome() -> Optional[str]:
    configured = os.getenv("CHROME_PATH", "").strip()
    candidates = [
        configured,
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
        shutil.which("chrome") or "",
        str(Path(os.getenv("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe"),
        str(Path(os.getenv("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe"),
        str(Path(os.getenv("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"),
        str(Path(os.getenv("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    return None


def _profile_lock_target_is_live(target: str) -> bool:
    try:
        owner_host, owner_pid_text = target.rsplit("-", 1)
        owner_pid = int(owner_pid_text)
    except (AttributeError, TypeError, ValueError):
        return False
    if owner_host != socket.gethostname() or owner_pid <= 0:
        return False
    try:
        os.kill(owner_pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def clear_stale_profile_locks(profile_dir: Path) -> None:
    """Remove Chromium singleton locks only when no live owner remains."""
    lock_file = profile_dir / "SingletonLock"
    if lock_file.is_symlink():
        try:
            lock_target = os.readlink(lock_file)
        except OSError:
            lock_target = ""
        if _profile_lock_target_is_live(lock_target):
            raise RuntimeError("Chrome profile is already in use by an active login process")
    for name in CHROME_PROFILE_LOCKS:
        candidate = profile_dir / name
        try:
            candidate.unlink()
        except FileNotFoundError:
            pass


def chrome_error_tail(log_file: Path) -> str:
    try:
        lines = [
            line.strip()
            for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
    except OSError:
        return ""
    return (lines[-1] if lines else "")[:500]


def http_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=2) as response:
        return json.loads(response.read().decode("utf-8"))


def receive_exact(connection: socket.socket, length: int) -> bytes:
    chunks: list[bytes] = []
    remaining = length
    while remaining:
        chunk = connection.recv(remaining)
        if not chunk:
            raise ConnectionError("Chrome DevTools connection closed")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


class WebSocket:
    def __init__(self, url: str) -> None:
        parsed = urlsplit(url)
        if parsed.scheme != "ws" or not parsed.hostname:
            raise ValueError("Unsupported Chrome DevTools WebSocket URL")
        self.connection = socket.create_connection(
            (parsed.hostname, parsed.port or 80),
            timeout=5,
        )
        self.connection.settimeout(10)
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        path = parsed.path or "/"
        if parsed.query:
            path += f"?{parsed.query}"
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port or 80}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"Origin: http://{parsed.hostname}:{parsed.port or 80}\r\n\r\n"
        )
        self.connection.sendall(request.encode("ascii"))
        response = bytearray()
        while b"\r\n\r\n" not in response:
            response.extend(self.connection.recv(4096))
            if len(response) > 65536:
                raise ConnectionError("Invalid Chrome DevTools handshake")
        if not bytes(response).startswith(b"HTTP/1.1 101"):
            raise ConnectionError("Chrome rejected the DevTools WebSocket handshake")
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if expected.lower() not in bytes(response).decode("latin-1", errors="ignore").lower():
            raise ConnectionError("Chrome DevTools handshake validation failed")

    def close(self) -> None:
        try:
            self.send(b"", opcode=8)
        except OSError:
            pass
        self.connection.close()

    def send(self, payload: bytes, *, opcode: int = 1) -> None:
        mask = secrets.token_bytes(4)
        length = len(payload)
        header = bytearray([0x80 | opcode])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        self.connection.sendall(bytes(header) + masked)

    def receive_text(self) -> str:
        fragments: list[bytes] = []
        while True:
            first, second = receive_exact(self.connection, 2)
            final = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", receive_exact(self.connection, 2))[0]
            elif length == 127:
                length = struct.unpack("!Q", receive_exact(self.connection, 8))[0]
            mask = receive_exact(self.connection, 4) if masked else b""
            payload = receive_exact(self.connection, length)
            if mask:
                payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
            if opcode == 8:
                raise ConnectionError("Chrome closed the DevTools connection")
            if opcode == 9:
                self.send(payload, opcode=10)
                continue
            if opcode in {0, 1}:
                fragments.append(payload)
            if final and fragments:
                return b"".join(fragments).decode("utf-8", errors="replace")


class CdpClient:
    def __init__(self, websocket_url: str) -> None:
        self.websocket = WebSocket(websocket_url)
        self.next_id = 1

    def close(self) -> None:
        self.websocket.close()

    def call(self, method: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        request_id = self.next_id
        self.next_id += 1
        self.websocket.send(
            json.dumps(
                {"id": request_id, "method": method, "params": params or {}},
                separators=(",", ":"),
            ).encode("utf-8")
        )
        while True:
            response = json.loads(self.websocket.receive_text())
            if response.get("id") != request_id:
                continue
            if response.get("error"):
                raise RuntimeError(str(response["error"].get("message") or response["error"]))
            return response.get("result") or {}


def find_page_target(port: int) -> Optional[dict[str, Any]]:
    try:
        targets = http_json(f"http://127.0.0.1:{port}/json/list")
    except Exception:
        return None
    pages = [item for item in targets if item.get("type") == "page" and item.get("webSocketDebuggerUrl")]
    if not pages:
        return None

    def priority(item: dict[str, Any]) -> tuple[int, str]:
        url = str(item.get("url") or "").lower()
        # 即梦主页会把扫码登录放在新开的抖音 OAuth 页面中。该页面
        # 出现后必须优先连接它，才能把真正的二维码回传到管理后台。
        if "open.douyin.com/platform/oauth" in url:
            return (0, url)
        if any(marker in url for marker in ("/oauth/", "/passport/", "/login", "/auth")):
            return (1, url)
        if "jimeng.jianying.com" in url:
            return (2, url)
        return (3, url)

    return min(pages, key=priority)


def click_visible_text(client: CdpClient, label: str) -> bool:
    """Click an exact visible label with a browser-trusted mouse event."""
    serialized_label = json.dumps(label, ensure_ascii=True)
    probe = client.call(
        "Runtime.evaluate",
        {
            "returnByValue": True,
            "expression": f"""
                (() => {{
                  const expectedText = {serialized_label};
                  const seen = new Set();
                  const candidates = [...document.querySelectorAll('button, a, [role="button"], [role="menuitem"], div, span')]
                    .filter((node) => (node.innerText || node.textContent || '').trim() === expectedText)
                    .map((node) => node.closest('button, a, [role="button"], [role="menuitem"]') || node)
                    .filter((node) => {{
                      if (seen.has(node)) return false;
                      seen.add(node);
                      const rect = node.getBoundingClientRect();
                      const style = getComputedStyle(node);
                      return rect.width > 8 && rect.height > 8
                        && style.display !== 'none'
                        && style.visibility !== 'hidden'
                        && Number(style.opacity) > 0;
                    }})
                    .map((node) => {{
                      const rect = node.getBoundingClientRect();
                      return {{
                        x: rect.left + rect.width / 2,
                        y: rect.top + rect.height / 2,
                        area: rect.width * rect.height,
                        interactive: node.matches('button, a, [role="button"], [role="menuitem"]'),
                      }};
                    }})
                    .sort((a, b) => Number(b.interactive) - Number(a.interactive) || a.area - b.area);
                  return candidates[0] || null;
                }})()
            """,
        },
    )
    point = ((probe.get("result") or {}).get("value"))
    if not isinstance(point, dict):
        return False
    x = float(point.get("x") or 0)
    y = float(point.get("y") or 0)
    if x <= 0 or y <= 0:
        return False
    client.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    client.call(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
    )
    client.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
    )
    return True


def trigger_login(client: CdpClient) -> bool:
    """Click the visible 即梦登录入口 with a browser-trusted mouse event."""
    return click_visible_text(client, "登录")


def advance_login_flow(client: CdpClient) -> Optional[str]:
    """Advance the current visible step of 即梦's multi-step login flow."""
    for label in ("同意", "抖音登录", "登录"):
        if click_visible_text(client, label):
            return label
    return None


def save_screenshot(client: CdpClient, screenshot_file: Optional[Path]) -> bool:
    if screenshot_file is None:
        return False
    qr_probe = client.call(
        "Runtime.evaluate",
        {
            "returnByValue": True,
            "expression": """
                (() => {
                  const candidates = [...document.querySelectorAll('canvas, img, svg')]
                    .map((node) => {
                      const rect = node.getBoundingClientRect();
                      const style = getComputedStyle(node);
                      if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return null;
                      if (rect.width < 120 || rect.height < 120 || rect.width > 420 || rect.height > 420) return null;
                      const ratio = rect.width / rect.height;
                      if (ratio < 0.88 || ratio > 1.12) return null;
                      const src = node.getAttribute('src') || '';
                      const ownContext = `${node.id || ''} ${node.getAttribute('alt') || ''} ${node.className?.baseVal || node.className || ''}`;
                      const parent = node.parentElement;
                      const parentContext = parent
                        ? `${parent.id || ''} ${parent.className?.baseVal || parent.className || ''}`
                        : '';
                      const explicitQr = /qr|qrcode|二维码/i.test(`${ownContext} ${parentContext}`);
                      const embeddedPng = node.tagName === 'IMG' && /^data:image\/png;base64,/i.test(src);
                      const squareCanvas = node.tagName === 'CANVAS';
                      if (!explicitQr && !embeddedPng && !squareCanvas) return null;
                      let score = Math.min(rect.width, rect.height);
                      if (explicitQr) score += 1600;
                      if (embeddedPng) score += 2400;
                      if (squareCanvas) score += 500;
                      if (node.tagName.toLowerCase() === 'svg') score -= 300;
                      return { x: rect.left + scrollX, y: rect.top + scrollY, width: rect.width, height: rect.height, score };
                    })
                    .filter(Boolean)
                    .sort((a, b) => b.score - a.score);
                  return candidates[0] || null;
                })()
            """,
        },
    )
    qr_rect = ((qr_probe.get("result") or {}).get("value"))
    if not (
        isinstance(qr_rect, dict)
        and float(qr_rect.get("width") or 0) > 0
        and float(qr_rect.get("height") or 0) > 0
    ):
        return False
    padding = 18
    screenshot_params: dict[str, Any] = {
        "format": "png",
        "fromSurface": True,
        "captureBeyondViewport": True,
        "clip": {
            "x": max(float(qr_rect.get("x") or 0) - padding, 0),
            "y": max(float(qr_rect.get("y") or 0) - padding, 0),
            "width": max(float(qr_rect.get("width") or 0) + padding * 2, 160),
            "height": max(float(qr_rect.get("height") or 0) + padding * 2, 160),
            "scale": 2,
        },
    }
    result = client.call("Page.captureScreenshot", screenshot_params)
    encoded = result.get("data")
    if not encoded:
        return False
    screenshot_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = screenshot_file.with_suffix(".tmp")
    temporary.write_bytes(base64.b64decode(encoded))
    temporary.replace(screenshot_file)
    return True


def find_session_cookie(client: CdpClient) -> Optional[str]:
    try:
        cookies = client.call("Network.getAllCookies").get("cookies") or []
    except RuntimeError:
        cookies = client.call("Storage.getCookies").get("cookies") or []
    for preferred_name in ("sessionid", "sessionid_ss"):
        for cookie in cookies:
            domain = str(cookie.get("domain") or "")
            if cookie.get("name") == preferred_name and "jianying.com" in domain:
                value = str(cookie.get("value") or "").strip()
                if value:
                    return value
    return None


def save_browser_cookie_context(client: CdpClient, output_file: Path) -> list[str]:
    try:
        cookies = client.call("Network.getAllCookies").get("cookies") or []
    except RuntimeError:
        cookies = client.call("Storage.getCookies").get("cookies") or []
    selected = {}
    for cookie in cookies:
        name = str(cookie.get("name") or "")
        domain = str(cookie.get("domain") or "").lower().lstrip(".")
        value = str(cookie.get("value") or "")
        is_jianying_domain = domain == "jianying.com" or domain.endswith(".jianying.com")
        if name in BROWSER_CONTEXT_COOKIE_NAMES and is_jianying_domain and value:
            selected[name] = value
    if not selected:
        return []

    output_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_file.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"cookies": selected}, separators=(",", ":")),
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(output_file)
    return sorted(selected)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug-port", type=int, default=9333)
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    chrome = find_chrome()
    if not chrome:
        print("Chrome or Chromium was not found", file=sys.stderr)
        return 2

    profile_dir = Path(
        os.getenv("JIMENG_LOGIN_PROFILE_DIR", str(Path.home() / ".jimeng-login-profile"))
    ).expanduser().resolve()
    screenshot_value = os.getenv("JIMENG_LOGIN_SCREENSHOT_FILE", "").strip()
    screenshot_file = Path(screenshot_value).expanduser().resolve() if screenshot_value else None
    cookie_context_value = os.getenv("JIMENG_BROWSER_COOKIES_FILE", "").strip()
    cookie_context_file = (
        Path(cookie_context_value).expanduser().resolve()
        if cookie_context_value
        else None
    )
    profile_dir.mkdir(parents=True, exist_ok=True)
    try:
        clear_stale_profile_locks(profile_dir)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 5
    if screenshot_file:
        screenshot_file.unlink(missing_ok=True)

    browser_log_file = profile_dir.parent / "chrome-login.log"
    browser_log_file.unlink(missing_ok=True)

    command = [
        chrome,
        f"--remote-debugging-port={args.debug_port}",
        "--remote-allow-origins=*",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-dev-shm-usage",
        "--window-size=1200,900",
    ]
    if args.headless:
        command.append("--headless=new")
    if os.name != "nt":
        command.append("--no-sandbox")
    command.append(LOGIN_URL)

    browser_log = browser_log_file.open("wb")
    try:
        os.chmod(browser_log_file, 0o600)
    except OSError:
        pass
    try:
        browser = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=browser_log)
    except Exception:
        browser_log.close()
        raise
    timeout_seconds = max(60, int(os.getenv("JIMENG_LOGIN_TIMEOUT_SECONDS", "300")))
    deadline = time.monotonic() + timeout_seconds
    client: Optional[CdpClient] = None
    connected_target_id: Optional[str] = None
    try:
        while time.monotonic() < deadline:
            if browser.poll() is not None:
                browser_log.flush()
                detail = chrome_error_tail(browser_log_file)
                message = "Chrome closed before login completed"
                if detail:
                    message = f"{message}: {detail}"
                print(message, file=sys.stderr)
                return 3
            try:
                target = find_page_target(args.debug_port)
                target_id = str(target.get("id") or "") if target else ""
                if target is None:
                    time.sleep(1)
                    continue
                if client is None or target_id != connected_target_id:
                    if client is not None:
                        try:
                            client.close()
                        except Exception:
                            pass
                    client = CdpClient(str(target["webSocketDebuggerUrl"]))
                    client.call("Page.enable")
                    client.call("Network.enable")
                    connected_target_id = target_id
                target_url = str(target.get("url") or "")
                if "jimeng.jianying.com" in target_url:
                    advance_login_flow(client)
                try:
                    save_screenshot(client, screenshot_file)
                except Exception:
                    # The OAuth popup can briefly report a zero-sized viewport
                    # while it is being created. Cookie detection must continue
                    # even when that particular screenshot frame is unavailable.
                    pass
                sessionid = find_session_cookie(client)
                if sessionid:
                    if cookie_context_file:
                        save_browser_cookie_context(client, cookie_context_file)
                    print(f"sessionid: {sessionid}", flush=True)
                    return 0
            except Exception:
                if client is not None:
                    try:
                        client.close()
                    except Exception:
                        pass
                    client = None
                    connected_target_id = None
            time.sleep(1.5)
        print("Login timed out before a valid session was detected", file=sys.stderr)
        return 4
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if browser.poll() is None:
            browser.terminate()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.kill()
                browser.wait(timeout=5)
        browser_log.close()


if __name__ == "__main__":
    raise SystemExit(main())

"""Check the actual ASGI server access-log shape with synthetic loopback requests."""
import asyncio
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn

from backend import app_config, auth, main
from backend.routes import ops_routes


class AccessLogPrivacyTest(unittest.IsolatedAsyncioTestCase):
    async def test_signed_download_and_history_query_keep_status_but_no_query_values(self):
        key = b"local-access-log-test-only"
        with (
            tempfile.TemporaryDirectory() as tmp,
            socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener,
            patch.object(app_config, "OUTPUTS_DIR", Path(tmp)),
            patch.object(auth, "output_url_signing_key", return_value=key),
            patch.object(ops_routes, "output_url_signing_key", return_value=key),
            self.assertLogs("uvicorn.access", level="INFO") as access,
        ):
            (Path(tmp) / "test.mp4").write_bytes(b"verified")
            url = auth.sign_output_url("/api/outputs/test.mp4").removeprefix("/api")
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(
                main.app, host="127.0.0.1", port=port, log_config=None, access_log=True,
                lifespan="off", http="h11", ws="none",
            ))
            serving = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                for _ in range(500):
                    if server.started or serving.done():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(server.started)
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                    valid = await client.get(url)
                    self.assertEqual((valid.status_code, valid.content), (200, b"verified"))
                    invalid = await client.get(url + "-wrong")
                    self.assertEqual(invalid.status_code, 403)
                    denied = await client.get("/agent/history?q=private-search-phrase")
                    self.assertIn(denied.status_code, (401, 403))
            finally:
                server.should_exit = True
                await asyncio.wait_for(serving, timeout=5)
        messages = "\n".join(access.output)
        self.assertIn("GET /outputs/test.mp4", messages)
        self.assertIn("GET /agent/history", messages)
        self.assertIn("200", messages)
        self.assertIn("403", messages)
        self.assertNotIn("signature=", messages)
        self.assertNotIn("private-search-phrase", messages)
        self.assertNotIn(url.partition("signature=")[2], messages)

"""Exercise each paid adapter through its real streaming and publication code."""
import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.test_video_container import MP4_BYTES as CLIP
from backend import app_config, ark_provider, main, minimax_provider, provider_media, zexi_provider
from backend.generation_scheduler import GenerationAccount
from backend.model_availability import set_model_availability
from backend.provider_errors import ExternalTaskPending
from backend.schemas import Shot
from backend.test_account_pool_resilience import AccountPoolTestCase


LANES = ("ark", "minimax", "zexi")
RECEIPT = "task_1"
PREVIOUS = CLIP + b"previous"
SIGNED_URL = "https://cdn.example.test/clip.mp4?private=synthetic"


class PausedDownload(httpx.AsyncByteStream):
    def __init__(self):
        self.started = asyncio.Event()

    async def __aiter__(self):
        yield CLIP + bytes(1024 * 1024)
        self.started.set()
        await asyncio.Future()


class AtomicMediaDownloadTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.responses = []
        client = httpx.AsyncClient

        def offline(**options):
            return client(transport=httpx.MockTransport(lambda _: self.responses.pop(0)), **options)

        mocked = patch.object(httpx, "AsyncClient", offline)
        mocked.start()
        self.addCleanup(mocked.stop)

    async def receive(self, lane, folder, *, frame=False):
        if lane == "zexi":
            async with httpx.AsyncClient() as client:
                return await zexi_provider._download(
                    client, "zexi_seedance-select-2.5", RECEIPT,
                    httpx.URL(f"https://zexitongxue.com/v1/videos/{RECEIPT}/content"), folder,
                )
        options = dict(task_id=RECEIPT, output_dir=folder, shot=Shot(id="scene", prompt="test"))
        if lane == "ark":
            content = {"video_url": SIGNED_URL}
            if frame:
                content["last_frame_url"] = "https://cdn.example.test/frame.png"
            result = await ark_provider._collect_success(
                {"content": content}, model="ark_seedance2.0", resolution="720p", has_input_video=False, **options,
            )
        else:
            result = await minimax_provider._collect_success(
                {"content": {"url": SIGNED_URL}}, model="minimax_h3", resolution="768p", **options,
            )
        self.assertEqual(result.submit_id, RECEIPT)
        return Path(result.files[0])

    async def test_private_media_urls_and_redirects_never_reach_httpx_logs(self):
        for lane in ("ark", "minimax"):
            with self.subTest(lane=lane), tempfile.TemporaryDirectory() as tmp:
                self.responses = [
                    httpx.Response(302, headers={"location": "https://second.example.test/token-in-path?key=private-key"}),
                    httpx.Response(200, content=CLIP),
                    httpx.Response(200),
                ]
                with self.assertLogs("httpx", level="INFO") as logs:
                    await self.receive(lane, Path(tmp))
                    async with httpx.AsyncClient() as client:
                        await client.get("https://status.example.test/check")
                messages = "\n".join(logs.output)
                self.assertIn("status.example.test/check", messages)
                for secret in ("cdn.example.test", "private=synthetic", "token-in-path", "private-key"):
                    self.assertNotIn(secret, messages)

    async def test_private_download_does_not_silence_other_requests_during_cancellation(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertLogs("httpx", level="INFO") as logs:
            stream = PausedDownload()
            self.responses = [httpx.Response(200, stream=stream), httpx.Response(200), httpx.Response(200)]
            request = asyncio.create_task(self.receive("ark", Path(tmp)))
            try:
                await asyncio.wait_for(stream.started.wait(), timeout=3)
                async with httpx.AsyncClient() as client:
                    await client.get("https://status.example.test/during")
            finally:
                request.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await request
            async with httpx.AsyncClient() as client:
                await client.get("https://status.example.test/after")
        messages = "\n".join(logs.output)
        self.assertIn("status.example.test/during", messages)
        self.assertIn("status.example.test/after", messages)
        self.assertNotIn("private=synthetic", messages)

    async def test_bad_responses_never_replace_a_good_clip(self):
        for lane in LANES:
            for label, status, body, headers in (
                ("HTML", 200, b"<html>try again</html>", {}),
                ("empty", 200, b"", {}),
                ("partial", 206, CLIP, {"Content-Range": "bytes 0-39/4000"}),
                ("range-with-200", 200, CLIP, {"Content-Range": "bytes 0-39/4000"}),
                ("truncated", 200, CLIP, {"Content-Length": "4000"}),
                ("short-header", 200, CLIP[:12], {}),
                ("missing-media", 200, CLIP[:24], {}),
                ("missing-video-track", 200, CLIP.replace(b"vide", b"soun"), {}),
                ("short-media-box", 200, CLIP[:-7], {}),
                ("missing-data-box", 200, CLIP[:CLIP.index(b"mdat") - 4], {}),
                ("still-photo", 200, CLIP[:8] + b"avif" + CLIP[12:], {}),
                ("audio-only", 200, CLIP[:8] + b"M4A " + CLIP[12:], {}),
            ):
                with self.subTest(lane=lane, reply=label), tempfile.TemporaryDirectory() as folder:
                    target = Path(folder) / f"{lane}-{RECEIPT}.mp4"
                    target.write_bytes(PREVIOUS)
                    self.responses = [httpx.Response(status, content=body, headers=headers)]
                    with self.assertRaises(ExternalTaskPending) as caught:
                        await self.receive(lane, target.parent)
                    self.assertEqual(caught.exception.submit_id, RECEIPT)
                    self.assertTrue(target.exists())
                    self.assertEqual(target.read_bytes(), PREVIOUS)
                    self.assertEqual(list(target.parent.iterdir()), [target])

    async def test_invalid_video_never_reaches_final_name_even_if_cleanup_is_blocked(self):
        for lane in LANES:
            with self.subTest(lane=lane), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / f"{lane}-{RECEIPT}.mp4"
                self.responses = [httpx.Response(200, content=b"<html>offline</html>")]
                unlink = Path.unlink

                def locked(path, *args, **kwargs):
                    if path == target:
                        raise PermissionError("target busy")
                    return unlink(path, *args, **kwargs)

                with patch.object(Path, "unlink", locked), self.assertRaises(ExternalTaskPending):
                    await self.receive(lane, target.parent)
                self.assertFalse(target.exists())
                self.assertFalse(list(target.parent.iterdir()))

    async def test_busy_target_preserves_previous_video_and_receipt(self):
        for lane in LANES:
            with self.subTest(lane=lane), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / f"{lane}-{RECEIPT}.mp4"
                target.write_bytes(PREVIOUS)
                self.responses = [httpx.Response(200, content=CLIP)]
                with patch.object(Path, "replace", side_effect=PermissionError("target busy")):
                    with self.assertRaises(ExternalTaskPending) as caught:
                        await self.receive(lane, target.parent)
                self.assertEqual(caught.exception.submit_id, RECEIPT)
                self.assertEqual(target.read_bytes(), PREVIOUS)
                self.assertEqual(list(target.parent.iterdir()), [target])

    async def test_cancel_during_video_validation_keeps_the_last_good_file(self):
        loop = asyncio.get_running_loop()
        main_thread = threading.get_ident()
        entered = asyncio.Event()
        release = threading.Event()
        real_check = provider_media.is_mp4

        def inspect(path):
            self.assertNotEqual(threading.get_ident(), main_thread)
            loop.call_soon_threadsafe(entered.set)
            self.assertTrue(release.wait(5))
            return real_check(path)

        with tempfile.TemporaryDirectory() as folder, patch.object(provider_media, "is_mp4", inspect):
            target = Path(folder) / "clip.mp4"
            target.write_bytes(PREVIOUS)
            task = asyncio.create_task(provider_media.publish_download(httpx.Response(200, content=CLIP), target))
            started = asyncio.create_task(entered.wait())
            try:
                await asyncio.wait([task, started], timeout=5, return_when=asyncio.FIRST_COMPLETED)
                if task.done():
                    await task
                    self.fail("published before validation finished")
                self.assertTrue(entered.is_set())
                task.cancel()
            finally:
                started.cancel()
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(target.read_bytes(), PREVIOUS)
            self.assertEqual(list(target.parent.iterdir()), [target])

    async def test_cancellation_removes_only_this_downloads_temporary_file(self):
        for lane in LANES:
            with self.subTest(lane=lane), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / f"{lane}-{RECEIPT}.mp4"
                target.write_bytes(PREVIOUS)
                other = target.with_suffix(".mp4.part")
                other.write_bytes(b"another download")
                stream = PausedDownload()
                self.responses = [httpx.Response(200, stream=stream)]
                task = asyncio.create_task(self.receive(lane, target.parent))
                try:
                    await asyncio.wait_for(stream.started.wait(), timeout=3)
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                self.assertEqual(target.read_bytes(), PREVIOUS)
                self.assertEqual(set(target.parent.iterdir()), {target, other})
                self.assertEqual(other.read_bytes(), b"another download")

    async def test_second_download_can_publish_while_cancelled_writer_is_paused(self):
        for lane in LANES:
            with self.subTest(lane=lane), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / f"{lane}-{RECEIPT}.mp4"
                stream = PausedDownload()
                self.responses = [httpx.Response(200, stream=stream), httpx.Response(200, content=CLIP)]
                task = asyncio.create_task(self.receive(lane, target.parent))
                try:
                    await asyncio.wait_for(stream.started.wait(), timeout=3)
                    self.assertEqual(await self.receive(lane, target.parent), target)
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                self.assertEqual(target.read_bytes(), CLIP)
                self.assertEqual(list(target.parent.iterdir()), [target])

    async def test_bad_optional_last_frame_does_not_replace_it_or_discard_the_clip(self):
        with tempfile.TemporaryDirectory() as folder:
            frame = Path(folder) / "last_frame.png"
            frame.write_bytes(b"previous frame")
            self.responses = [httpx.Response(200, content=CLIP), httpx.Response(200, content=b"<html>error</html>")]
            video = await self.receive("ark", frame.parent, frame=True)
            self.assertEqual(video.read_bytes(), CLIP)
            self.assertEqual(frame.read_bytes(), b"previous frame")

    def test_complete_ftyp_accepts_extended_size_and_rejects_a_truncated_box(self):
        extended = b"\0\0\0\1ftyp" + (int.from_bytes(CLIP[:4], "big") + 8).to_bytes(8, "big") + CLIP[8:]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "sample.mp4"
            for data, valid in (
                (CLIP, True), (extended, True), (extended[:20], False), (CLIP[:12], False),
                (extended[:16] + b"avif" + extended[20:], False),
                (CLIP[:16] + b"heic" + CLIP[20:], False),
                (b"\0\0\0\0ftyp" + CLIP[8:], False), (CLIP[:24], False),
            ):
                with self.subTest(length=len(data), valid=valid):
                    target.write_bytes(data)
                    self.assertEqual(provider_media.is_mp4(target), valid)


class HostedResultRecoveryTest(AccountPoolTestCase):
    async def test_succeeded_without_a_download_url_keeps_the_paid_order_until_the_url_arrives(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver")
        self.addAsyncCleanup(client.aclose)
        self.scheduler.retry_base_seconds = 0.01
        for lane, model, resolution in (("ark", "ark_seedance2.0", "720p"), ("minimax", "minimax_h3", "768p")):
            with self.subTest(lane=lane):
                set_model_availability(model, True)
                self.scheduler.register_account(GenerationAccount(id=lane, backend=lane))
                calls = []
                native = httpx.AsyncClient

                def gateway(request):
                    if request.url.host == "cdn.example.test":
                        calls.append("download")
                        return httpx.Response(200, content=CLIP)
                    calls.append(request.method)
                    if request.method == "POST":
                        return httpx.Response(200, json={"task_id" if lane == "minimax" else "id": RECEIPT})
                    self.assertTrue(request.url.path.endswith("/" + RECEIPT))
                    record = {"id": RECEIPT, "status": "succeeded"}
                    if calls.count("GET") > 1:
                        record["content"] = {"url" if lane == "minimax" else "video_url": SIGNED_URL}
                    return httpx.Response(200, json={"task": record} if lane == "minimax" else record)

                def offline(**kwargs):
                    return native(transport=httpx.MockTransport(gateway), **kwargs)

                with (
                    patch.object(app_config, f"{lane.upper()}_API_KEY", "simulated-provider-key"),
                    patch.object(httpx, "AsyncClient", offline),
                ):
                    response = await client.post(
                        "/agent/runs", headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
                        json={"taskType": "text2video", "idea": "海面日出", "duration": 5, "ratio": "16:9",
                              "jimengModel": model, "resolution": resolution},
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    await self.scheduler.wait_idle(timeout=4)
                rid = response.json()["id"]
                self.assertEqual(calls, ["POST", "GET", "GET", "download"])
                self.assertEqual(self.store.get_agent_run(rid)["status"], "completed")
                self.assertEqual(self.store.list_shots(run_id=rid)[0]["externalTaskId"], RECEIPT)
                self.assertEqual([t["type"] for t in self.store.list_credit_transactions(run_id=rid)], ["debit"])

import gc
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from backend import app_config, auth, history_service, main, media_thumbs
from backend.schemas import AgentRun, AgentRunScene

HAS_FFMPEG = bool(shutil.which("ffmpeg"))


def make_video(path: Path, seconds: float = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=red:s=1280x720:d={seconds}",
                    "-pix_fmt", "yuv420p", str(path)], check=True)


def make_image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=blue:s=2048x1536",
                    "-frames:v", "1", str(path)], check=True)


def client_path(url: str) -> str:
    return url.removeprefix("/api")


class CoverImageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.outputs = Path(temp.name) / "outputs"
        self.outputs.mkdir()
        outputs_patch = patch.object(app_config, "OUTPUTS_DIR", self.outputs)
        outputs_patch.start()
        self.addCleanup(outputs_patch.stop)
        self.client = TestClient(main.app)

    def test_concurrent_requests_share_a_single_encode_and_release_unused_locks(self):
        source = self.outputs / "run" / "scene" / "clip.mp4"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"source")
        relative = source.relative_to(self.outputs).as_posix()
        started, finish = threading.Event(), threading.Event()

        def encode(_, destination):
            started.set()
            self.assertTrue(finish.wait(5))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"cover")
            return True

        with patch.object(media_thumbs, "_encode", side_effect=encode) as encoder, ThreadPoolExecutor(6) as pool:
            jobs = [pool.submit(media_thumbs.ensure_thumbnail, source, relative) for _ in range(6)]
            try:
                self.assertTrue(started.wait(5))
                for index in range(500):
                    with media_thumbs._target_lock(f"transient-thumb-{index}"):
                        pass
                gc.collect()
                self.assertTrue(media_thumbs._target_lock(str(media_thumbs.thumbnail_path(relative))).locked())
            finally:
                finish.set()
            self.assertEqual({job.result(5) for job in jobs}, {media_thumbs.thumbnail_path(relative)})
            self.assertEqual(encoder.call_count, 1)
        gc.collect()
        self.assertFalse(any(key.startswith("transient-thumb-") for key in media_thumbs._target_locks))

    def test_cover_lives_inside_the_run_folder_outside_scene_folders(self):
        self.assertEqual(media_thumbs.thumbnail_path("run-1/scene-1/final.mp4"),
                         self.outputs / "run-1" / ".thumbs" / "scene-1" / "final.mp4.jpg")
        self.assertEqual(media_thumbs.thumbnail_path("loose.png"), self.outputs / ".thumbs" / "loose.png.jpg")

    def test_cover_url_is_stable_within_a_bucket_and_only_for_local_outputs(self):
        with patch.object(app_config, "THUMB_URL_BUCKET_SECONDS", 86400), patch.object(auth.time, "time", return_value=86400 * 10 + 5):
            first = auth.sign_output_thumb_url("/api/outputs/run-1/scene-1/final.mp4?expires=1&signature=old")
        with patch.object(app_config, "THUMB_URL_BUCKET_SECONDS", 86400), patch.object(auth.time, "time", return_value=86400 * 11 - 5):
            later = auth.sign_output_thumb_url("/api/outputs/run-1/scene-1/final.mp4")
        self.assertEqual(first, later)
        self.assertTrue(first.startswith("/api/thumbs/run-1/scene-1/final.mp4?expires=1036800&"))
        self.assertIsNone(auth.sign_output_thumb_url("https://cdn.example.com/video.mp4"))
        self.assertIsNone(auth.sign_output_thumb_url("/api/outputs/../secret.mp4"))
        self.assertIsNone(auth.sign_output_thumb_url(None))

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg is required for cover images")
    def test_video_cover_is_small_cached_and_made_once(self):
        source = self.outputs / "run-1" / "scene-1" / "final.mp4"
        make_video(source)
        url = client_path(auth.sign_output_thumb_url("/api/outputs/run-1/scene-1/final.mp4"))

        with patch.object(media_thumbs, "_encode", wraps=media_thumbs._encode) as encode:
            first = self.client.get(url)
            second = self.client.get(url)

        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.headers["content-type"], "image/jpeg")
        self.assertTrue(first.content.startswith(b"\xff\xd8"))
        cache = first.headers["cache-control"]
        self.assertIn("immutable", cache)
        max_age = int(cache.split("max-age=")[1].split(",")[0])
        self.assertGreaterEqual(max_age, app_config.THUMB_URL_BUCKET_SECONDS - 5)
        self.assertEqual(second.content, first.content)
        self.assertEqual(encode.call_count, 1)
        cover = media_thumbs.thumbnail_path("run-1/scene-1/final.mp4")
        self.assertEqual(cover.stat().st_size, len(first.content))
        self.assertLessEqual(max(subprocess_size(cover)), media_thumbs.THUMB_MAX_EDGE)

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg is required for cover images")
    def test_large_image_is_scaled_down_and_short_clip_still_gets_a_frame(self):
        image = self.outputs / "run-2" / "scene-1" / "result.png"
        make_image(image)
        clip = self.outputs / "run-3" / "scene-1" / "blink.mp4"
        make_video(clip, seconds=0.04)
        for relative in ("run-2/scene-1/result.png", "run-3/scene-1/blink.mp4"):
            response = self.client.get(client_path(auth.sign_output_thumb_url("/api/outputs/" + relative)))
            self.assertEqual(response.status_code, 200, relative)
            self.assertEqual(max(subprocess_size(media_thumbs.thumbnail_path(relative))), media_thumbs.THUMB_MAX_EDGE)
        self.assertLess(media_thumbs.thumbnail_path("run-2/scene-1/result.png").stat().st_size, image.stat().st_size)

    def test_cover_and_output_signatures_do_not_open_each_other(self):
        source = self.outputs / "run-1" / "scene-1" / "final.mp4"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"video")
        thumb_query = parse_qs(urlsplit(auth.sign_output_thumb_url("/api/outputs/run-1/scene-1/final.mp4")).query)
        output_query = parse_qs(urlsplit(auth.sign_output_url("/api/outputs/run-1/scene-1/final.mp4")).query)

        original = self.client.get("/outputs/run-1/scene-1/final.mp4",
                                   params={key: value[0] for key, value in thumb_query.items()})
        cover = self.client.get("/thumbs/run-1/scene-1/final.mp4",
                                params={key: value[0] for key, value in output_query.items()})
        expired_at = int(time.time()) - 1
        expired = self.client.get("/thumbs/run-1/scene-1/final.mp4", params={
            "expires": expired_at,
            "signature": main.sign_download_path("thumbs/run-1/scene-1/final.mp4", expired_at, auth.thumb_url_signing_key()),
        })

        self.assertEqual(original.status_code, 403)
        self.assertEqual(cover.status_code, 403)
        self.assertEqual(expired.status_code, 403)

    def test_missing_source_or_encoder_returns_404_so_the_card_falls_back(self):
        missing = self.client.get(client_path(auth.sign_output_thumb_url("/api/outputs/run-9/scene-1/gone.mp4")))
        self.assertEqual(missing.status_code, 404)

        source = self.outputs / "run-1" / "scene-1" / "final.mp4"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"video")
        with patch.object(media_thumbs.shutil, "which", return_value=None):
            response = self.client.get(client_path(auth.sign_output_thumb_url("/api/outputs/run-1/scene-1/final.mp4")))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(media_thumbs.thumbnail_path("run-1/scene-1/final.mp4").exists())


def subprocess_size(path: Path) -> tuple[int, int]:
    output = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                             "-of", "csv=p=0", str(path)], check=True, capture_output=True, text=True).stdout
    width, height = output.strip().split(",")[:2]
    return int(width), int(height)


class HistorySummaryPreviewTest(unittest.TestCase):
    def summary(self, media_type, *, final=None, video=None, media=()):
        return history_service.run_summary(self.run_model(media_type, final=final, video=video, media=media))

    def run_model(self, media_type, *, final=None, video=None, media=()):
        scene = AgentRunScene(id="scene-1", number="01", time="00:00", title="Scene", prompt="p", duration=5,
                              status="completed", mediaType=media_type, videoUrl=video, mediaUrls=list(media))
        run = AgentRun(id="run-1", userId="user", userEmail="user@example.com", status="completed", stage="completed",
                       idea="idea", duration=5, style="", ratio="16:9", createdAt=1, updatedAt=1, scenes=[scene],
                       mediaType=media_type, finalVideoUrl=final)
        return run

    def test_rest_realtime_and_history_ship_the_same_cover_without_storing_it(self):
        from backend import agent_service, video_service

        run = self.run_model("video", final="/api/outputs/run-1/scene-1/final.mp4")
        cover = history_service.run_summary(run)["previewUrl"]
        visible = video_service.run_for_viewer(run)
        self.assertEqual(visible.previewUrl, cover)
        stored = agent_service.agent_run_storage_payload(visible)
        self.assertNotIn("previewUrl", stored)
        self.assertEqual(agent_service.sign_run_payload_urls(stored)["previewUrl"], cover)

        pending = visible.model_copy(update={"status": "generating", "stage": "result_ready"})
        self.assertIsNone(video_service.run_for_viewer(pending).previewUrl)
        self.assertNotIn("previewUrl", history_service.run_summary(pending))
        self.assertNotIn("previewUrl", agent_service.sign_run_payload_urls(pending.model_dump()))

    def test_video_runs_preview_the_final_video(self):
        summary = self.summary("video", final="/api/outputs/run-1/scene-1/final.mp4?expires=1&signature=x",
                               video="/api/outputs/run-1/scene-1/raw.mp4")
        self.assertTrue(summary["previewUrl"].startswith("/api/thumbs/run-1/scene-1/final.mp4?"))

    def test_image_runs_preview_their_first_image(self):
        summary = self.summary("image", final="/api/outputs/run-1/scene-1/a.png",
                               media=["/api/outputs/run-1/scene-1/b.png", "/api/outputs/run-1/scene-1/c.png"])
        self.assertTrue(summary["previewUrl"].startswith("/api/thumbs/run-1/scene-1/b.png?"))

    def test_runs_without_local_media_have_no_preview(self):
        self.assertNotIn("previewUrl", self.summary("video"))
        self.assertNotIn("previewUrl", self.summary("video", final="https://cdn.example.com/a.mp4"))


if __name__ == "__main__":
    unittest.main()

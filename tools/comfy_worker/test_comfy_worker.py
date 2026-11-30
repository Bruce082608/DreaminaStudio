"""Worker whitelist, template binding and an end-to-end job against fake HTTP services.

Run: python -m unittest discover -s tools/comfy_worker
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comfy_worker  # noqa: E402

TEMPLATES = Path(__file__).resolve().parent / "templates"
MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 32


class TemplateTest(unittest.TestCase):
    def setUp(self):
        self.manifest = comfy_worker.load_manifest(TEMPLATES)

    def params(self, **values):
        data = {"prompt": "霓虹街道的雨夜", "width": 480, "height": 832, "length": 81, "seed": 7}
        data.update(values)
        return data

    def test_text_to_video_binding(self):
        graph = comfy_worker.build_prompt(self.manifest, TEMPLATES, "wjob-1", "wan22_t2v", self.params(width=832, height=480))
        self.assertEqual(graph["20"]["inputs"]["text"], "霓虹街道的雨夜")
        self.assertEqual(graph["22"]["inputs"]["width"], 832)
        self.assertEqual(graph["22"]["inputs"]["height"], 480)
        self.assertEqual(graph["32"]["inputs"]["noise_seed"], 7)
        self.assertEqual(graph["42"]["inputs"]["filename_prefix"], "dreamina/wjob-1")
        self.assertEqual(graph["22"]["class_type"], "EmptyHunyuanLatentVideo")
        # The template on disk is untouched.
        original = json.loads((TEMPLATES / "wan22_t2v.json").read_text(encoding="utf-8"))
        self.assertEqual(original["20"]["inputs"]["text"], "")

    def test_image_to_video_binding(self):
        graph = comfy_worker.build_prompt(
            self.manifest, TEMPLATES, "wjob-2", "wan22_i2v", self.params(), image_name="dreamina/wjob-2.png",
        )
        self.assertEqual(graph["14"]["inputs"]["image"], "dreamina/wjob-2.png")
        self.assertEqual(graph["22"]["class_type"], "WanImageToVideo")

    def test_whitelist_rejects_unexpected_jobs(self):
        cases = [
            ("unknown_template", self.params(), None),
            ("wan22_t2v", self.params(width=1920, height=1080), None),
            ("wan22_t2v", self.params(length=161), None),
            ("wan22_t2v", self.params(prompt=""), None),
            ("wan22_t2v", self.params(prompt="x" * 2001), None),
            ("wan22_t2v", self.params(seed=-1), None),
            ("wan22_t2v", self.params(seed="1"), None),
            ("wan22_i2v", self.params(), None),
        ]
        for template, params, image in cases:
            with self.subTest(template=template, params=params):
                with self.assertRaises(comfy_worker.TemplateError):
                    comfy_worker.build_prompt(self.manifest, TEMPLATES, "job", template, params, image)

    def test_history_helpers(self):
        entry = {"outputs": {"42": {"images": [{"filename": "job_00001_.mp4", "subfolder": "dreamina", "type": "output"}]}}}
        self.assertEqual(comfy_worker.find_video_output(entry), ("job_00001_.mp4", "dreamina", "output"))
        failed = {"status": {"status_str": "error", "messages": [["execution_error", {
            "exception_type": "torch.OutOfMemoryError", "exception_message": "CUDA out of memory",
        }]]}}
        self.assertIn("OutOfMemoryError", comfy_worker.history_error(failed))
        with self.assertRaises(RuntimeError):
            comfy_worker.find_video_output({"outputs": {}})


class RunJobTest(unittest.TestCase):
    def test_image_job_end_to_end(self):
        calls = []
        history_polls = {"count": 0}

        def server_handler(request: httpx.Request) -> httpx.Response:
            calls.append(("server", request.method, request.url.path))
            if request.url.path.endswith("/inputs/0"):
                self.assertEqual(request.url.params["worker_id"], "pc")
                return httpx.Response(200, content=b"\x89PNG fake")
            if request.url.path.endswith("/result"):
                self.assertIn(MP4, request.content)
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(200, json={"ok": True})

        def comfy_handler(request: httpx.Request) -> httpx.Response:
            calls.append(("comfy", request.method, request.url.path))
            if request.url.path == "/upload/image":
                return httpx.Response(200, json={"name": "wjob-9.png", "subfolder": "dreamina", "type": "input"})
            if request.url.path == "/prompt":
                graph = json.loads(request.content)["prompt"]
                self.assertEqual(graph["14"]["inputs"]["image"], "dreamina/wjob-9.png")
                return httpx.Response(200, json={"prompt_id": "p-1"})
            if request.url.path == "/history/p-1":
                history_polls["count"] += 1
                if history_polls["count"] < 2:
                    return httpx.Response(200, json={})
                return httpx.Response(200, json={"p-1": {
                    "status": {"status_str": "success", "completed": True},
                    "outputs": {"42": {"images": [{"filename": "out.mp4", "subfolder": "dreamina", "type": "output"}]}},
                }})
            if request.url.path == "/history" and request.method == "POST":
                self.assertEqual(json.loads(request.content), {"delete": ["p-1"]})
                return httpx.Response(200, json={"ok": True})
            if request.url.path == "/queue":
                return httpx.Response(200, json={"queue_running": [[0, "p-1"]], "queue_pending": []})
            if request.url.path == "/view":
                return httpx.Response(200, content=MP4)
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as tmp:
            comfy_dir = Path(tmp)
            input_file = comfy_dir / "input" / "dreamina" / "wjob-9.png"
            output_file = comfy_dir / "output" / "dreamina" / "out.mp4"
            input_file.parent.mkdir(parents=True, exist_ok=True)
            output_file.parent.mkdir(parents=True, exist_ok=True)
            input_file.write_bytes(b"img")
            output_file.write_bytes(MP4)

            server = comfy_worker.ServerClient("https://studio.test/api", "token", "pc", transport=httpx.MockTransport(server_handler))
            comfy = comfy_worker.ComfyClient("http://127.0.0.1:8188", transport=httpx.MockTransport(comfy_handler))
            job = {
                "id": "wjob-9",
                "template": "wan22_i2v",
                "params": {"prompt": "猫咪回头", "width": 480, "height": 832, "length": 81, "seed": 3},
                "inputs": [{"index": 0, "kind": "image", "filename": "cat.png", "url": "/worker/jobs/wjob-9/inputs/0"}],
            }
            comfy_worker.run_job(
                job, server, comfy, comfy_worker.load_manifest(TEMPLATES), TEMPLATES,
                comfy_dir=comfy_dir, poll_seconds=0,
            )
            self.assertFalse(input_file.exists())
            self.assertFalse(output_file.exists())
        paths = [path for _, _, path in calls]
        self.assertIn("/api/worker/jobs/wjob-9/inputs/0", paths)
        self.assertIn("/prompt", paths)
        self.assertIn("/api/worker/jobs/wjob-9/result", paths)
        self.assertEqual(paths[-1], "/history")

    def test_failed_job_still_deletes_history_and_local_files(self):
        deleted_prompts = []

        def server_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/inputs/0"):
                return httpx.Response(200, content=b"\x89PNG fake")
            return httpx.Response(200, json={"ok": True})

        def comfy_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/upload/image":
                return httpx.Response(200, json={"name": "wjob-fail.png", "subfolder": "dreamina", "type": "input"})
            if request.url.path == "/prompt":
                return httpx.Response(200, json={"prompt_id": "p-fail"})
            if request.url.path == "/history/p-fail":
                return httpx.Response(200, json={"p-fail": {
                    "status": {"status_str": "error", "messages": [["execution_error", {"exception_type": "RuntimeError", "exception_message": "boom"}]]},
                    "outputs": {"42": {"images": [{"filename": "partial.mp4", "subfolder": "dreamina", "type": "output"}]}},
                }})
            if request.url.path == "/history" and request.method == "POST":
                deleted_prompts.extend(json.loads(request.content)["delete"])
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as tmp:
            comfy_dir = Path(tmp)
            input_file = comfy_dir / "input" / "dreamina" / "wjob-fail.png"
            output_file = comfy_dir / "output" / "dreamina" / "partial.mp4"
            input_file.parent.mkdir(parents=True, exist_ok=True)
            output_file.parent.mkdir(parents=True, exist_ok=True)
            input_file.write_bytes(b"img")
            output_file.write_bytes(MP4)

            server = comfy_worker.ServerClient("https://studio.test/api", "token", "pc", transport=httpx.MockTransport(server_handler))
            comfy = comfy_worker.ComfyClient("http://127.0.0.1:8188", transport=httpx.MockTransport(comfy_handler))
            job = {
                "id": "wjob-fail",
                "template": "wan22_i2v",
                "params": {"prompt": "test", "width": 480, "height": 832, "length": 81, "seed": 3},
                "inputs": [{"index": 0, "kind": "image", "filename": "cat.png", "url": "/worker/jobs/wjob-fail/inputs/0"}],
            }
            with self.assertRaises(RuntimeError):
                comfy_worker.run_job(
                    job, server, comfy, comfy_worker.load_manifest(TEMPLATES), TEMPLATES,
                    comfy_dir=comfy_dir, poll_seconds=0,
                )
            self.assertEqual(deleted_prompts, ["p-fail"])
            self.assertFalse(input_file.exists())
            self.assertFalse(output_file.exists())


if __name__ == "__main__":
    unittest.main()

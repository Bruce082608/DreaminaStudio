"""Dreamina Studio home-PC ComfyUI worker (pull model).

Runs next to ComfyUI on the administrator's computer. It connects OUT to the
site over HTTPS, long-polls for local Wan2.2 jobs, runs them on the local
ComfyUI (http://127.0.0.1:8188 by default, never exposed to the internet)
and uploads the finished mp4.

Only templates listed in templates/manifest.json can run, and every job
parameter is validated against that whitelist, so even a compromised server
cannot make this computer execute arbitrary ComfyUI nodes.

Usage:
    python comfy_worker.py --config worker_config.json
Create a file named PAUSE next to this script to stop taking new jobs.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import httpx

VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
MAX_PROMPT_CHARS = 2000
MAX_SEED = 2**48
JOB_TIMEOUT_SECONDS = 30 * 60
HEARTBEAT_SECONDS = 15
HISTORY_POLL_SECONDS = 3

logger = logging.getLogger("comfy_worker")


class TemplateError(ValueError):
    """A job asked for something outside the local whitelist."""


# ---------------------------------------------------------------------------
# Configuration and templates
# ---------------------------------------------------------------------------

def load_config(path: Optional[Path]) -> Dict[str, Any]:
    config: Dict[str, Any] = {
        "serverUrl": "",
        "workerToken": "",
        "comfyUrl": "http://127.0.0.1:8188",
        "workerId": "home-pc",
        "comfyDir": "",
        "templatesDir": str(HERE / "templates"),
        "pauseFile": str(HERE / "PAUSE"),
    }
    if path and Path(path).is_file():
        config.update(json.loads(Path(path).read_text(encoding="utf-8")))
    env = {
        "serverUrl": "DREAMINA_WORKER_SERVER_URL",
        "workerToken": "DREAMINA_COMFY_WORKER_TOKEN",
        "comfyUrl": "DREAMINA_WORKER_COMFY_URL",
        "workerId": "DREAMINA_WORKER_ID",
        "comfyDir": "DREAMINA_WORKER_COMFY_DIR",
    }
    for key, variable in env.items():
        if os.getenv(variable):
            config[key] = os.environ[variable]
    config["serverUrl"] = str(config["serverUrl"]).rstrip("/")
    config["comfyUrl"] = str(config["comfyUrl"]).rstrip("/")
    config["comfyDir"] = str(config.get("comfyDir") or "").strip()
    if not config["serverUrl"] or not config["workerToken"]:
        raise SystemExit("serverUrl and workerToken are required (config file or environment)")
    return config


def load_manifest(templates_dir: Path) -> Dict[str, Any]:
    return json.loads((Path(templates_dir) / "manifest.json").read_text(encoding="utf-8"))


def build_prompt(
    manifest: Dict[str, Any],
    templates_dir: Path,
    job_id: str,
    template_name: str,
    params: Dict[str, Any],
    image_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Fill a whitelisted API-format template with validated parameters."""
    spec = manifest.get(template_name)
    if not spec:
        raise TemplateError(f"template {template_name!r} is not allowed on this worker")
    prompt = params.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
        raise TemplateError("prompt must be a non-empty string of at most 2000 characters")
    width, height, length, seed = params.get("width"), params.get("height"), params.get("length"), params.get("seed", 0)
    if [width, height] not in [list(size) for size in spec["allowedSizes"]]:
        raise TemplateError(f"size {width}x{height} is not allowed")
    if length not in spec["allowedLengths"]:
        raise TemplateError(f"length {length} is not allowed")
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < MAX_SEED:
        raise TemplateError("seed must be a non-negative integer")
    if spec.get("requiresImage") and not image_name:
        raise TemplateError("this template needs an input image")
    graph = json.loads((Path(templates_dir) / spec["file"]).read_text(encoding="utf-8"))
    values = {
        "prompt": prompt.strip(),
        "width": width,
        "height": height,
        "length": length,
        "seed": seed,
        "prefix": f"dreamina/{safe_name(job_id)}",
        "image": image_name,
    }
    graph = copy.deepcopy(graph)
    for name, (node_id, field) in spec["bindings"].items():
        if values.get(name) is None:
            continue
        graph[node_id]["inputs"][field] = values[name]
    return graph


def safe_name(value: str) -> str:
    return "".join(character for character in value if character.isalnum() or character in "-_")[:80] or "job"


def find_video_output(history_entry: Dict[str, Any]) -> Tuple[str, str, str]:
    for output in (history_entry.get("outputs") or {}).values():
        for key in ("videos", "gifs", "images"):
            for item in output.get(key) or []:
                filename = str(item.get("filename") or "")
                if filename.lower().endswith((".mp4", ".mov", ".webm")):
                    return filename, str(item.get("subfolder") or ""), str(item.get("type") or "output")
    raise RuntimeError("ComfyUI finished without a video output")


def history_error(history_entry: Dict[str, Any]) -> Optional[str]:
    status = history_entry.get("status") or {}
    if status.get("status_str") != "error":
        return None
    for message in status.get("messages") or []:
        if isinstance(message, list) and len(message) == 2 and message[0] == "execution_error":
            detail = message[1] or {}
            return f"{detail.get('exception_type', 'Error')}: {detail.get('exception_message', '')}".strip()
    return "ComfyUI execution failed"


# ---------------------------------------------------------------------------
# HTTP clients
# ---------------------------------------------------------------------------

class ServerClient:
    def __init__(self, base_url: str, token: str, worker_id: str, transport: Optional[httpx.BaseTransport] = None):
        self.worker_id = worker_id
        self.client = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}", "User-Agent": f"dreamina-comfy-worker/{VERSION}"},
            timeout=httpx.Timeout(60.0, connect=15.0),
            transport=transport,
        )

    def heartbeat(self, accepting: bool, comfy: Dict[str, Any]) -> None:
        self.client.post(
            "/worker/heartbeat",
            json={"workerId": self.worker_id, "version": VERSION, "accepting": accepting, "comfy": comfy},
        ).raise_for_status()

    def claim(self) -> Optional[Dict[str, Any]]:
        response = self.client.post("/worker/jobs/claim", json={"workerId": self.worker_id}, timeout=45.0)
        if response.status_code == 204:
            return None
        response.raise_for_status()
        return response.json()

    def download_input(self, url: str) -> bytes:
        response = self.client.get(url, params={"worker_id": self.worker_id})
        response.raise_for_status()
        return response.content

    def progress(self, job_id: str, percent: int, stage: str) -> None:
        self.client.post(
            f"/worker/jobs/{job_id}/progress",
            json={"workerId": self.worker_id, "percent": max(0, min(100, int(percent))), "stage": stage[:64]},
        ).raise_for_status()

    def fail(self, job_id: str, reason: str) -> None:
        self.client.post(
            f"/worker/jobs/{job_id}/fail", json={"workerId": self.worker_id, "reason": reason[:2000]},
        )

    def upload_result(self, job_id: str, content: bytes) -> bool:
        """Retry only the same rendered bytes for this claim. Never requeue the prompt."""
        def send():
            return self.client.post(
                f"/worker/jobs/{job_id}/result",
                params={"worker_id": self.worker_id},
                files={"video": (f"{safe_name(job_id)}.mp4", content, "video/mp4")},
                timeout=httpx.Timeout(300.0, connect=15.0),
            )

        try:
            response = send()
        except (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError, httpx.ProxyError):
            response = None
        if response is None or response.is_server_error:
            logger.warning("Retrying result upload for job %s once", job_id)
            response = send()
        if response.status_code == 409:
            # A first upload can commit before its acknowledgement is lost.
            # A closed claim may also be cancelled. The server owns settlement.
            logger.info("Job %s no longer accepts uploads, leaving its state unchanged", job_id)
            return False
        response.raise_for_status()
        return True


class ComfyClient:
    def __init__(self, base_url: str, transport: Optional[httpx.BaseTransport] = None):
        self.client = httpx.Client(base_url=base_url, timeout=httpx.Timeout(60.0, connect=5.0), transport=transport)
        self.client_id = f"dreamina-worker-{os.getpid()}"

    def system_stats(self) -> Dict[str, Any]:
        response = self.client.get("/system_stats", timeout=5.0)
        response.raise_for_status()
        stats = response.json()
        device = (stats.get("devices") or [{}])[0]
        return {
            "reachable": True,
            "comfyuiVersion": (stats.get("system") or {}).get("comfyui_version"),
            "device": device.get("name"),
            "vramFreeMb": int((device.get("vram_free") or 0) / 1048576),
            "vramTotalMb": int((device.get("vram_total") or 0) / 1048576),
        }

    def upload_image(self, content: bytes, filename: str) -> str:
        response = self.client.post(
            "/upload/image",
            data={"subfolder": "dreamina", "type": "input", "overwrite": "true"},
            files={"image": (filename, content, "application/octet-stream")},
        )
        response.raise_for_status()
        payload = response.json()
        subfolder = payload.get("subfolder") or ""
        return f"{subfolder}/{payload['name']}" if subfolder else payload["name"]

    def queue_prompt(self, graph: Dict[str, Any]) -> str:
        response = self.client.post("/prompt", json={"prompt": graph, "client_id": self.client_id})
        if response.status_code >= 400:
            raise RuntimeError(f"ComfyUI rejected the workflow: {response.text[:500]}")
        return response.json()["prompt_id"]

    def history(self, prompt_id: str) -> Optional[Dict[str, Any]]:
        response = self.client.get(f"/history/{prompt_id}")
        response.raise_for_status()
        return response.json().get(prompt_id)

    def queue_position(self, prompt_id: str) -> str:
        response = self.client.get("/queue")
        response.raise_for_status()
        payload = response.json()
        if any(item[1] == prompt_id for item in payload.get("queue_running") or []):
            return "running"
        if any(item[1] == prompt_id for item in payload.get("queue_pending") or []):
            return "pending"
        return "unknown"

    def view(self, filename: str, subfolder: str, folder_type: str) -> bytes:
        response = self.client.get(
            "/view", params={"filename": filename, "subfolder": subfolder, "type": folder_type}, timeout=120.0,
        )
        response.raise_for_status()
        return response.content

    def interrupt(self) -> None:
        try:
            self.client.post("/interrupt")
        except httpx.HTTPError:
            pass

    def delete_history(self, prompt_id: str) -> None:
        if not prompt_id:
            return
        try:
            self.client.post("/history", json={"delete": [prompt_id]})
        except httpx.HTTPError as exc:
            logger.warning("Could not delete ComfyUI history for %s: %s", prompt_id, exc)


def _unlink_within(base_dir: Path, relative_target: str) -> None:
    if not relative_target:
        return
    try:
        resolved_base = base_dir.resolve()
        target = (resolved_base / relative_target.replace("\\", "/").lstrip("/")).resolve()
        target.relative_to(resolved_base)
    except (OSError, ValueError):
        return
    try:
        if target.is_file():
            target.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Could not delete local ComfyUI file %s: %s", target, exc)


def collect_entry_outputs(entry: Optional[Dict[str, Any]]) -> list[Tuple[str, str, str]]:
    items: list[Tuple[str, str, str]] = []
    for node_output in ((entry or {}).get("outputs") or {}).values():
        if not isinstance(node_output, dict):
            continue
        for key in ("gifs", "videos", "images"):
            for item in node_output.get(key) or []:
                if isinstance(item, dict) and item.get("filename"):
                    items.append((
                        str(item["filename"]),
                        str(item.get("subfolder") or ""),
                        str(item.get("type") or "output"),
                    ))
    return items


def cleanup_local_files(
    comfy_dir: Optional[Path],
    uploaded_image_name: Optional[str],
    outputs: list[Tuple[str, str, str]],
) -> None:
    if not comfy_dir:
        return
    base = Path(comfy_dir)
    if not base.is_dir():
        return
    if uploaded_image_name:
        _unlink_within(base / "input", uploaded_image_name)
    for filename, subfolder, folder_type in outputs:
        if folder_type not in {"output", "temp", "input"}:
            continue
        rel = f"{subfolder}/{filename}" if subfolder else filename
        _unlink_within(base / folder_type, rel)


# ---------------------------------------------------------------------------
# Job execution
# ---------------------------------------------------------------------------

def run_job(
    job: Dict[str, Any],
    server: ServerClient,
    comfy: ComfyClient,
    manifest: Dict[str, Any],
    templates_dir: Path,
    *,
    comfy_dir: Optional[Path] = None,
    poll_seconds: float = HISTORY_POLL_SECONDS,
    timeout_seconds: float = JOB_TIMEOUT_SECONDS,
) -> None:
    job_id = str(job["id"])
    template_name = str(job.get("template") or "")
    spec = manifest.get(template_name)
    if not spec:
        raise TemplateError(f"template {template_name!r} is not allowed on this worker")
    image_name: Optional[str] = None
    prompt_id: Optional[str] = None
    output_entries: list[Tuple[str, str, str]] = []
    try:
        if spec.get("requiresImage"):
            inputs = job.get("inputs") or []
            if not inputs:
                raise TemplateError("job has no input image")
            content = server.download_input(str(inputs[0]["url"]))
            suffix = Path(str(inputs[0].get("filename") or "input.png")).suffix.lower() or ".png"
            if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
                suffix = ".png"
            image_name = comfy.upload_image(content, f"{safe_name(job_id)}{suffix}")
        graph = build_prompt(manifest, templates_dir, job_id, template_name, job.get("params") or {}, image_name)
        prompt_id = comfy.queue_prompt(graph)
        logger.info("Job %s queued in ComfyUI as %s", job_id, prompt_id)
        server.progress(job_id, 5, "queued_in_comfyui")
        started = time.monotonic()
        expected = float(spec.get("expectedSeconds") or 330)
        last_report = 0.0
        running_since: Optional[float] = None
        entry: Optional[Dict[str, Any]] = None
        while True:
            entry = comfy.history(prompt_id)
            if entry:
                output_entries = collect_entry_outputs(entry)
                error = history_error(entry)
                if error:
                    raise RuntimeError(error)
                if (entry.get("status") or {}).get("completed", True):
                    break
            elapsed = time.monotonic() - started
            if elapsed > timeout_seconds:
                comfy.interrupt()
                raise RuntimeError("ComfyUI job timed out")
            if time.monotonic() - last_report >= HEARTBEAT_SECONDS or last_report == 0.0:
                state = comfy.queue_position(prompt_id)
                if state == "running":
                    running_since = running_since or time.monotonic()
                    percent = 10 + int(85 * min((time.monotonic() - running_since) / expected, 0.99))
                    server.progress(job_id, percent, "rendering")
                else:
                    server.progress(job_id, 5, "waiting_in_comfyui")
                last_report = time.monotonic()
            time.sleep(poll_seconds)
        filename, subfolder, folder_type = find_video_output(entry)
        output_entries = list(dict.fromkeys([*output_entries, (filename, subfolder, folder_type)]))
        content = comfy.view(filename, subfolder, folder_type)
        server.progress(job_id, 98, "uploading")
        if server.upload_result(job_id, content):
            logger.info("Job %s uploaded (%s bytes)", job_id, len(content))
    finally:
        if prompt_id:
            comfy.delete_history(prompt_id)
        cleanup_local_files(comfy_dir, image_name, output_entries)


def heartbeat_loop(server: ServerClient, comfy: ComfyClient, pause_file: Path, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            try:
                stats = comfy.system_stats()
            except httpx.HTTPError:
                stats = {"reachable": False}
            accepting = bool(stats.get("reachable")) and not pause_file.exists()
            server.heartbeat(accepting, stats)
        except httpx.HTTPError as exc:
            logger.warning("Heartbeat failed: %s", exc)
        stop.wait(HEARTBEAT_SECONDS)


def acknowledge_pause(pause_file: Path) -> bool:
    """Acknowledge a switch request only between claims and finished jobs."""
    try:
        request = pause_file.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return False
    if request.startswith("switch:"):
        ready_file = pause_file.with_name(pause_file.name + ".ready")
        try:
            acknowledged = ready_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            acknowledged = None
        if acknowledged != request:
            ready_file.write_text(request, encoding="utf-8")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Dreamina Studio ComfyUI worker")
    parser.add_argument("--config", type=Path, default=HERE / "worker_config.json")
    parser.add_argument("--once", action="store_true", help="process at most one job and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    # httpx logs every request at INFO; heartbeats and polling would flood the log.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = load_config(args.config)
    templates_dir = Path(config["templatesDir"])
    manifest = load_manifest(templates_dir)
    pause_file = Path(config["pauseFile"])
    comfy_dir = Path(config["comfyDir"]) if config.get("comfyDir") else None
    server = ServerClient(config["serverUrl"], config["workerToken"], config["workerId"])
    comfy = ComfyClient(config["comfyUrl"])
    stop = threading.Event()
    threading.Thread(target=heartbeat_loop, args=(server, comfy, pause_file, stop), daemon=True).start()
    logger.info("Worker %s started; server=%s comfy=%s", config["workerId"], config["serverUrl"], config["comfyUrl"])
    try:
        while True:
            if acknowledge_pause(pause_file):
                time.sleep(1)
                continue
            try:
                comfy.system_stats()
            except httpx.HTTPError:
                logger.warning("ComfyUI is not reachable at %s; retrying", config["comfyUrl"])
                time.sleep(10)
                continue
            if acknowledge_pause(pause_file):
                continue
            try:
                job = server.claim()
            except httpx.HTTPError as exc:
                logger.warning("Claim failed: %s", exc)
                time.sleep(10)
                continue
            if not job:
                if args.once:
                    break
                continue
            try:
                run_job(job, server, comfy, manifest, templates_dir, comfy_dir=comfy_dir)
            except Exception as exc:  # report every failure so the site refunds
                logger.exception("Job %s failed", job.get("id"))
                server.fail(str(job["id"]), f"{type(exc).__name__}: {exc}")
            if args.once:
                break
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()


if __name__ == "__main__":
    main()

"""Exercise the packaged web app, Windows proxy, FastAPI, scheduler and SQLite.

Run in a fresh Python process from the repository root, after packaging locally:
    python tests/desktop/workspace_e2e.py --bundle desktop/build/web-dist.zip
"""

import argparse
import asyncio
import base64
import json
import logging
import os
import secrets
import shlex
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from test_loopback_proxy import ROOT, compile_host


def isolate(folder):
    for key in tuple(os.environ):
        if key.startswith(("DREAMINA_", "OPENAI_", "DEEPSEEK_", "ARK_", "MINIMAX_", "JIMENG_", "ZEXI_")):
            del os.environ[key]
    os.environ.update(
        ENV="development", DREAMINA_DATA_DIR=str(folder / "data"),
        DREAMINA_AUTH_SECRET=secrets.token_urlsafe(48), DREAMINA_ALLOW_PUBLIC_REGISTRATION="true",
        NO_PROXY="localhost,127.0.0.1,::1",
    )

    def guard(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            address = args[1] if event == "socket.connect" else args[0]
            host = address[0] if isinstance(address, tuple) else address
            if host not in (None, "127.0.0.1", "localhost", "::1"):
                raise OSError("Nonlocal connection refused in the offline fixture")
        if event == "subprocess.Popen":
            executable = args[0] or shlex.split(args[1], posix=False)[0].strip('"')
            name = Path(executable).stem.lower()
            if name not in ("csc", "proxyhost", "node", "ffmpeg", "ffprobe"):
                raise OSError(f"Unexpected process in the offline fixture: {name}")

    sys.addaudithook(guard)
    sys.path.insert(0, str(ROOT))


async def exercise(folder, bundle):
    isolate(folder)
    import uvicorn
    from backend import (agent_service, app_config, main, run_retries, studio_actions, studio_agent,
                         studio_director, studio_media_review)
    from backend.generation_scheduler import GenerationAccount, GenerationScheduler
    from backend.jimeng_cli import JimengCliGenerationFailed, JimengCliResult
    from backend.routes import auth_routes
    from backend.test_director_paid_intent import plan
    from backend.test_studio_agent import ScriptedModel
    from backend.test_studio_director_autonomy import BLUE_PNG, TINY_PNG
    from backend.test_studio_followup import ScriptedFunctionModel

    logging.getLogger().setLevel(logging.WARNING)
    assert app_config.DATA_DIR == folder / "data"
    store = app_config.get_state_store()
    fake_mail = folder / "mailbox"
    calls = []
    turns = []
    inspections = []
    delivered = []
    workers = []
    switches = []
    release_child = asyncio.Event()
    for name, data in [("cup.png", TINY_PNG), ("room.png", BLUE_PNG)]:
        (folder / name).write_bytes(data)

    class DeliveryModel(ScriptedFunctionModel):
        def respond(self, messages, info):
            notice = str(messages[-1].parts[-1].content)
            selected, = [key for key in main.agent_runs if f"选定任务 {key}" in notice]
            assert selected not in delivered
            delivered.append(selected)
            if main.agent_runs[selected].taskType == "multimodal2video":
                self.steps.append("咖啡广告已交付。")
            else:
                assert len(inspections) == 2 and "浮标灯" in notice
                self.steps.append("五盏浮标灯已通过复审并交付。")
            return super().respond(messages, info)

    def scripted_model():
        turns.append(len(turns) + 1)
        if len(turns) == 1:
            refs = {r["name"]: r["id"] for r in store.list_uploaded_references()}
            return ScriptedModel([
                ("create_single_run", {
                    "task_type": "multimodal2video", "model": "seedance2.0fast",
                    "duration": 5, "resolution": "720p", "ratio": "16:9",
                    "image_roles": ["咖啡杯", "咖啡馆"], "image_ids": [refs["cup.png"], refs["room.png"]],
                    "prompt": "@咖啡杯 放在 @咖啡馆 的木桌上，镜头缓慢靠近，蒸汽轻轻飘动",
                }),
                "已经收到生成指令。",
            ]).model()
        if len(turns) == 3:
            tool, args = plan(prompt="清晨，海面上亮起三盏浮标灯", resolution="720p")
            args.update(title="浮标灯", summary="海面灯光")
            return ScriptedModel([
                (tool, args),
                "已准备分镜，请核对再生成。",
            ]).model()
        if len(turns) in (4, 5):
            return DeliveryModel([]).model()
        # Even if the model accidentally chooses delete on a thank-you message,
        # the existing output must survive the real chat tool dispatch.
        assert len(turns) == 2
        run_id, = [r.id for r in main.agent_runs.values() if r.taskType == "multimodal2video"]
        return ScriptedModel([
            ("propose_delete_runs", {"run_ids": [run_id]}), "已核对任务记录。",
        ]).model()

    studio_agent.build_model = scripted_model
    app_config.STUDIO_AGENT_ENABLED = True
    app_config.STUDIO_AGENT_IMAGE_INPUT = True
    studio_actions.DISPATCH_INTERVAL_SECONDS = 0.3
    studio_director.DIRECTOR_INTERVAL_SECONDS = 0.2
    studio_director.assistant_available = lambda: True
    studio_media_review.effective_studio_agent_config = lambda: SimpleNamespace(
        enabled=True, api_key="offline", base_url="http://127.0.0.1", model="offline",
    )

    async def review(key, system_prompt, content, **kw):
        assert key == "offline" and kw["action"] == "画面审阅"
        assert "黄昏，海面上亮起五盏浮标灯" in content[0]["text"]
        frames = [base64.b64decode(item["image_url"]["url"].split(",", 1)[1], validate=True)
                  for item in content if item["type"] == "image_url"]
        assert len(frames) == 6 and all(frame.startswith(b"\xff\xd8") for frame in frames)
        inspections.append(frames)
        if len(inspections) == 1:
            return json.dumps({"status": "rejected", "reason": "第1秒主体不符"})
        assert len(inspections) == 2 and frames != inspections[0]
        return json.dumps({"status": "passed", "reason": "复审通过"})

    studio_media_review.inspiration_deepseek.complete = review

    def capture_verification_email(**kw):
        fake_mail.write_text(kw["code"], encoding="ascii")

    auth_routes.FIRST_REGISTER_BONUS_CREDITS = 1000
    auth_routes.email_service.send_verification_email = capture_verification_email
    clip = folder / "synthetic.mp4"
    retake_clip = folder / "retake.mp4"
    for target, color in [(clip, "blue"), (retake_clip, "green")]:
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=128x72:d=5:r=24",
            "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", str(target),
        ], check=True, timeout=10)

    async def generate(**kw):
        calls.append((kw["task_type"], kw["prompt"], kw["model"], kw["duration"], kw["ratio"]))
        assert len(calls) <= 6
        if len(calls) == 2:
            assert kw["task_type"] == "multimodal2video" and kw["duration"] == 5
            assert kw["ratio"] == "16:9" and kw["model"] == "seedance2.0fast" and kw["resolution"] == "720p"
            assert [Path(path).read_bytes() for path in kw["image_paths"]] == [TINY_PNG, BLUE_PNG]
        if len(calls) == 3:
            workers.extend([asyncio.create_task(studio_actions.plan_dispatch_worker()),
                            asyncio.create_task(studio_director.director_worker())])
        if len(calls) in (3, 4):
            assert kw["task_type"] == "text2video" and not kw.get("image_paths")
            assert kw["prompt"] == "黄昏，海面上亮起五盏浮标灯"
            assert kw["model"] == "seedance2.0fast" and kw["duration"] == 5 and kw["ratio"] == "16:9"
        if len(calls) >= 5:
            assert kw["prompt"] == "傍晚的山间公路，镜头缓慢向前。" and not kw.get("image_paths")
            assert calls[4] == calls[-1]
        submit_id = f"offline-receipt-{len(calls)}"
        await kw["before_submit"]()
        await kw["on_submit"](submit_id)
        if len(calls) == 5:
            raise JimengCliGenerationFailed(submit_id=submit_id, reason="测试生成失败", result={})
        if len(calls) == 6:
            # Keep the accepted child active until the UI has stopped future retries.
            await asyncio.wait_for(release_child.wait(), timeout=30)
        destination = kw["output_dir"] / "clip.mp4"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((retake_clip if len(calls) == 4 else clip).read_bytes())
        return JimengCliResult("", [str(destination)], submit_id=submit_id)

    agent_service.generate_media = generate
    agent_service.assert_account_pool_supports_task_type = lambda task_type: None
    scheduler = GenerationScheduler(
        accounts=[GenerationAccount(id="offline")], executor=agent_service.execute_generation_task,
        failure_handler=agent_service.handle_generation_failure,
        retry_predicate=agent_service.is_retryable_generation_error,
    )
    agent_service.generation_scheduler = scheduler

    async def test_app(scope, receive, send):
        if scope["method"] != "PATCH" or not scope["path"].endswith("/auto-retry"):
            return await main.app(scope, receive, send)

        async def observed(message):
            if message["type"] == "http.response.start":
                switches.append(message["status"])
                # Finish the stale admission check before an independent client
                # can receive its response and send the next PATCH.
                if len(switches) in (3, 4):
                    await run_retries.dispatch_ready_retries()
                    if len(switches) == 3:
                        assert len(store.list_agent_runs()) == 5
                elif len(switches) == 5:
                    release_child.set()
            await send(message)

        await main.app(scope, receive, observed)

    exe = compile_host(folder, bundle)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(test_app, lifespan="off", timeout_graceful_shutdown=2,
                                                access_log=False, log_level="warning"))
        backend = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            for _ in range(100):
                if server.started:
                    break
                await asyncio.sleep(0.05)
            assert server.started
            with subprocess.Popen([str(exe), str(folder)], text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proxy:
                try:
                    proxy.stdin.write(f"{listener.getsockname()[1]}\t\n")
                    proxy.stdin.flush()
                    reply = json.loads(proxy.stdout.readline())
                    config = reply["config"]
                    await asyncio.to_thread(subprocess.run, [
                        "node", str(Path(__file__).with_name("workspace-e2e.mjs")), reply["url"],
                        config["ServerUrl"], config["RouteId"], str(fake_mail), str(folder / "observed.json"),
                    ], check=True, timeout=95)
                finally:
                    proxy.stdin.close()
            observed = json.loads((folder / "observed.json").read_text(encoding="utf-8"))
            run = store.get_agent_run(observed["id"])
            assert run["status"] == "completed" and run["scenes"][0]["accountId"] == "offline"
            await studio_actions.dispatch_plan(observed["action"])
            assert len(calls) == 6 and len(turns) == 5 and len(inspections) == 2
            assert switches == [200, 200, 409, 200, 200]
            assert set(delivered) == {observed["directed"], observed["retake"]}
            assert calls[0] == (run["taskType"], run["idea"], run["jimengModel"], run["duration"], run["ratio"])
            directed = store.get_agent_run(observed["directed"])
            assert directed["id"] != run["id"] and directed["userId"] == run["userId"]
            assert directed["status"] == "completed" and directed["taskType"] == "multimodal2video"
            assert agent_service.output_url_to_local_path(directed["finalVideoUrl"]).read_bytes() == clip.read_bytes()
            edited = store.get_agent_run(observed["edited"])
            assert edited["status"] == "completed" and edited["idea"] == calls[2][1]
            retake = store.get_agent_run(observed["retake"])
            assert retake["status"] == "completed" and retake["idea"] == edited["idea"]
            assert agent_service.output_url_to_local_path(retake["finalVideoUrl"]).read_bytes() == retake_clip.read_bytes()
            assert edited["userId"] == retake["userId"] == run["userId"] and len(store.list_agent_runs()) == 6
            payload = store.get_studio_action(observed["action"])["payload"]
            assert payload["delivered"] and not payload.get("events")
            selected, = payload["shots"]
            assert selected["runId"] == retake["id"] and selected["qualityRetakes"] == 1
            assert selected["preferredRunId"] == observed["adopted"] == edited["id"]
            assert selected["quality"]["status"] == "passed"
            failed = store.get_agent_run(observed["failed"])
            child = store.get_agent_run(observed["child"])
            assert failed["status"] == "failed" and child["status"] == "completed"
            assert child["autoRetryRootId"] == failed["id"]
            switch = store.get_agent_run_retry(failed["id"])
            assert switch["run_id"] == child["id"] and not switch["enabled"] and switch["attempts"] == 1
            assert agent_service.output_url_to_local_path(child["finalVideoUrl"]).read_bytes() == clip.read_bytes()
            records = [run, directed, edited, retake, failed, child]
            for index, record in enumerate(records, start=1):
                assert store.get_shot(record["scenes"][0]["id"])["externalTaskId"] == f"offline-receipt-{index}"
                ledger = store.list_credit_transactions(run_id=record["id"])
                expected = [("debit", -record["creditCost"])]
                if record is failed:
                    expected.append(("refund", record["creditCost"]))
                assert sorted((entry["type"], entry["amount"]) for entry in ledger) == expected
                assert record["creditCost"] > 0
            assert len(store.list_uploaded_references()) == 2
            with store.connection() as connection:
                assert connection.execute("SELECT count(*) FROM studio_director_receipts").fetchone()[0] == 2
                assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            cost = sum(record["creditCost"] for record in records if record is not failed)
            balance = store.get_user(user_id=run["userId"])["creditBalance"]
            assert balance == 1000 - cost
            print("Desktop smoke passed", observed, "provider calls", len(calls), "cost", cost, "balance", balance)
        finally:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            server.should_exit = True
            await backend
            await scheduler.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        asyncio.run(exercise(Path(temp), args.bundle.resolve(strict=True)))

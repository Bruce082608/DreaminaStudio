"""Exercise the packaged web app, Windows proxy, FastAPI, scheduler and SQLite.

Run in a fresh Python process from the repository root, after packaging locally:
    python tests/desktop/workspace_e2e.py --bundle desktop/build/web-dist.zip
"""

import argparse
import asyncio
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
    from backend import agent_service, app_config, main, studio_agent
    from backend.generation_scheduler import GenerationAccount, GenerationScheduler
    from backend.jimeng_cli import JimengCliResult
    from backend.routes import auth_routes
    from backend.test_director_paid_intent import plan
    from backend.test_studio_agent import ScriptedModel
    from backend.test_studio_director_autonomy import BLUE_PNG, TINY_PNG

    logging.getLogger().setLevel(logging.WARNING)
    assert app_config.DATA_DIR == folder / "data"
    store = app_config.get_state_store()
    fake_mail = folder / "mailbox"
    calls = []
    turns = []
    for name, data in [("cup.png", TINY_PNG), ("room.png", BLUE_PNG)]:
        (folder / name).write_bytes(data)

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
            return ScriptedModel([
                plan(prompt="清晨，海面上亮起三盏浮标灯", resolution="720p"),
                "已准备分镜，请核对再生成。",
            ]).model()
        # Even if the model accidentally chooses delete on a thank-you message,
        # the existing output must survive the real chat tool dispatch.
        assert len(turns) == 2
        run_id, = [r.id for r in main.agent_runs.values() if r.taskType == "multimodal2video"]
        return ScriptedModel([
            ("propose_delete_runs", {"run_ids": [run_id]}), "已核对任务记录。",
        ]).model()

    studio_agent.build_model = scripted_model
    app_config.STUDIO_AGENT_ENABLED = True

    def capture_verification_email(**kw):
        fake_mail.write_text(kw["code"], encoding="ascii")

    auth_routes.FIRST_REGISTER_BONUS_CREDITS = 1000
    auth_routes.email_service.send_verification_email = capture_verification_email
    clip = folder / "synthetic.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=128x72:d=1:r=24",
        "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", str(clip),
    ], check=True, timeout=10)

    async def generate(**kw):
        calls.append((kw["task_type"], kw["prompt"], kw["model"], kw["duration"], kw["ratio"]))
        assert len(calls) <= 3
        if len(calls) == 2:
            assert kw["task_type"] == "multimodal2video" and kw["duration"] == 5
            assert kw["ratio"] == "16:9" and kw["model"] == "seedance2.0fast" and kw["resolution"] == "720p"
            assert [Path(path).read_bytes() for path in kw["image_paths"]] == [TINY_PNG, BLUE_PNG]
        if len(calls) == 3:
            assert kw["task_type"] == "text2video" and not kw.get("image_paths")
            assert kw["prompt"] == "黄昏，海面上亮起五盏浮标灯"
            assert kw["model"] == "seedance2.0fast" and kw["duration"] == 5 and kw["ratio"] == "16:9"
        submit_id = f"offline-receipt-{len(calls)}"
        await kw["before_submit"]()
        await kw["on_submit"](submit_id)
        destination = kw["output_dir"] / "clip.mp4"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(clip.read_bytes())
        return JimengCliResult("", [str(destination)], submit_id=submit_id)

    agent_service.generate_media = generate
    agent_service.assert_account_pool_supports_task_type = lambda task_type: None
    scheduler = GenerationScheduler(
        accounts=[GenerationAccount(id="offline")], executor=agent_service.execute_generation_task,
        failure_handler=agent_service.handle_generation_failure,
        retry_predicate=agent_service.is_retryable_generation_error,
    )
    agent_service.generation_scheduler = scheduler
    exe = compile_host(folder, bundle)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(main.app, lifespan="off", timeout_graceful_shutdown=2,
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
            assert len(calls) == len(turns) == 3
            assert calls[0] == (run["taskType"], run["idea"], run["jimengModel"], run["duration"], run["ratio"])
            directed = store.get_agent_run(observed["directed"])
            assert directed["id"] != run["id"] and directed["userId"] == run["userId"]
            assert directed["status"] == "completed" and directed["taskType"] == "multimodal2video"
            assert agent_service.output_url_to_local_path(directed["finalVideoUrl"]).read_bytes() == clip.read_bytes()
            edited = store.get_agent_run(observed["edited"])
            assert edited["status"] == "completed" and edited["idea"] == calls[2][1]
            assert edited["userId"] == run["userId"] and len(store.list_agent_runs()) == 3
            for index, record in enumerate([run, directed, edited], start=1):
                assert store.get_shot(record["scenes"][0]["id"])["externalTaskId"] == f"offline-receipt-{index}"
                ledger = store.list_credit_transactions(run_id=record["id"])
                assert [(entry["type"], entry["amount"]) for entry in ledger] == [("debit", -record["creditCost"])]
                assert record["creditCost"] > 0
            assert len(store.list_uploaded_references()) == 2
            with store.connection() as connection:
                assert connection.execute("SELECT count(*) FROM studio_director_receipts").fetchone()[0] == 2
                assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            cost = run["creditCost"] + directed["creditCost"] + edited["creditCost"]
            balance = store.get_user(user_id=run["userId"])["creditBalance"]
            assert balance == 1000 - cost
            print("Desktop smoke passed", observed, "provider calls", len(calls), "cost", cost, "balance", balance)
        finally:
            server.should_exit = True
            await backend
            await scheduler.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        asyncio.run(exercise(Path(temp), args.bundle.resolve(strict=True)))

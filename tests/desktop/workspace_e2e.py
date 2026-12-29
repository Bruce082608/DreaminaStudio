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
    from backend import agent_service, app_config, main
    from backend.generation_scheduler import GenerationAccount, GenerationScheduler
    from backend.jimeng_cli import JimengCliResult
    from backend.routes import auth_routes

    logging.getLogger().setLevel(logging.WARNING)
    assert app_config.DATA_DIR == folder / "data"
    store = app_config.get_state_store()
    fake_mail = folder / "mailbox"
    calls = []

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
        assert len(calls) == 1
        await kw["before_submit"]()
        await kw["on_submit"]("offline-receipt")
        destination = kw["output_dir"] / "clip.mp4"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(clip.read_bytes())
        return JimengCliResult("", [str(destination)], submit_id="offline-receipt")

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
                    ], check=True, timeout=65)
                finally:
                    proxy.stdin.close()
            observed = json.loads((folder / "observed.json").read_text(encoding="utf-8"))
            run = store.get_agent_run(observed["id"])
            assert run["status"] == "completed" and run["scenes"][0]["accountId"] == "offline"
            assert calls == [(run["taskType"], run["idea"], run["jimengModel"], run["duration"], run["ratio"])]
            assert store.get_shot(run["scenes"][0]["id"])["externalTaskId"] == "offline-receipt"
            ledger = store.list_credit_transactions(run_id=run["id"])
            assert [(entry["type"], entry["amount"]) for entry in ledger] == [("debit", -run["creditCost"])]
            balance = store.get_user(user_id=run["userId"])["creditBalance"]
            assert balance == 1000 - run["creditCost"] and run["creditCost"] > 0
            print("Desktop smoke passed", observed, "provider calls", len(calls), "debits", len(ledger),
                  "cost", run["creditCost"], "balance", balance)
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

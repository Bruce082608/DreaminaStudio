"""Drive Android's Kotlin repositories through a disposable FastAPI service.

From the repo root with a configured Android SDK, JDK 21 and cached Gradle
dependencies: python tests/android/network_e2e.py
No emulator, real credentials, mail delivery or generation provider is used.
"""

import asyncio
import logging
import os
from pathlib import Path
import runpy
import secrets
import socket
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "android-native"
TEST = "xyz.dreaminastudio.core.network.LocalFastApiTest"


def isolate(directory):
    runpy.run_path(str(ROOT / "scripts/isolated_tests/sitecustomize.py"))
    sys.path.insert(0, str(ROOT))
    for name in list(os.environ):
        if name.startswith(("DREAMINA_", "OPENAI_", "DEEPSEEK_", "ARK_", "MINIMAX_", "JIMENG_", "ZEXI_", "COMFY_")):
            del os.environ[name]
    os.environ.update(
        ENV="development", DREAMINA_DATA_DIR=str(directory / "data"),
        DREAMINA_AUTH_SECRET=secrets.token_urlsafe(48), DREAMINA_ALLOW_PUBLIC_REGISTRATION="true",
        TOKEN_POOL_FILE=str(directory / "tokens.json"), NO_PROXY="localhost,127.0.0.1,::1",
    )


def exercise_client(directory, origin):
    wrapper = "gradlew.bat" if os.name == "nt" else "gradlew"
    env = {k: v for k, v in os.environ.items() if not k.startswith("DREAMINA_")}
    env.update(DS_QA_ORIGIN=origin, DS_QA_FIXTURE=str(directory))
    subprocess.run([
        str(ANDROID / wrapper), "-PloopbackTests=true", ":core:network:testDebugUnitTest", "--tests", TEST,
        "--rerun", "--no-build-cache", "--offline", "--no-daemon", "--max-workers=2", "--console=plain",
    ], cwd=ANDROID, env=env, check=True, timeout=300)


async def exercise(directory):
    isolate(directory)
    import uvicorn
    from backend import agent_service, app_config, main, run_retries, studio_actions, studio_agent
    from backend.event_bus import user_topic
    from backend.runtime_state import event_bus
    from backend.generation_scheduler import GenerationAccount, GenerationScheduler
    from backend.jimeng_cli import JimengCliGenerationFailed, JimengCliResult
    from backend.routes import auth_routes
    from backend.test_director_paid_intent import plan
    from backend.test_studio_agent import ScriptedModel
    from backend.test_studio_director_autonomy import BLUE_PNG, TINY_PNG

    logging.getLogger().setLevel(logging.WARNING)
    assert app_config.DATA_DIR == directory / "data"
    store = app_config.get_state_store()
    codes = []
    calls = []
    requests = []
    turns = []

    def model():
        turns.append(True)
        assert len(turns) == 1
        tool, args = plan(prompt="海面上亮起三盏浮标灯", resolution="720p")
        args.update(title="海岸浮标灯", summary="海上灯光")
        return ScriptedModel([(tool, args), "已准备分镜，请先确认。"]).model()

    studio_agent.build_model = model
    app_config.STUDIO_AGENT_ENABLED = True

    def capture(**kw):
        codes.append(True)
        (directory / "code").write_text(kw["code"], encoding="ascii")

    auth_routes.FIRST_REGISTER_BONUS_CREDITS = 1000
    auth_routes.email_service.send_verification_email = capture
    (directory / "room.png").write_bytes(BLUE_PNG)
    (directory / "cup.png").write_bytes(TINY_PNG)
    clip = directory / "clip.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=128x72:d=5:r=24",
        "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", str(clip),
    ], check=True, timeout=10)

    expected_calls = ["multimodal2video", "text2video", "multimodal2video", "multimodal2video"]

    async def generate(**kw):
        calls.append(kw["task_type"])
        assert calls == expected_calls[:len(calls)]
        assert (kw["model"], kw["resolution"], kw["ratio"], kw["duration"]) == ("seedance2.0fast", "720p", "16:9", 5)
        if len(calls) != 2:
            assert "咖啡杯@image_file_1、窗台@image_file_2" in kw["prompt"], kw["prompt"]
            idea = "海边咖啡馆窗台上的杯子" if len(calls) == 1 else "咖啡杯在窗台边缓慢转动"
            assert kw["prompt"].endswith(idea), kw["prompt"]
            assert [Path(p).read_bytes() for p in kw["image_paths"]] == [TINY_PNG, BLUE_PNG]
        else:
            assert not kw.get("image_paths")
            assert kw["prompt"] == "黄昏的海面上亮起五盏浮标灯", kw["prompt"]
        receipt = "android-receipt-" + str(len(calls))
        await kw["before_submit"]()
        await kw["on_submit"](receipt)
        if len(calls) == 3:
            raise JimengCliGenerationFailed(submit_id=receipt, reason="测试生成失败", result={})
        destination = kw["output_dir"] / "clip.mp4"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(clip.read_bytes())
        return JimengCliResult("", [str(destination)], submit_id=receipt)

    agent_service.generate_media = generate
    agent_service.assert_account_pool_supports_task_type = lambda task_type: None
    scheduler = GenerationScheduler(
        accounts=[GenerationAccount(id="offline")], executor=agent_service.execute_generation_task,
        failure_handler=agent_service.handle_generation_failure,
        retry_predicate=agent_service.is_retryable_generation_error,
    )
    agent_service.generation_scheduler = scheduler

    cursors = []
    switches = []

    def publish_backlog():
        owner = (directory / "owner").read_text(encoding="ascii")
        with store.transaction() as connection:
            notifications = [
                store.create_notification({
                    "id": f"notice-{i}", "eventKey": f"offline-{i}", "recipientUserId": owner,
                    "type": "admin_message", "title": "Offline", "message": "Ready", "createdAt": 2_000_000_000 + i,
                }, connection=connection) for i in range(1, 381)
            ]
        for item in notifications:
            event_bus.publish(user_topic(owner), {"type": "notification", "notification": item})

    async def observed_app(scope, receive, send):
        async def observed(message):
            if message["type"] == "http.response.start":
                requests.append((scope["method"], scope["path"].split("/")[1:3], message["status"]))
                if scope["method"] == "PATCH" and scope["path"].endswith("/auto-retry"):
                    switches.append(message["status"])
                    if len(switches) in {3, 4}:
                        # The fixture has no background poller. Force admission immediately
                        # after the stale and fresh requests so a late debit is observable.
                        await run_retries.dispatch_ready_retries()
                        await scheduler.wait_idle(timeout=5)
                        await run_retries.dispatch_ready_retries()
                        assert len(calls) == len(switches)
            await send(message)
            if scope.get("path") != "/notifications/stream":
                return
            if message["type"] == "http.response.start":
                cursors.append(scope["query_string"])
            elif len(cursors) == 1 and message.get("body", b"").startswith(b"event: session"):
                # Hold this single ASGI reader while a worker thread commits and publishes a burst.
                await asyncio.to_thread(publish_backlog)

        await main.app(scope, receive, observed)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(observed_app, lifespan="off", access_log=False,
                                                timeout_graceful_shutdown=2, log_level="warning"))
        running = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            for _ in range(100):
                if server.started:
                    break
                await asyncio.sleep(0.05)
            assert server.started
            await asyncio.to_thread(exercise_client, directory, origin)
            await studio_actions.dispatch_running_plans()
            checked = (directory / "checked").read_text().splitlines()
            assert len(checked) == len(store.list_agent_runs()) == 4
            assert len(turns) == 1 and len(codes) == 2 and calls == expected_calls
            assert switches == [200, 200, 409, 200]
            assert len(store.list_uploaded_references()) == 2
            for index, run_id in enumerate(checked, 1):
                record = store.get_agent_run(run_id)
                assert record["status"] == ("failed" if index == 3 else "completed")
                assert store.get_shot(record["scenes"][0]["id"])["externalTaskId"] == f"android-receipt-{index}"
                ledger = store.list_credit_transactions(run_id=run_id)
                expected = [("debit", -10)] + ([("refund", 10)] if index == 3 else [])
                assert sorted((e["type"], e["amount"]) for e in ledger) == expected
                assert store.get_user(user_id=record["userId"])["creditBalance"] == 970
            assert requests.count(("POST", ["agent", "runs"], 200)) == 3
            assert ("GET", ["agent", "events"], 200) in requests
            assert cursors == [b"after=2000000000", b"after=2000000256"], cursors
            assert requests.count(("POST", ["studio-agent", "chat"], 200)) == 2
            assert requests.count(("POST", ["studio-agent", "actions"], 409)) == 2
            with store.transaction(immediate=False) as db:
                assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            print("Kotlin/FastAPI passed", len(requests), "HTTP responses, 2 users, 2 references, "
                  "380 ordered notices across 2 connections, 3 order replies, 2 chat replies, 1 director turn, "
                  "409 stale approval and 409 replayed director and workspace retry enables, "
                  "4 provider calls, 4 debits, 1 refund, balance 970, SQLite ok")
        except Exception:
            print("Offline HTTP responses (without query strings)", requests)
            raise
        finally:
            server.should_exit = True
            await running
            await scheduler.stop()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run the fixture with Python assertions enabled")
    with tempfile.TemporaryDirectory(prefix="dreamina-android-") as temp:
        asyncio.run(exercise(Path(temp).resolve()))

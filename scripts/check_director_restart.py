"""Run two FastAPI processes and a fake CLI across a full auto-director round.

Run from a checkout with backend test dependencies and FFmpeg:
    python scripts/check_director_restart.py --once
    python scripts/check_director_restart.py --invalid
    python scripts/check_director_restart.py
All uploads, ledger entries and subprocesses belong to one temporary fixture.
"""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import check_generation_restart as harness

THIS = Path(__file__).resolve()
CONVERSATION = "qa-full-round"
PROMPTS = ["晨光照亮@庭院里的@茶杯，白色蒸汽上升。", "镜头转向@庭院的石桌，@茶杯随光线变亮。"]
ROLES = ["茶杯", "庭院"]


def rows(base, name):
    path = base / name
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def append(base, name, item):
    with (base / name).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(item) + "\n")


def provider(account, command):
    base = harness.private_dir()
    mode = (base / "private-fixture").read_text()
    assert account == "qa-a"
    assert Path(os.environ["HOME"]) == base / "data" / "jimeng-accounts" / account
    if command[0] == "multimodal2video":
        pairs = list(zip(command[1::2], command[2::2], strict=True))
        images = [Path(path) for key, path in pairs if key == "--image"]
        assert len(images) == 2 and all(path.resolve().is_relative_to(base) for path in images)
        assert [image.read_bytes() for image in images] == [(base / name).read_bytes() for name in ("cup.png", "yard.png")]
        options = dict(pairs)
        assert options["--model_version"] == "seedance2.0fast" and options["--duration"] == "5"
        assert options["--video_resolution"] == "720p" and options["--ratio"] == "16:9"
        assert options["--poll"] == "0"
        prompt = options["--prompt"]
        assert "庭院@image_file_2" in prompt and "茶杯@image_file_1" in prompt, prompt
        index = 0 if "晨光" in prompt else 1
        count = sum(shot == index for shot, _, _ in rows(base, "submits"))
        assert count < (1 if not index else 32), "extra paid submission"
        receipt = f"qa-{index}-{count}"
        append(base, "submits", [index, receipt, prompt])
        response = {"submit_id": receipt, "gen_status": "success"}
    elif command[0] == "query_result":
        receipt, = [item.split("=", 1)[1] for item in command if item.startswith("--submit_id=")]
        assert receipt in [ref for _, ref, _ in rows(base, "submits")]
        append(base, "queries", receipt)
        if receipt in ("qa-0-0", "qa-1-31") or (mode != "director" and receipt == "qa-1-1"):
            target = Path(command[command.index("--download_dir") + 1]).resolve() / "scene.mp4"
            assert target.is_relative_to(base / "data")
            target.write_bytes((base / (receipt + ".mp4")).read_bytes())
            response = {"submit_id": receipt, "gen_status": "success", "downloaded_files": [str(target)]}
        else:
            reason = "duration must be between 6 and 30" if mode == "invalid" else "post-tns check did not pass"
            response = {"submit_id": receipt, "gen_status": "failed", "fail_reason": reason}
    else:
        raise ValueError("Unexpected provider operation")
    print(json.dumps(response), flush=True)


def prepare(base, number, store, service):
    from backend import app_config, studio_agent, studio_actions, studio_director
    from backend.test_director_paid_intent import plan
    from backend.test_studio_agent import ScriptedModel
    from backend.test_studio_director_autonomy import TINY_PNG, BLUE_PNG
    from backend.test_studio_followup import ScriptedFunctionModel

    app_config.STUDIO_AGENT_ENABLED = True
    app_config.STUDIO_AGENT_IMAGE_INPUT = True
    app_config.DEEPSEEK_API_KEY = "offline"
    studio_director.assistant_available = lambda: True
    studio_director.DIRECTOR_INTERVAL_SECONDS = 0.2
    studio_actions.DISPATCH_INTERVAL_SECONDS = 0.2
    mode = (base / "private-fixture").read_text()
    assert studio_actions.MAX_AUTO_RETRIES == 30
    assert service.generation_scheduler.max_attempts == 3
    if number == 1:
        (base / "motion").write_text(studio_actions.TUNING_NOTES["motion"], encoding="utf-8")
        (base / "cup.png").write_bytes(TINY_PNG)
        (base / "yard.png").write_bytes(BLUE_PNG)
        enqueue = service.generation_scheduler._enqueue

        def after_debit(scheduled, *, keep_order):
            run = store.get_agent_run(scheduled.task.run_id)
            if run.get("idempotencyKey", "").endswith(":1:r31"):
                (base / "cut").write_text(mode)
                os._exit(harness.FAULT)
            enqueue(scheduled, keep_order=keep_order)

        service.generation_scheduler._enqueue = after_debit

    class FollowUp(ScriptedFunctionModel):
        def respond(self, messages, info):
            notice = str(messages[-1].parts[-1].content)
            if "已用完 30 次自动重试" in notice:
                append(base, "turns", "tune")
                self.steps.append('{"2":"motion"}')
            else:
                append(base, "turns", "deliver" if "选定任务" in notice else "update")
                self.steps.append("茶杯广告已经交付。")
            return super().respond(messages, info)

    def model():
        if (base / "turns").exists():
            return FollowUp([]).model()
        refs = {r["name"]: r["id"] for r in store.list_uploaded_references()}
        ids = [refs["cup.png"], refs["yard.png"]]
        prompts = PROMPTS if mode == "director" else PROMPTS[1:]
        tool, args = plan(len(prompts), task_type="multimodal2video", resolution="720p", image_ids=ids, image_roles=ROLES)
        args.update(title="庭院茶杯", summary="茶杯广告分镜")
        for shot, prompt in zip(args["shots"], prompts):
            shot["prompt"] = prompt
        append(base, "turns", "plan")
        return ScriptedModel([(tool, args), "正在制作茶杯广告。"]).model()

    studio_agent.build_model = model


def submit(base, api, once):
    ids = []
    for name in ("cup.png", "yard.png"):
        response = api.post("/agent/uploads", files={"image": (name, (base / name).read_bytes(), "image/png")})
        assert response.status_code == 200, response.text
        ids.append(response.json()["id"])
    assert len(set(ids)) == 2
    text = ("请用图1的茶杯和图2的庭院生成一个5秒视频，最多一次" if once
            else "请用图1的茶杯和图2的庭院拍摄一支茶杯广告，每个镜头都用这两张图。")
    message = dict(
        id=str(uuid4()), role="user", metadata={"referenceIds": ids},
        parts=[{"type": "text", "text": text}],
    )
    request = dict(id=CONVERSATION, trigger="submit-message", executionMode="auto", messages=[message])
    response = api.post("/studio-agent/chat", json=request)
    assert response.status_code == 200, response.text
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith("data: ") and line != "data: [DONE]"]
    output, = [item["output"] for item in events if item["type"] == "tool-output-available"]
    assert output.get("autoExecuted"), output
    assert output["autoFollow"] is (not once), output
    return output["actionId"], request


def inspect(base, action_id, request, *, single=False, cut=False):
    """Verify every order, provider receipt, source and matching debit/refund."""
    database = base / "data" / "dreamina_state.sqlite3"
    submits = rows(base, "submits")
    queries = rows(base, "queries")
    ids = request["messages"][0]["metadata"]["referenceIds"]
    expected = ["qa-1-0"] if single else ["qa-0-0"] + [f"qa-1-{n}" for n in range(32)]
    accepted = expected[:-1] if cut else expected
    assert [ref for _, ref, _ in submits] == queries == accepted, queries
    turns = ["plan"] if single else ["plan", "tune"] if cut else ["plan", "tune", "deliver"]
    assert rows(base, "turns") == turns, rows(base, "turns")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        status, raw = db.execute("SELECT status,payload FROM studio_agent_actions WHERE id=?", (action_id,)).fetchone()
        action = json.loads(raw)
        assert status == ("partial" if single else "running" if cut else "completed"), status
        assert bool(action.get("delivered")) == (not single and not cut)
        assert db.execute("SELECT COUNT(*) FROM studio_agent_actions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM jimeng_account_leases").fetchone()[0] == 0
        balance, = db.execute("SELECT credit_balance FROM users WHERE id=?", (harness.OWNER,)).fetchone()
        txs = db.execute("SELECT run_id,amount FROM credit_transactions ORDER BY created_at").fetchall()
        assert balance == 1000 + sum(amount for _, amount in txs) == (1000 if single else 980), balance
        assert len(txs) == (2 if single else 64), len(txs)
        runs = list(db.execute(
            "SELECT r.id,r.idempotency_key,r.status,r.payload,s.payload "
            "FROM agent_runs r JOIN shots s ON s.run_id=r.id WHERE r.user_id=? ORDER BY r.created_at",
            (harness.OWNER,),
        ))
        assert len(runs) == len(expected) == db.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0]
        selected = []
        for i, (rid, key, state, order, scene) in enumerate(runs):
            index, attempt = (int(n) for n in expected[i].split("-")[1:])
            stem = f"studio-plan:{action_id}:{0 if single else index}"
            assert key == (f"{stem}:r{attempt}" if attempt else stem), key
            order, scene = json.loads(order), json.loads(scene)
            assert order["imageIds"] == ids and order["imageRoles"] == ROLES
            idea = PROMPTS[index]
            if attempt == 31:
                idea += "\n" + (base / "motion").read_text(encoding="utf-8")
            assert order["idea"] == idea, (order["idea"], idea)
            if i < len(accepted):
                assert scene["accountId"] == "qa-a" and scene["externalTaskId"] == expected[i], (i, state)
                expected_prompt = (
                    "使用参考图片 茶杯@image_file_1、庭院@image_file_2 保持角色与场景一致。"
                    "每次出现人物姓名或角色称呼时，后面必须立刻紧接对应 @image_file_N。" + scene["prompt"]
                )
                assert expected_prompt == submits[i][2], (expected_prompt, submits[i][2])
            else:
                assert state == "queued" and not scene.get("externalTaskId")
            succeeded = expected[i] in ("qa-0-0", "qa-1-31")
            assert state == ("queued" if i >= len(accepted) else "completed" if succeeded else "failed")
            amounts = [amount for run_id, amount in txs if run_id == rid]
            assert amounts == ([-10] if succeeded else [-10, 10]), (i, amounts)
            if succeeded:
                selected.append(rid)
        if not single and not cut:
            first, second = action["shots"]
            assert [first["runId"], second["runId"]] == selected
            assert first["attempt"] == 0 and second["autoRetries"] == second["attempt"] == 31
            assert second["tuningRounds"] == 1
        print(status, "orders", len(runs), "calls", len(submits), "entries", len(txs), "balance", balance,
              "turns", turns, flush=True)
        return selected


def replay(api, request, action_id):
    response = api.post("/studio-agent/chat", json=request)
    assert response.status_code == 200, response.text[:240]
    assert action_id in response.text and "未重复扣费" in response.text, response.text[-420:]
    assert response.text.strip().endswith("data: [DONE]")


def exercise(mode):
    single = mode != "director"
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="dreamina-director-") as tmp:
        base = Path(tmp).resolve()
        (base / "private-fixture").write_text(mode)
        env = harness.environment(base)
        # The red second result in either one-shot scenario is a trap. An unapproved
        # extra CLI submission would incorrectly make the shot look successful.
        clips = [("qa-1-1", "red")] if single else [("qa-0-0", "blue"), ("qa-1-31", "green")]
        for name, color in clips:
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=128x72:d=5:r=24",
                "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", str(base / (name + ".mp4")),
            ], check=True, timeout=15, env=env)
        with harness.server(base, env, 1, mode, script=THIS, crash_expected=not single) as api:
            action_id, request = submit(base, api, mode == "once")
            if single:
                for _ in range(50):
                    view = api.get("/studio-agent/actions/" + action_id).json()
                    if view["status"] in ("partial", "completed"):
                        break
                    time.sleep(0.2)
                assert view["status"] == "partial", rows(base, "queries")
                if mode == "once":
                    assert not view["autoFollow"] and "手动确认" in view["retryNotice"], view
                else:
                    assert "修改" in view["pauseReason"] and "6 至 30" in view["shots"][0]["error"], view
                print(mode, view["pauseReason"], view.get("retryNotice"))
                replay(api, request, action_id)
            else:
                deadline = time.monotonic() + 95
                while not (base / "cut").exists() and time.monotonic() < deadline:
                    time.sleep(0.2)
                assert (base / "cut").exists(), (rows(base, "turns"), rows(base, "queries"))
        selected = inspect(base, action_id, request, single=single, cut=not single)
        if mode == "invalid":
            with harness.server(base, env, 2, mode, script=THIS) as api:
                replay(api, request, action_id)
                for _ in range(4):
                    time.sleep(0.25)
                    view = api.get("/studio-agent/actions/" + action_id).json()
                    assert view["status"] == "partial" and "修改" in view["pauseReason"], view
            assert inspect(base, action_id, request, single=True) == []
        elif not single:
            with harness.server(base, env, 2, mode, script=THIS) as api:
                for _ in range(75):
                    result = api.get("/studio-agent/actions/" + action_id)
                    assert result.status_code == 200, result.text[:150]
                    view = result.json()
                    if view["status"] == "completed":
                        break
                    time.sleep(0.2)
                assert view["status"] == "completed", view["status"]
                assert [shot["preferredRunId"] for shot in view["shots"]] == selected
                assert view["shots"][1]["retryRound"] == 2
                replay(api, request, action_id)
                for rid, name in zip(selected, ("qa-0-0", "qa-1-31"), strict=True):
                    media = api.get("/agent/runs/" + rid).json()["finalVideoUrl"]
                    assert media.startswith("/api/outputs/")
                    clip = api.get(media.removeprefix("/api"))
                    assert clip.status_code == 200 and clip.content == (base / (name + ".mp4")).read_bytes()
            assert inspect(base, action_id, request) == selected
        print("elapsed", round(time.monotonic() - start, 2))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O to enable assertions")
    if sys.argv[1:2] == ["--provider"]:
        provider(sys.argv[2], sys.argv[3:])
    elif sys.argv[1:2] == ["--server"]:
        asyncio.run(harness.serve(int(sys.argv[2]), script=THIS, prepare=prepare))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        options = parser.add_mutually_exclusive_group()
        options.add_argument("--once", dest="mode", action="store_const", const="once",
                             help="check an explicit one-attempt request")
        options.add_argument("--invalid", dest="mode", action="store_const", const="invalid",
                             help="verify a rejected input stays paused through a restart")
        exercise(parser.parse_args().mode or "director")

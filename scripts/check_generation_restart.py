"""Exercise hard stops in isolated FastAPI processes, including SQLite rollback.

Usage from a checkout: python scripts/check_generation_restart.py [case ...]
Requires backend test dependencies. Only local Python stands in for the CLI.
The receipt case waits for a real 30-second lease to expire.
"""
import argparse
import asyncio
from contextlib import closing, contextmanager
import json
import logging
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

THIS = Path(__file__).resolve()
ROOT = THIS.parents[1]
GUARD = THIS.with_name("isolated_tests")
FAULT = 73
OWNER = "restart-fixture"
EMAIL = "restart@example.test"
CASES = ("queued", "unknown", "receipt", "ready", "legacy", "unverified", "commit", "refund", "accounts")
REQUEST = dict(taskType="text2video", idea="海面上有五盏灯", duration=5, ratio="16:9",
               jimengModel="seedance2.0fast", resolution="720p")


def private_dir():
    guard = sys.modules.get("sitecustomize")
    if not getattr(guard, "ISOLATION_ACTIVE", False) or Path(guard.__file__).resolve().parent != GUARD:
        raise RuntimeError("Child needs the isolated Python I/O guard")
    base = Path(os.environ["DREAMINA_DATA_DIR"]).resolve().parent
    if not (base / "private-fixture").is_file():
        raise RuntimeError("No temporary fixture marker")
    return base


def provider(account, command):
    """Real child command. Record the account and operation even if validation fails."""
    base = private_dir()
    mode = (base / "private-fixture").read_text()
    with (base / "calls.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps([account, command[0]]) + "\n")
    home = base / "data" / "jimeng-accounts" / account
    expected = {
        "HOME": home, "USERPROFILE": home,
        "XDG_CONFIG_HOME": home / ".config", "XDG_DATA_HOME": home / ".local" / "share",
        "TOKEN_POOL_FILE": home / ".jimeng" / "token-pool.json",
        "JIMENG_BROWSER_COOKIES_FILE": home / ".jimeng" / "browser-cookies.json",
    }
    wrong = [key for key, path in expected.items() if Path(os.environ.get(key, "")) != path]
    with (base / "profiles.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps([account, command[0], wrong]) + "\n")
    if command[0] == "text2video":
        options = dict(zip(command[1::2], command[2::2]))
        assert options["--model_version"] == REQUEST["jimengModel"]
        assert options["--duration"] == "5" and options["--poll"] == "0"
        assert options["--video_resolution"] == "720p" and options["--ratio"] == "16:9"
        assert REQUEST["idea"] in options["--prompt"]
        receipt = "second" if "第二单" in options["--prompt"] else "first"
        response = {"submit_id": receipt, "gen_status": "success"}
    elif command[0] == "query_result":
        receipt = "second" if mode == "unknown" or account == "qa-b" else "first"
        assert f"--submit_id={receipt}" in command
        target = Path(command[command.index("--download_dir") + 1]).resolve() / "clip.mp4"
        if not target.is_relative_to(base / "data"):
            raise RuntimeError("Unexpected download location")
        if mode == "refund":
            response = {"submit_id": receipt, "gen_status": "failed", "fail_reason": "content rejected"}
        else:
            # An old local cache may be reused if recovery picks the original path.
            if mode != "unverified" or not target.exists():
                target.write_bytes((base / "source.mp4").read_bytes())
            response = {"submit_id": receipt, "gen_status": "success", "downloaded_files": [str(target)]}
    else:
        raise ValueError("Unexpected provider command")
    print(json.dumps(response), flush=True)


def inject_fault(base, mode, store, service, cli):
    def crash():
        (base / "cut").write_text(mode)
        # Deliberately skip cleanup in the disposable server process only.
        os._exit(FAULT)

    if mode == "queued":
        # submit_many commits the order and debit before touching its in-memory queue.
        service.generation_scheduler._enqueue = lambda *args, **kwargs: crash()
    if mode == "unknown":
        run_json = cli.run_cli_json

        async def after_cli(args, **kwargs):
            result = await run_json(args, **kwargs)
            if "text2video" in args:
                crash()
            return result

        cli.run_cli_json = after_cli
    if mode == "commit":
        upsert = store.upsert_agent_run

        def during_commit(record, *args, **kwargs):
            result = upsert(record, *args, **kwargs)
            if record.get("status") == "completed":
                assert kwargs["connection"].in_transaction
                crash()
            return result

        store.upsert_agent_run = during_commit
    if mode == "unverified":
        from backend import upload_service

        def fail_read(path):
            assert path.name == "clip.mp4"
            raise OSError("synthetic first read failure")

        upload_service.fingerprint_video = fail_read
    if mode in {"receipt", "ready", "legacy", "unverified", "refund", "accounts"}:
        write = service._write_runtime_snapshot

        def after_snapshot(payload, shots):
            saved = write(payload, shots)
            if saved and payload["userId"] == OWNER:
                if mode == "receipt" and any(shot.get("externalTaskId") == "first" for shot in shots):
                    crash()
                if mode in {"ready", "legacy", "unverified", "accounts"} and payload.get("stage") == "result_ready":
                    crash()
                if mode == "refund" and payload.get("status") == "failed" and not payload.get("creditRefundedAt"):
                    crash()
            return saved

        service._write_runtime_snapshot = after_snapshot


async def serve(number, *, script=THIS, prepare=None):
    base = private_dir()
    mode = (base / "private-fixture").read_text()
    sys.path.insert(0, str(ROOT))
    import uvicorn
    from backend import main, app_config, agent_service as service, auth, jimeng_cli
    from backend.schemas import UserRecord
    from backend.test_video_container import MP4_BYTES

    store = app_config.get_state_store()
    if not store.database_path.resolve().is_relative_to(base):
        raise RuntimeError("Unexpected database")
    if number == 1:
        tag = b"\x00\x00\x00\x0bfreeAAA" if mode == "unverified" else b""
        (base / "source.mp4").write_bytes(MP4_BYTES + tag)
        store.upsert_user(UserRecord(
            id=OWNER, email=EMAIL, name="Restart", passwordHash=auth.hash_password(os.environ["QA_PASSWORD"]),
            creditBalance=1000, createdAt=time.time(),
        ).model_dump())
        inject_fault(base, mode, store, service, jimeng_cli)

    async def refresh(account_id, **kwargs):
        assert account_id in {"qa-a", "qa-b"}
        return store.update_jimeng_account(account_id, {"officialLoginState": "logged_in", "healthState": "healthy"})

    # Run real account initialization. Stub external login checks only.
    assert service.jimeng_account_pool.accounts_dir == base / "data" / "jimeng-accounts"
    service.jimeng_account_pool.refresh_account = refresh
    service.external_provider_accounts = lambda: []
    service.cli_public_status = lambda: {"officialCliAvailable": True}
    jimeng_cli.resolve_dreamina_command = lambda: None
    jimeng_cli.resolve_legacy_cli_command = lambda: None
    for account in service.configured_generation_accounts:
        assert account.command == (sys.executable, str(script), "--provider", account.id)
    if prepare is not None:
        prepare(base, number, store, service)

    logging.getLogger().setLevel(logging.WARNING)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        config = uvicorn.Config(main.app, lifespan="on", ws="none", log_level="warning",
                                access_log=False, timeout_graceful_shutdown=5)
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started and not task.done():
            await asyncio.sleep(0.01)
        if task.done():
            await task
            raise RuntimeError("Fixture server stopped during startup")
        marker = base / f"port-{number}"
        temporary = marker.with_suffix(".part")
        temporary.write_text(str(listener.getsockname()[1]))
        temporary.replace(marker)
        while not (base / f"finish-{number}").exists() and not task.done():
            await asyncio.sleep(0.05)
        server.should_exit = True
        await task
        assert not main.runtime_state.active_workers


def inspect_db(base, count=1):
    database = base / "data" / "dreamina_state.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        rows = db.execute("SELECT id, status, stage FROM agent_runs WHERE user_id=? ORDER BY created_at", (OWNER,))
        runs = list(rows)
        assert len(runs) == count
        rid, status, stage = runs[0]
        shot, = [json.loads(row[0]) for row in db.execute("SELECT payload FROM shots WHERE run_id=?", (rid,))]
        balance, = db.execute("SELECT credit_balance FROM users WHERE id=?", (OWNER,)).fetchone()
        entries = list(db.execute(
            "SELECT run_id, amount FROM credit_transactions WHERE user_id=? ORDER BY created_at", (OWNER,),
        ))
        for key, _, _ in runs:
            amounts = [amount for order, amount in entries if order == key]
            assert amounts in ([-10], [-10, 10]), amounts
        ledger = [amount for _, amount in entries]
        assert balance == 1000 + sum(ledger)
        return rid, dict(status=status, stage=stage, receipt=shot.get("externalTaskId"), owner=shot.get("accountId"),
                         ledger=ledger, balance=balance,
                         leases=db.execute("SELECT COUNT(*) FROM jimeng_account_leases").fetchone()[0])


def environment(base):
    home = base / "home"
    home.mkdir()
    env = {key: v for key, v in os.environ.items() if key.upper() in {
        "SYSTEMROOT", "PATH", "PATHEXT", "WINDIR", "COMSPEC", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    }}
    env.update(
        ENV="development", CI="true", PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=str(GUARD), TEMP=str(base), TMP=str(base), HOME=str(home), USERPROFILE=str(home),
        APPDATA=str(home / "Roaming"), LOCALAPPDATA=str(home / "Local"),
        XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / "share"),
        TOKEN_POOL_FILE=str(home / "pool.json"), DREAMINA_DATA_DIR=str(base / "data"),
        DREAMINA_AUTH_SECRET=secrets.token_hex(32), DREAMINA_CLI_WORKDIR=str(home),
        DREAMINA_GENERATION_LEASE_TTL_SECONDS="30", QA_PASSWORD=secrets.token_hex(15),
    )
    return env


@contextmanager
def server(base, env, number, mode, *, script=THIS, crash_expected=None):
    import httpx

    if crash_expected is None:
        crash_expected = number == 1
    # Reverse account priority on receipt recovery. Never query a paid task on B.
    accounts = ["qa-a", "qa-b"] if mode == "accounts" else ["qa-a"]
    if number == 2 and mode in ("receipt", "legacy", "unverified", "accounts"):
        accounts = ["qa-b", "qa-a"]
    env["DREAMINA_ACCOUNTS_JSON"] = json.dumps([
        dict(id=a, backend="dreamina", command=[sys.executable, str(script), "--provider", a]) for a in accounts
    ])
    marker = base / f"port-{number}"
    diagnostics = base / f"child-{number}.log"
    with diagnostics.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, str(script), "--server", str(number)], env=env, cwd=ROOT,
                                stdout=log, stderr=subprocess.STDOUT)
        try:
            limit = time.monotonic() + 45
            while not marker.exists() and proc.poll() is None and time.monotonic() < limit:
                time.sleep(0.04)
            assert marker.is_file(), "startup failed"
            url = "http://127.0.0.1:" + str(int(marker.read_text()))
            with httpx.Client(base_url=url, trust_env=False, timeout=12) as api:
                response = api.post("/auth/login", json={"email": EMAIL, "password": env["QA_PASSWORD"]})
                assert response.status_code == 200, ("login", response.status_code)
                api.headers["Authorization"] = "Bearer " + response.json()["token"]
                yield api
            if crash_expected:
                assert proc.wait(25) == FAULT and (base / "cut").read_text() == mode
            else:
                (base / f"finish-{number}").touch()
                assert proc.wait(20) == 0
        except BaseException:
            print(diagnostics.read_text(encoding="utf-8", errors="replace")[-2000:], file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                (base / f"finish-{number}").touch()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(10)


def read_result(api, rid, mode, base):
    limit = time.monotonic() + 80
    while time.monotonic() < limit:
        detail = api.get("/agent/runs/" + rid)
        assert detail.status_code == 200
        status = detail.json()
        if status["status"] in ("completed", "failed"):
            break
        time.sleep(0.2)
    if mode == "unknown":
        assert status["stage"] == "manual_reconciliation" and not status.get("finalVideoUrl")
    elif mode == "refund":
        assert status["status"] == "failed" and not status.get("finalVideoUrl")
    else:
        assert status["status"] == "completed", status["stage"]
        url = status["finalVideoUrl"]
        assert url.startswith("/api/outputs/")
        clip = api.get(url.removeprefix("/api"))
        assert clip.status_code == 200 and clip.content == (base / "source.mp4").read_bytes()


def exercise(mode):
    import httpx

    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="dreamina-restart-") as directory:
        base = Path(directory).resolve()
        (base / "private-fixture").write_text(mode)
        env = environment(base)
        headers = {"Idempotency-Key": "restart-" + mode}
        with server(base, env, 1, mode) as api:
            try:
                response = api.post("/agent/runs", headers=headers, json=REQUEST)
            except (httpx.RemoteProtocolError, httpx.ReadError):
                pass  # The process can exit before the browser sees the response.
            else:
                assert response.status_code == 200, response.status_code
        rid, before = inspect_db(base)
        print("cut", mode, before, flush=True)
        assert before["ledger"] == [-10]
        assert before["receipt"] == (None if mode in ("queued", "unknown") else "first")
        if mode in ("ready", "legacy", "unverified", "commit", "accounts"):
            assert before["stage"] == "result_ready"
        if mode in ("legacy", "accounts"):
            # The old format persisted the receipt but no file fingerprint.
            # Damage only the private copy between crash and restart.
            with closing(sqlite3.connect(base / "data" / "dreamina_state.sqlite3")) as db, db:
                assert db.execute(
                    "UPDATE shots SET payload=json_remove(payload, '$.receivedMediaDigests') WHERE run_id=?",
                    (rid,),
                ).rowcount == 1
            clip, = (base / "data").rglob("clip.mp4")
            assert clip.read_bytes() == (base / "source.mp4").read_bytes()
            clip.write_bytes(clip.read_bytes()[:-1])
        if mode == "unverified":
            clip, = (base / "data").rglob("clip.mp4")
            assert clip.read_bytes() == (base / "source.mp4").read_bytes()
            clip.write_bytes(clip.read_bytes()[:-3] + b"BBB")
        if mode == "queued":
            assert before["status"] == "queued" and not (base / "calls.jsonl").exists()

        with server(base, env, 2, mode) as api:
            response = api.post("/agent/runs", headers=headers, json=REQUEST)
            assert response.status_code == 200 and response.json()["id"] == rid
            read_result(api, rid, mode, base)
            assert api.post("/agent/runs", headers=headers, json=REQUEST).json()["id"] == rid
            if mode in ("unknown", "accounts"):
                # The first order no longer occupies a slot.
                assert inspect_db(base)[1]["leases"] == 0
                assert len((base / "calls.jsonl").read_text().splitlines()) == (1 if mode == "unknown" else 3)
                fresh = dict(REQUEST, idea=REQUEST["idea"] + " 第二单")
                launched = time.monotonic()
                new = api.post("/agent/runs", headers={"Idempotency-Key": "new-order"}, json=fresh)
                assert new.status_code == 200 and new.json()["id"] != rid
                read_result(api, new.json()["id"], "new", base)
                print("fresh order seconds", round(time.monotonic() - launched, 2))

        other, after = inspect_db(base, 2 if mode in ("unknown", "accounts") else 1)
        calls = [json.loads(line) for line in (base / "calls.jsonl").read_text().splitlines()]
        print("restart", mode, after, "calls", calls, "seconds", round(time.monotonic() - start, 2), flush=True)
        assert rid == other and after["leases"] == 0 and after["owner"] == "qa-a"
        if mode == "unknown":
            assert after["stage"] == "manual_reconciliation"
        assert after["ledger"] == {"refund": [-10, 10], "unknown": [-10, -10], "accounts": [-10, -10]}.get(mode, [-10])
        assert after["receipt"] == (None if mode == "unknown" else "first")
        expected = ([["qa-a", "text2video"]] * (2 if mode == "unknown" else 1)
                    + [["qa-a", "query_result"]] * (2 if mode in ("legacy", "unverified", "accounts") else 1))
        if mode == "accounts":
            expected.extend([["qa-b", "text2video"], ["qa-b", "query_result"]])
        assert calls == expected, (calls, expected)
        profiles = [json.loads(line) for line in (base / "profiles.jsonl").read_text().splitlines()]
        assert profiles == [[*call, []] for call in calls], profiles


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O to enable assertions")
    if sys.argv[1:2] == ["--provider"]:
        provider(sys.argv[2], sys.argv[3:])
    elif sys.argv[1:2] == ["--server"]:
        asyncio.run(serve(int(sys.argv[2])))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("cases", nargs="*", help=", ".join(CASES))
        for case in parser.parse_args().cases or CASES:
            if case not in CASES:
                parser.error("unknown case")
            exercise(case)

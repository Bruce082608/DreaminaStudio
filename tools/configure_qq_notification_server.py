"""Securely configure and test the production QQ notification bot over SSH."""

from __future__ import annotations

import base64
import getpass
import json
import subprocess
import sys
from pathlib import Path


APP_ID = "1905201042"
GROUP_OPEN_ID = "AE766AC9CAF53A37DFF9F144FD80145A"
SERVER = "root@43.129.24.162"
CONTAINER = "dreamina_backend"
SSH_KEY = Path.home() / ".ssh" / "id_ed25519"
RESULT_PATH = Path(__file__).with_name("qq_notification_config_result.local")


REMOTE_CODE = r'''import asyncio
import json
import sys
import time

import main


async def configure() -> dict:
    payload = json.load(sys.stdin)
    settings = main.NotificationSettings(
        qqBotEnabled=True,
        qqBotAppId=payload["appId"],
        qqBotClientSecret=payload["clientSecret"],
        qqBotGroupOpenId=payload["groupOpenId"],
        updatedAt=time.time(),
    )
    await main.get_qq_bot_access_token(settings, force_refresh=True)
    result = await main.send_qq_group_message(
        "【Dreamina Studio 测试通知】\nQQ 群充值提醒配置成功。",
        settings=settings,
    )
    main.save_notification_settings(settings)
    return {
        "status": "configured",
        "messageId": result.get("id"),
        "appId": settings.qqBotAppId,
        "groupOpenId": settings.qqBotGroupOpenId,
    }


try:
    print(json.dumps(asyncio.run(configure()), ensure_ascii=False))
except Exception as exc:
    print(json.dumps({
        "status": "error",
        "errorType": type(exc).__name__,
        "message": str(exc),
    }, ensure_ascii=False))
    raise SystemExit(1)
'''


def main() -> None:
    print("Dreamina Studio - QQ 群通知服务器配置")
    print(f"AppID：{APP_ID}")
    print(f"群 OpenID：{GROUP_OPEN_ID}")
    print("配置会在测试消息发送成功后写入生产服务器。\n")

    secret = getpass.getpass("请输入机器人 AppSecret（输入时不会显示）：").strip()
    if not secret:
        raise SystemExit("AppSecret 不能为空。")
    if not SSH_KEY.is_file():
        raise SystemExit(f"SSH key 不存在：{SSH_KEY}")

    encoded_code = base64.b64encode(REMOTE_CODE.encode("utf-8")).decode("ascii")
    remote_command = (
        f"docker exec -i {CONTAINER} python -c \""
        f"import base64; exec(base64.b64decode('{encoded_code}'))\""
    )
    payload = json.dumps(
        {
            "appId": APP_ID,
            "clientSecret": secret,
            "groupOpenId": GROUP_OPEN_ID,
        },
        ensure_ascii=False,
    )

    print("\n正在验证 QQ 凭据并发送测试通知……")
    completed = subprocess.run(
        [
            "ssh",
            "-i",
            str(SSH_KEY),
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            SERVER,
            remote_command,
        ],
        input=payload,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    secret = ""
    payload = ""

    stdout = completed.stdout.strip()
    stderr = completed.stderr.strip()
    if stdout:
        print(stdout)
    if completed.returncode != 0:
        safe_result = {
            "status": "error",
            "returnCode": completed.returncode,
            "message": stdout or stderr or "远程配置失败",
        }
        RESULT_PATH.write_text(
            json.dumps(safe_result, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        raise SystemExit("配置失败，请保留窗口并通知 Codex。")

    try:
        result = json.loads(stdout.splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise SystemExit("服务器返回了无法识别的结果。") from exc

    RESULT_PATH.write_text(
        json.dumps(result, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print("\n[OK] QQ 群通知已启用并完成测试。")


if __name__ == "__main__":
    main()

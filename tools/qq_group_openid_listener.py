"""Temporarily listen for a QQ group @mention and capture its group_openid."""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

import botpy
from botpy.connection import ConnectionState
from botpy.message import GroupMessage


OUTPUT_PATH = Path(__file__).with_name("qq_group_openid.local")
STATE_PATH = Path(__file__).with_name("qq_group_openid_listener_state.local")


def write_state(status: str, environment: str, detail: str = "") -> None:
    lines = [f"status={status}", f"environment={environment}"]
    if detail:
        lines.append(f"detail={detail}")
    STATE_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def install_group_message_create_compatibility() -> None:
    """Teach qq-botpy 1.2.1 how to parse QQ's newer full-group event."""

    if hasattr(ConnectionState, "parse_group_message_create"):
        return

    def parse_group_message_create(self: ConnectionState, payload: dict) -> None:
        message = GroupMessage(
            self.api,
            payload.get("id"),
            payload.get("d", {}),
        )
        self._dispatch("group_message_create", message)

    ConnectionState.parse_group_message_create = parse_group_message_create


class GroupOpenIdListener(botpy.Client):
    async def on_ready(self) -> None:
        write_state("connected", "production" if not self.http.is_sandbox else "sandbox")
        print("\n[OK] 机器人已连接。")
        print("请在目标 QQ 群里 @机器人 发送任意文字，程序会自动保存群 OpenID。\n")

    async def on_group_at_message_create(self, message: GroupMessage) -> None:
        await self._capture_group_openid(message, "GROUP_AT_MESSAGE_CREATE")

    async def on_group_message_create(self, message: GroupMessage) -> None:
        await self._capture_group_openid(message, "GROUP_MESSAGE_CREATE")

    async def _capture_group_openid(
        self,
        message: GroupMessage,
        event_name: str,
    ) -> None:
        group_openid = (message.group_openid or "").strip()
        if not group_openid:
            print(f"[WARN] 收到 {event_name}，但事件中没有 group_openid。")
            return

        OUTPUT_PATH.write_text(group_openid + "\n", encoding="utf-8")
        write_state(
            "captured",
            "production" if not self.http.is_sandbox else "sandbox",
            group_openid,
        )
        print("\n" + "=" * 68)
        print(f"事件类型：{event_name}")
        print(f"群 OpenID：{group_openid}")
        print(f"已保存到：{OUTPUT_PATH}")
        print("=" * 68)
        print("现在可按 Ctrl+C 停止监听器。")


def main() -> None:
    print("Dreamina Studio - QQ 群 OpenID 获取工具")
    print("AppSecret 只在本机内存中使用，输入时不会显示。\n")

    install_group_message_create_compatibility()

    appid = input("请输入机器人 AppID：").strip()
    secret = getpass.getpass("请输入机器人 AppSecret：").strip()
    if not appid or not secret:
        raise SystemExit("AppID 和 AppSecret 不能为空。")

    force_production = "--production" in sys.argv[1:]
    if force_production:
        is_sandbox = False
    else:
        environment = input("选择环境：[1] 沙箱（默认）  [2] 正式：").strip()
        is_sandbox = environment != "2"

    environment_name = "sandbox" if is_sandbox else "production"
    write_state("connecting", environment_name)
    print(f"\n正在连接{'沙箱' if is_sandbox else '正式'}环境……")

    intents = botpy.Intents(public_messages=True)
    client = GroupOpenIdListener(intents=intents, is_sandbox=is_sandbox)
    client.run(appid=appid, secret=secret)


if __name__ == "__main__":
    main()

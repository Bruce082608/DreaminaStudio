"""Match a destructive tool call to the user's actual instruction and live target."""
import re
from typing import Literal

from fastapi import HTTPException


_PREFIX = r"(?:(?:请|麻烦)\s*)?(?:帮我\s*)?(?:直接|立即|现在)?\s*"
_DELETE = r"(?:删除|删掉|移除)"
_RUN = r"(?:生成任务|任务|生成记录|历史记录|作品|视频|图片|记录)"
_SEPARATORS = re.compile(r"[、,，\s]+")
_LABELS = {"folder": r"(?:输出)?文件夹", "asset": r"(?:资产库)?(?:素材|资产)"}


def run_instruction(text: str, run_ids: list[str], *, cancel: bool) -> Literal["execute", "confirm", "deny"]:
    """Natural descriptions need the existing confirmation card.

    A precise instruction grants authority only for the full list of opaque
    IDs typed by the user. A different or expanded list cannot create a card.
    """
    verb = r"(?:取消|停止生成)" if cancel else _DELETE
    match = re.fullmatch(_PREFIX + verb + r"\s*(.+)", text.strip().rstrip("。！!"))
    if not match:
        return "deny"
    target = match[1].strip()
    if re.search(r"[?？]|重试|跟进|文件夹|素材|资产|不要|保留|不删|别删", target):
        return "deny"
    ids = re.sub(rf"^(?:{_RUN}\s*)?(?:(?:编号|ID)\s*)?[:：]?\s*", "", target, flags=re.I)
    selected = {key.strip() for key in run_ids if key.strip()}
    if selected and all(re.fullmatch(r"[A-Za-z0-9_-]+", key) for key in selected):
        if set(_SEPARATORS.split(ids)) == selected:
            return "execute"
    if re.search(r"[A-Za-z_-]", target) or not re.search(_RUN, target):
        return "deny"
    return "confirm"


def require_named_target(
    connection, *, user_id: str, conversation_id: str, text: str, kind: Literal["asset", "folder"], key: str,
) -> None:
    """Run inside the same write transaction as the delete, after session validation."""
    active = connection.execute(
        "SELECT 1 FROM studio_agent_conversations WHERE id=? AND user_id=? AND execution_mode='auto'",
        (conversation_id, user_id),
    ).fetchone()
    if not active:
        raise HTTPException(status_code=409, detail="对话已关闭或全托管已关闭，未执行删除。")
    instruction = re.fullmatch(
        _PREFIX + _DELETE + r"\s*" + _LABELS[kind] + r"\s*[:：]?\s*(.+)", text.strip().rstrip("。！!"),
    )
    label = "文件夹" if kind == "folder" else "素材"
    if not instruction:
        raise HTTPException(status_code=409, detail=f"未收到明确的删除{label}指令，数据保持不变。")

    target = instruction[1].strip()
    identifier = re.fullmatch(r"(?:ID|编号)\s*[:：]?\s*([A-Za-z0-9_:-]+)", target, flags=re.I)
    named = re.fullmatch(r'「([^」]+)」|“([^”]+)”|"([^"]+)"', target)
    if identifier and identifier[1] == key:
        return
    if named:
        name = next(value for value in named.groups() if value is not None)
        if kind == "folder":
            rows = connection.execute(
                "SELECT group_key FROM history_folders WHERE user_id=? AND name=? AND group_key LIKE 'folder:%' LIMIT 2",
                (user_id, name),
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT id FROM uploaded_references WHERE user_id=? AND name=?
                   AND json_extract(payload, '$.inLibrary')=1 LIMIT 2""",
                (user_id, name),
            ).fetchall()
        if len(rows) == 1 and rows[0][0] == key:
            return
    raise HTTPException(
        status_code=409,
        detail=f"未能唯一核对{label}，未删除。请使用“删除{label}「完整名称」”或“删除{label} ID 编号”，也可手动操作。",
    )

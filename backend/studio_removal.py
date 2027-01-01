"""Recheck the conversation mode inside the deletion transaction."""

from fastapi import HTTPException


def require_auto_mode(connection, *, user_id: str, conversation_id: str) -> None:
    active = connection.execute(
        "SELECT 1 FROM studio_agent_conversations WHERE id=? AND user_id=? AND execution_mode='auto'",
        (conversation_id, user_id),
    ).fetchone()
    if not active:
        raise HTTPException(status_code=409, detail="对话已关闭或全托管已关闭，未执行删除。")

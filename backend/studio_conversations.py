"""AI 导演 conversation retention.

Each user keeps only the newest ``STUDIO_AGENT_MAX_CONVERSATIONS``
conversations (by last activity). Older ones are deleted when a new
conversation starts, and once for every user at startup. A conversation that
is busy right now (a reply streaming, the director following up, or a plan
still submitting shots) is skipped and removed on a later pass.

Deleting a conversation keeps its plans' generated runs in the workspace
history; it only stops their automatic follow-up and closes proposals that
could only be approved from the deleted conversation.
"""

import logging
from typing import Optional

try:
    from . import app_config, studio_actions, studio_agent
    from .app_config import get_state_store
    from .schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import app_config
    import studio_actions
    import studio_agent
    from app_config import get_state_store
    from schemas import UserRecord

logger = logging.getLogger("dreamina_backend")


async def delete_conversation(conversation_id: str, user: UserRecord) -> bool:
    await studio_actions.stop_conversation_retries(conversation_id, user)
    await studio_actions.dismiss_conversation_proposals(conversation_id, user)
    return get_state_store().delete_studio_conversation(conversation_id=conversation_id, user_id=user.id)


def _busy(conversation_id: str, user: UserRecord) -> bool:
    return (
        conversation_id in studio_agent.active_conversations
        or studio_actions.conversation_has_running_plan(conversation_id, user)
    )


async def prune_conversations(user: UserRecord, *, keep: Optional[int] = None) -> int:
    """Delete this user's conversations beyond the newest ``keep``; returns how many."""
    keep = app_config.STUDIO_AGENT_MAX_CONVERSATIONS if keep is None else max(1, int(keep))
    removed = 0
    for conversation in get_state_store().list_studio_conversations(user_id=user.id, limit=None, offset=keep):
        conversation_id = conversation["id"]
        if _busy(conversation_id, user):
            continue
        try:
            removed += await delete_conversation(conversation_id, user)
        except Exception:
            logger.exception("Could not delete old AI director conversation %s", conversation_id)
    if removed:
        logger.info("Deleted %d old AI director conversation(s) for user %s", removed, user.id)
    return removed


async def prune_all_conversations() -> int:
    store = get_state_store()
    removed = 0
    for user_id in store.list_users_with_more_conversations_than(app_config.STUDIO_AGENT_MAX_CONVERSATIONS):
        try:
            user = UserRecord(**store.get_user(user_id=user_id))
        except Exception:
            logger.warning("Skipping conversation retention for unreadable user %s", user_id, exc_info=True)
            continue
        removed += await prune_conversations(user)
    return removed


async def startup_sweep() -> None:
    try:
        await prune_all_conversations()
    except Exception:
        logger.exception("AI director conversation retention sweep failed")

"""Wakes the AI 导演 when an approved plan has new results.

The plan dispatcher (``studio_actions``) queues events on a plan: a shot whose
run failed, and "all shots succeeded". This worker turns them into one system
message in the plan's conversation, runs the assistant on it in the
background (no browser needed), and stores the reply with the conversation.
The server retries from the approved request even if the assistant is
unavailable. The assistant reports progress and delivers completed plans.

A conversation is only written by one thing at a time: while the user's chat
stream is open the director waits, and while the director works the chat
endpoint asks the user to wait.
"""

import asyncio
import logging
import time
from typing import Dict

from fastapi import HTTPException
try:
    from .performance import run_blocking
except ImportError:  # pragma: no cover
    from performance import run_blocking

from pydantic_ai.messages import ModelMessagesTypeAdapter

try:
    from . import studio_actions, studio_agent
    from .app_config import get_state_store
    from .schemas import UserRecord
    from .settings_service import effective_studio_agent_config
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import studio_actions
    import studio_agent
    from app_config import get_state_store
    from schemas import UserRecord
    from settings_service import effective_studio_agent_config

logger = logging.getLogger("dreamina_backend")

DIRECTOR_INTERVAL_SECONDS = 5.0
MAX_PARALLEL_DIRECTOR_RUNS = 3

# Conversation id -> the background run handling it.
director_tasks: Dict[str, asyncio.Task] = {}


def is_working(conversation_id: str) -> bool:
    return conversation_id in director_tasks


def assistant_available() -> bool:
    config = effective_studio_agent_config()
    return bool(config.enabled and config.api_key)


async def schedule_director_runs() -> int:
    """Start a background run for each plan with new events; returns how many started."""
    started = 0
    available = assistant_available()
    for action in studio_actions.plans_waiting_for_director():
        action_id = action["id"]
        conversation_id = action["conversationId"]
        payload = action["payload"]
        if not studio_actions.autopilot_enabled(payload):
            # Nobody can follow up: let the plan settle on its own.
            await studio_actions.drop_events(action_id)
            await studio_actions.dispatch_plan(action_id)
            continue
        if (
            not available
            or float(payload.get("directorRetryAt") or 0) > time.time()
            or conversation_id in studio_agent.active_conversations
            or conversation_id in director_tasks
            or len(director_tasks) >= MAX_PARALLEL_DIRECTOR_RUNS
        ):
            # Keep the notices, but do not make generation wait for DeepSeek.
            if await studio_actions.prepare_original_retries(action_id):
                await studio_actions.dispatch_plan(action_id)
            continue
        # Claimed before the task starts so ordinary chat replies wait.
        if not studio_actions.can_follow_up(action_id, payload):
            continue
        studio_agent.active_conversations.add(conversation_id)
        studio_actions.director_busy.add(action_id)
        task = asyncio.create_task(run_director(action_id, conversation_id))
        director_tasks[conversation_id] = task
        task.add_done_callback(lambda _task, key=conversation_id: director_tasks.pop(key, None))
        started += 1
    return started


async def run_director(action_id: str, conversation_id: str) -> None:
    store = get_state_store()
    try:
        action = store.get_studio_action(action_id)
        if (
            not action
            or action["status"] not in {studio_actions.STATUS_RUNNING, studio_actions.STATUS_PARTIAL}
            or not studio_actions.can_follow_up(action_id, action["payload"])
            or not action["payload"].get("events")
            or studio_actions.batch_has_pending_results(action["payload"])
        ):
            return
        events = list(action["payload"]["events"])
        try:
            user = UserRecord(**store.get_user(user_id=action["userId"]))
        except Exception:
            await studio_actions.drop_events(action_id, stop_following=True)
            return
        conversation = await run_blocking('director_conversation_read', store.get_studio_conversation, conversation_id)
        if not conversation or conversation["userId"] != user.id:
            # The conversation was deleted: there is nowhere to report to.
            await studio_actions.drop_events(action_id, stop_following=True)
            return

        notice = studio_actions.describe_events(action, events)
        reasoning_effort = conversation.get("reasoningEffort", "high")
        model_choice = conversation["modelChoice"]
        try:
            async with studio_agent.select_model(user, model_choice) as model:
                result = await studio_agent.studio_agent.run(
                    notice,
                    message_history=await run_blocking('director_history_load', studio_agent.load_history, conversation),
                    deps=studio_agent.StudioAgentDeps(
                        user=user,
                        conversation_id=conversation_id,
                        automatic_followup=True,
                        video_mode=conversation.get("videoMode", "preset"),
                        execution_mode=conversation.get("executionMode") or "confirm",
                    ),
                    model=model,
                    model_settings=model.reply_settings(reasoning_effort),
                    usage_limits=studio_agent.usage_limits_for(reasoning_effort),
                )
        except HTTPException as exc:
            if model_choice != "uncensored" or exc.status_code not in {403, 503}:
                raise
            await studio_actions.record_director_failure(action_id)
            return
        messages = result.new_messages()
        studio_agent.record_request_estimates(messages, model)
        async with studio_actions.plan_lock(action_id):
            current = store.get_studio_action(action_id)
            if not current or not studio_actions.can_follow_up(action_id, current["payload"]):
                return
            await run_blocking(
                "director_history_save", store.append_studio_conversation_messages,
                conversation_id=conversation_id, user_id=user.id,
                messages=ModelMessagesTypeAdapter.dump_python(messages, mode="json"),
            )
        await studio_actions.finish_events(action_id, [event["id"] for event in events])
    except Exception:
        logger.exception("AI director follow-up for plan %s failed", action_id)
        # Assistant outages do not consume a shot's generation retries
        # or silently switch off follow-up. Back off and keep the events.
        await studio_actions.record_director_failure(action_id)
    finally:
        studio_agent.active_conversations.discard(conversation_id)
        studio_actions.director_busy.discard(action_id)
        try:
            await studio_actions.dispatch_plan(action_id)
        except Exception:
            logger.exception("Studio plan %s dispatch after follow-up failed", action_id)


async def director_worker() -> None:
    while True:
        await asyncio.sleep(DIRECTOR_INTERVAL_SECONDS)
        try:
            await schedule_director_runs()
        except Exception:
            logger.exception("AI director scheduling failed")

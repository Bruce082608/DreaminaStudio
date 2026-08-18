"""In-process async pub/sub event bus.

Replaces per-connection database polling for realtime streams: producers
(notification creation, agent run persistence) publish events, SSE handlers
subscribe per user topic. Bounded queues protect the loop from slow clients;
overflowing subscribers drop events and fall back to their cursor-based
catch-up read.
"""
import asyncio
import logging
from typing import Any, Dict, List, Set

logger = logging.getLogger("dreamina_backend")

_SUBSCRIBER_QUEUE_MAX = 256


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Dict[str, Set[asyncio.Queue]] = {}

    def subscribe(self, topic: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_MAX)
        self._subscribers.setdefault(topic, set()).add(queue)
        return queue

    def unsubscribe(self, topic: str, queue: asyncio.Queue) -> None:
        queues = self._subscribers.get(topic)
        if not queues:
            return
        queues.discard(queue)
        if not queues:
            self._subscribers.pop(topic, None)

    def publish(self, topic: str, event: Dict[str, Any]) -> int:
        """Deliver an event to every subscriber of the topic.

        Returns the number of subscribers that accepted it. Full queues drop
        the event for that subscriber only (it will catch up from storage).
        """
        queues = list(self._subscribers.get(topic, ()))
        delivered = 0
        for queue in queues:
            try:
                queue.put_nowait(event)
                delivered += 1
            except asyncio.QueueFull:
                logger.warning("Event bus subscriber for %s is saturated; dropping event", topic)
        return delivered

    def subscriber_count(self, topic: str) -> int:
        return len(self._subscribers.get(topic, ()))

    def topics(self) -> List[str]:
        return sorted(self._subscribers)


def user_topic(user_id: str) -> str:
    return f"user:{user_id}"

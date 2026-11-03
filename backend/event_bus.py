"""In-process async pub/sub event bus.

Replaces per-connection database polling for realtime streams: producers
(notification creation, agent run persistence) publish events, SSE handlers
subscribe per user topic. Bounded queues protect the loop from slow clients;
overflowing subscribers drop events and fall back to their cursor-based
catch-up read.

Producers may run off the event loop (sync FastAPI routes run in a thread
pool), so publishing from another thread hands the event to the subscriber's
loop with call_soon_threadsafe. asyncio.Queue is not thread-safe, and a plain
put_nowait from a worker thread would not wake a waiting SSE stream.
"""
import asyncio
import logging
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger("dreamina_backend")

_SUBSCRIBER_QUEUE_MAX = 256


def _running_loop() -> Optional[asyncio.AbstractEventLoop]:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


class EventBus:
    def __init__(self) -> None:
        # topic -> {queue: loop that owns the queue (None outside a loop)}
        self._subscribers: Dict[str, Dict[asyncio.Queue, Optional[asyncio.AbstractEventLoop]]] = {}
        self._lock = threading.Lock()

    def subscribe(self, topic: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_MAX)
        with self._lock:
            self._subscribers.setdefault(topic, {})[queue] = _running_loop()
        return queue

    def unsubscribe(self, topic: str, queue: asyncio.Queue) -> None:
        with self._lock:
            queues = self._subscribers.get(topic)
            if not queues:
                return
            queues.pop(queue, None)
            if not queues:
                self._subscribers.pop(topic, None)

    @staticmethod
    def _offer(topic: str, queue: asyncio.Queue, event: Dict[str, Any]) -> bool:
        try:
            queue.put_nowait(event)
            return True
        except asyncio.QueueFull:
            logger.warning("Event bus subscriber for %s is saturated; dropping event", topic)
            return False

    def publish(self, topic: str, event: Dict[str, Any]) -> int:
        """Deliver an event to every subscriber of the topic.

        Returns the number of subscribers that accepted (or were handed) it.
        Full queues drop the event for that subscriber only (it will catch up
        from storage).
        """
        with self._lock:
            subscribers = list(self._subscribers.get(topic, {}).items())
        current_loop = _running_loop()
        delivered = 0
        for queue, loop in subscribers:
            if loop is None or loop is current_loop:
                if self._offer(topic, queue, event):
                    delivered += 1
                continue
            if loop.is_closed():
                continue
            try:
                loop.call_soon_threadsafe(self._offer, topic, queue, event)
                delivered += 1
            except RuntimeError:
                # The loop closed between the check and the call.
                continue
        return delivered

    def subscriber_count(self, topic: str) -> int:
        with self._lock:
            return len(self._subscribers.get(topic, {}))

    def topics(self) -> List[str]:
        with self._lock:
            return sorted(self._subscribers)


def user_topic(user_id: str) -> str:
    return f"user:{user_id}"

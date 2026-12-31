"""Bounded, in-process event queues for SSE readers and the plan dispatcher.

Store each event *before* waking the reader. Posting the whole event to the
event loop would leave an unbounded callback backlog during a loop stall and
let a later, same-loop publish overtake an earlier worker-thread publish.
"""
import asyncio
import logging
import threading
from collections import OrderedDict
from typing import Any, Callable, Collection, Dict, Hashable, List, Optional

logger = logging.getLogger("dreamina_backend")

_SUBSCRIBER_QUEUE_MAX = 256
Event = Dict[str, Any]


class Subscription:
    """One reader, many publishers. Only the reader touches the asyncio event."""

    def __init__(
        self,
        *,
        types: Optional[Collection[str]],
        key: Optional[Callable[[Event], Hashable]],
        reconnect_on_overflow: bool,
    ) -> None:
        self._types = frozenset(types) if types is not None else None
        self._key = key
        self._reconnect_on_overflow = reconnect_on_overflow
        self._capacity = _SUBSCRIBER_QUEUE_MAX
        self._items: OrderedDict[Hashable, Event] = OrderedDict()
        self._lock = threading.Lock()
        self._ready = asyncio.Event()
        self._waiting: Optional[asyncio.AbstractEventLoop] = None
        self._overflow = False

    def offer(self, event: Event) -> bool:
        if self._types is not None and event.get("type") not in self._types:
            return False
        key = self._key(event) if self._key else object()
        with self._lock:
            if self._overflow and self._reconnect_on_overflow:
                return False
            if key in self._items:
                # A newer snapshot supersedes the pending one. Keep its order
                # relative to other runs as of this publication.
                self._items.move_to_end(key)
            elif len(self._items) >= self._capacity:
                if not self._overflow:
                    self._overflow = True
                    logger.warning("Event subscriber reached its %d item limit", self._capacity)
                return False
            self._items[key] = event
            loop, self._waiting = self._waiting, None
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._ready.set)
            except RuntimeError:  # Subscriber loop closed during teardown.
                return False
        return True

    def qsize(self) -> int:
        with self._lock:
            return len(self._items)

    def empty(self) -> bool:
        return self.qsize() == 0

    def _pop(self) -> Event:
        if not self._reconnect_on_overflow:
            self._overflow = False
        return self._items.popitem(last=False)[1]

    def get_nowait(self) -> Event:
        with self._lock:
            if not self._items:
                raise asyncio.QueueEmpty
            return self._pop()

    async def get(self) -> Optional[Event]:
        """Return None at a gap so SSE clients reconnect from the last good cursor."""
        while True:
            self._ready.clear()
            with self._lock:
                if self._items:
                    return self._pop()
                if self._overflow and self._reconnect_on_overflow:
                    return None
                self._waiting = asyncio.get_running_loop()
            await self._ready.wait()


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Dict[str, set[Subscription]] = {}
        self._lock = threading.Lock()

    def subscribe(
        self,
        topic: str,
        *,
        types: Optional[Collection[str]] = None,
        key: Optional[Callable[[Event], Hashable]] = None,
        reconnect_on_overflow: bool = False,
    ) -> Subscription:
        queue = Subscription(types=types, key=key, reconnect_on_overflow=reconnect_on_overflow)
        with self._lock:
            self._subscribers.setdefault(topic, set()).add(queue)
        return queue

    def unsubscribe(self, topic: str, queue: Subscription) -> None:
        with self._lock:
            queues = self._subscribers.get(topic)
            if not queues:
                return
            queues.discard(queue)
            if not queues:
                self._subscribers.pop(topic, None)

    def publish(self, topic: str, event: Event) -> int:
        """Return the number of subscribers that accepted this event."""
        with self._lock:
            subscribers = tuple(self._subscribers.get(topic, ()))
        return sum(queue.offer(event) for queue in subscribers)

    def subscriber_count(self, topic: str) -> int:
        with self._lock:
            return len(self._subscribers.get(topic, ()))

    def topics(self) -> List[str]:
        with self._lock:
            return sorted(self._subscribers)


def user_topic(user_id: str) -> str:
    return f"user:{user_id}"

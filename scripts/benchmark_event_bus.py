"""Measure a paused SSE loop using only synthetic in-process events."""
import asyncio
import json
import logging
import sys
import threading
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from backend.event_bus import EventBus, user_topic  # noqa: E402


async def measure(count: int, size: int) -> dict:
    bus = EventBus()
    topic = user_topic("qa")
    queue = bus.subscribe(topic)
    accepted = 0

    def produce() -> None:
        nonlocal accepted
        for i in range(count):
            accepted += bus.publish(topic, {"type": "ping", "data": f"{i}-" + "z" * size})

    worker = threading.Thread(target=produce)
    tracemalloc.start()
    started = time.monotonic()
    worker.start()
    worker.join()  # Consumers cannot advance until the simulated event-loop stall ends.
    queued = time.monotonic()
    held, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    await asyncio.sleep(0)
    resumed = time.monotonic()
    bus.unsubscribe(topic, queue)
    return {
        "sent": count, "payloadBytes": size, "accepted": accepted, "queue": queue.qsize(),
        "heldKiB": round(held / 1024, 1), "peakKiB": round(peak / 1024, 1),
        "produceMs": round((queued - started) * 1000, 1),
        "resumeMs": round((resumed - queued) * 1000, 1),
    }


if __name__ == "__main__":
    logging.disable(logging.WARNING)  # Don't include the legacy log storm in resume time.
    print(json.dumps([asyncio.run(measure(n, 1024)) for n in (2000, 20000, 50000)]))

"""Low-cardinality timing counters and cancellation-safe thread boundaries."""
import asyncio
import contextvars
import logging
import threading
import time
from collections import defaultdict

_lock = threading.Lock()
_timings = defaultdict(lambda: [0, 0.0, 0.0])
_lag = [0.0, 0.0]


def observe(name, seconds):
    with _lock:
        row = _timings[name]
        row[0] += 1
        row[1] += seconds
        row[2] = max(row[2], seconds)


async def finish_before_cancel(awaitable):
    """Keep admission/transaction locks until their background operation finishes."""
    task = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if task.done() and not task.cancelled():
            error = task.exception()
            if error:
                logging.getLogger('dreamina_backend').error('Operation failed during cancellation', exc_info=(type(error), error, error.__traceback__))
        raise


async def run_blocking(name, function, *args, _executor=None, **kwargs):
    def execute():
        started = time.perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            observe(name, time.perf_counter() - started)
    if _executor is None:
        return await finish_before_cancel(asyncio.to_thread(execute))
    context = contextvars.copy_context()
    return await finish_before_cancel(asyncio.get_running_loop().run_in_executor(_executor, context.run, execute))


async def event_loop_monitor():
    loop = asyncio.get_running_loop()
    while True:
        expected = loop.time() + 1.0
        await asyncio.sleep(1.0)
        lag = max(0.0, loop.time() - expected)
        with _lock:
            _lag[0] = lag
            _lag[1] = max(_lag[1], lag)


def metric_lines():
    with _lock:
        samples = {name: tuple(row) for name, row in _timings.items()}
        lag = tuple(_lag)
    lines = ['# TYPE dreamina_operation_seconds_sum counter', '# TYPE dreamina_operation_seconds_count counter',
             '# TYPE dreamina_operation_seconds_max gauge']
    for name, (count, total, maximum) in sorted(samples.items()):
        lines.extend([f'dreamina_operation_seconds_sum{{operation="{name}"}} {total}',
                      f'dreamina_operation_seconds_count{{operation="{name}"}} {count}',
                      f'dreamina_operation_seconds_max{{operation="{name}"}} {maximum}'])
    lines.extend(['# TYPE dreamina_event_loop_lag_seconds gauge', f'dreamina_event_loop_lag_seconds {lag[0]}',
                  '# TYPE dreamina_event_loop_lag_max_seconds gauge', f'dreamina_event_loop_lag_max_seconds {lag[1]}'])
    return lines

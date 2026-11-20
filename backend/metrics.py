"""Minimal Prometheus-format metrics without extra dependencies.

The endpoint is admin-protected (see routes/ops_routes.py) so it can be
scraped with a bearer token without exposing operational data publicly.
"""
import time
from typing import List
try:
    from .performance import metric_lines
except ImportError:  # pragma: no cover
    from performance import metric_lines

try:
    from . import agent_service, app_config
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service
    import app_config

PROCESS_STARTED_AT = time.time()

_RUN_STATUSES = ("queued", "generating", "reconciling", "completed", "failed")


def _gauge(name: str, help_text: str, value) -> List[str]:
    return [
        f"# HELP {name} {help_text}",
        f"# TYPE {name} gauge",
        f"{name} {value}",
    ]


def render_metrics() -> str:
    lines: List[str] = []
    lines.extend(metric_lines())

    scheduler = agent_service.generation_scheduler.snapshot()
    for key, help_text in (
        ("pending", "Tasks accepted by the scheduler and not finished yet."),
        ("queued", "Tasks waiting in the scheduler queue."),
        ("active", "Tasks currently executing on an account slot."),
        ("retrying", "Tasks waiting for a retry attempt."),
        ("completed", "Tasks completed since process start."),
        ("failed", "Tasks failed since process start."),
        ("retried", "Retry attempts performed since process start."),
    ):
        lines.extend(_gauge(f"dreamina_scheduler_{key}", help_text, scheduler.get(key, 0)))
    lines.extend(_gauge(
        "dreamina_scheduler_accounts_total",
        "Generation accounts registered with the scheduler.",
        scheduler.get("accountCount", 0),
    ))
    lines.extend(_gauge(
        "dreamina_scheduler_concurrency_available",
        "Account generation slots currently available.",
        scheduler.get("availableConcurrency", 0),
    ))

    store = app_config.get_state_store()
    with store.connection() as connection:
        lines.extend(_gauge(
            "dreamina_users_total",
            "Registered user accounts.",
            connection.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        ))
        lines.append("# HELP dreamina_agent_runs Video generation runs by status.")
        lines.append("# TYPE dreamina_agent_runs gauge")
        for status, count in connection.execute(
            "SELECT status, COUNT(*) FROM agent_runs GROUP BY status"
        ):
            lines.append(f'dreamina_agent_runs{{status="{status}"}} {count}')

    lines.extend(_gauge(
        "dreamina_process_uptime_seconds",
        "Seconds elapsed since the backend process started.",
        round(time.time() - PROCESS_STARTED_AT, 1),
    ))
    return "\n".join(lines) + "\n"

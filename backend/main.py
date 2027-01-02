"""Dreamina Studio backend composition root.

The historical single-file monolith was split into domain modules; this file
only wires the FastAPI application together and keeps backwards-compatible
re-exports for existing tests and tooling.

Module map:
- app_config: environment-driven settings, paths, StateStore singleton
- schemas: Pydantic request/response models
- runtime_state: process-local mutable caches and coordination primitives
- process_memory: allocator settings and release of idle memory
- auth: password hashing, tokens, rate limiting, signed output URLs
- deps: FastAPI authentication dependencies
- file_utils: atomic JSON persistence helpers
- billing_service: users, credit ledger and recharge workflows
- settings_service: agent/notification settings and submission control
- notification_service: in-app notifications and QQ bot delivery
- agent_service: video generation lifecycle, scheduling and reconciliation
- video_service: run creation, lookup and read-only helpers shared by routes and the assistant
- studio_agent: DeepSeek assistant ("AI 导演") tools and model wiring
- studio_actions: assistant proposals (plans, cancel/delete) that run after user approval
- local_agent: relay between the page and agents on a user's own computer
- studio_director: wakes the assistant on plan results so it retries failed shots and delivers
- routes/*: HTTP endpoints grouped by domain
"""
import asyncio
import json
import logging
import os
import time  # noqa: F401  (re-exported for backwards-compatible tests)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
try:
    from . import process_memory
    from .performance import event_loop_monitor
except ImportError:  # pragma: no cover
    import process_memory
    from performance import event_loop_monitor

process_memory.configure_allocator()  # before the heavy imports below


class JsonLogFormatter(logging.Formatter):
    """Single-line JSON log records for log shippers (DREAMINA_LOG_FORMAT=json)."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _omit_access_query(record: logging.LogRecord) -> bool:
    # Uvicorn passes (peer, method, request target, HTTP version, status)
    # to both its plain and colour formatters. Remove the query before any
    # handler formats it, keeping the route and status for diagnosis.
    args = record.args
    if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str) and "?" in args[2]:
        record.args = (*args[:2], args[2].partition("?")[0], *args[3:])
    return True


def configure_logging() -> None:
    logging.getLogger("uvicorn.access").addFilter(_omit_access_query)
    if os.getenv("DREAMINA_LOG_FORMAT", "").strip().lower() == "json":
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        root = logging.getLogger()
        root.handlers.clear()
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


configure_logging()
logger = logging.getLogger("dreamina_backend")

try:
    from . import agent_service, app_release_service, billing_service, notification_service, novel_model_catalog, operating_expenses, run_retries, runtime_state, studio_actions, studio_conversations, studio_director, studio_inspiration, upload_service
    from .app_config import CORS_ALLOWED_ORIGINS, IS_PRODUCTION
    from .routes import admin_routes, agent_routes, app_release_routes, auth_routes, billing_routes, briefing_routes, inspiration_routes, local_agent_routes, operating_routes, ops_routes, studio_agent_routes, worker_routes
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import agent_service
    import app_release_service
    import billing_service
    import notification_service
    import novel_model_catalog
    import operating_expenses
    import run_retries
    import runtime_state
    import studio_actions
    import studio_conversations
    import studio_director
    import studio_inspiration
    import upload_service
    from app_config import CORS_ALLOWED_ORIGINS, IS_PRODUCTION
    from routes import admin_routes, agent_routes, app_release_routes, auth_routes, billing_routes, briefing_routes, inspiration_routes, local_agent_routes, operating_routes, ops_routes, studio_agent_routes, worker_routes


def fastapi_docs_kwargs(is_production: bool) -> dict[str, str | None]:
    if is_production:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


app = FastAPI(
    title="Dreamina Studio Backend",
    description="Queue-based backend for Dreamina Studio with cookie pool routing and video generation.",
    version="1.0.0",
    **fastapi_docs_kwargs(IS_PRODUCTION),
)

# Enable CORS for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "Range"],
    expose_headers=["X-MFA-Required", "Retry-After", "X-Required-Credits", "X-Dreamina-Retired-Key", "Content-Range"],
)

app.include_router(auth_routes.router)
app.include_router(billing_routes.router)
app.include_router(admin_routes.router)
app.include_router(operating_routes.router)
app.include_router(briefing_routes.router)
app.include_router(agent_routes.router)
app.include_router(ops_routes.router)
app.include_router(studio_agent_routes.router)
app.include_router(studio_agent_routes.admin_router)
app.include_router(inspiration_routes.router)
app.include_router(local_agent_routes.router)
app.include_router(worker_routes.router)
app.include_router(app_release_routes.router)


@app.on_event("startup")
async def startup_event():
    try:
        await _start_services()
    except BaseException:
        # A failed ASGI startup is not followed by a shutdown event.
        await shutdown_event()
        raise


async def _start_services():
    await asyncio.to_thread(upload_service.configure_multipart_directory)
    await asyncio.to_thread(upload_service.cleanup_staging_files)
    await asyncio.to_thread(operating_expenses.post_due_monthly_expenses)
    runtime_state.active_workers.append(asyncio.create_task(event_loop_monitor(), name='event-loop-monitor'))
    # Models added from the official catalog, before stored tasks use them.
    await asyncio.to_thread(novel_model_catalog.load_registered_models)
    await asyncio.to_thread(billing_service.ensure_default_admin)
    await asyncio.to_thread(agent_service.restore_persistent_state)
    await asyncio.to_thread(agent_service.release_stale_generation_leases)
    await asyncio.to_thread(agent_service.recover_late_downloaded_runs)
    managed_accounts = await agent_service.jimeng_account_pool.initialize()
    agent_service.generation_scheduler.configure_startup_accounts([
        *managed_accounts, *agent_service.external_provider_accounts(),
    ])
    await agent_service.generation_scheduler.start()
    await agent_service.resume_persistent_tasks()
    runtime_state.active_workers.append(asyncio.create_task(
        run_retries.retry_worker(),
        name="workspace-auto-retry",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        agent_service.late_result_reconciliation_worker(),
        name="late-result-reconciliation",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        agent_service.jimeng_account_health_worker(),
        name="jimeng-account-health",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        agent_service.provider_recovery_worker(),
        name="provider-recovery",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        notification_service.qq_notification_delivery_worker(),
        name="qq-notification-delivery",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        agent_service.reference_cleanup_worker(),
        name="reference-cleanup",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        studio_actions.plan_dispatch_worker(),
        name="studio-plan-dispatch",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        studio_director.director_worker(),
        name="studio-director",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        studio_inspiration.worker(), name="studio-inspiration",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        operating_expenses.recurring_expense_worker(), name="operating-monthly-expenses",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        studio_conversations.startup_sweep(), name="studio-conversation-retention",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        process_memory.maintenance_worker(), name="process-memory",
    ))


@app.on_event("shutdown")
async def shutdown_event():
    for w in runtime_state.active_workers:
        w.cancel()
    await asyncio.gather(*runtime_state.active_workers, return_exceptions=True)
    runtime_state.active_workers.clear()
    await agent_service.generation_scheduler.stop()
    await agent_service.jimeng_account_pool.stop()
    upload_service.restore_multipart_directory()


# ==========================================
# Backwards-compatible re-exports
# ==========================================
# Older tests and tooling reference these names on the `main` module. They now
# live in domain modules; tests that need to patch configuration or singletons
# should patch the owning module (see the module map in this docstring).

try:
    from .app_config import (  # noqa: F401
        ALLOW_PUBLIC_REGISTRATION,
        AUTH_SECRET,
        DATA_DIR,
        DATABASE_URL,
        IS_PRODUCTION,
        LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
        LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        OUTPUTS_DIR,
        SETTINGS_FILE,
        TRANSACTIONS_FILE,
        TRUST_PROXY_HEADERS,
        UPLOADS_DIR,
        USERS_FILE,
        _migrated_store_paths,
        _state_store_cache,
        get_state_database_path,
        get_state_store,
    )
    from .auth import (  # noqa: F401
        create_auth_token,
        hash_password,
        login_email_failure_limiter,
        login_failure_limiter,
        login_ip_failure_limiter,
        redeem_attempt_limiter,
        redeem_failure_limiter,
        registration_limiter,
        reset_login_limiters,
        sign_output_url,
    )
    from .billing import FIRST_REGISTER_BONUS_CREDITS  # noqa: F401
    from .billing_service import (  # noqa: F401
        get_recharge_package,
        load_credit_transactions,
        load_users,
        save_users,
    )
    from .deps import get_current_user, require_admin, require_super_admin  # noqa: F401
    from .email_service import EmailDeliveryError  # noqa: F401
    from .agent_service import (  # noqa: F401
        execute_generation_task,
        finalize_single_run,
        handle_generation_failure,
        is_retryable_generation_error,
        load_agent_run_from_store,
        maybe_refund_failed_run,
        persist_agent_run,
    )
    from .routes.agent_routes import create_agent_run, get_my_agent_runs  # noqa: F401
    from .runtime_state import (  # noqa: F401
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        shots_db,
        uploaded_references,
    )
    from .schemas import (  # noqa: F401
        RECHARGE_CLOSED_MESSAGE,
        REGISTRATION_CLOSED_MESSAGE,
        AgentCreatePayload,
        AgentRun,
        AgentRunScene,
        Shot,
        UploadedReference,
        UserRecord,
    )
    from .security_utils import sign_download_path  # noqa: F401
    from .state_store import RecordNotFoundError  # noqa: F401

    generation_scheduler = agent_service.generation_scheduler
    jimeng_account_pool = agent_service.jimeng_account_pool
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    from app_config import (  # noqa: F401
        ALLOW_PUBLIC_REGISTRATION,
        AUTH_SECRET,
        DATA_DIR,
        DATABASE_URL,
        IS_PRODUCTION,
        LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
        LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        OUTPUTS_DIR,
        SETTINGS_FILE,
        TRANSACTIONS_FILE,
        TRUST_PROXY_HEADERS,
        UPLOADS_DIR,
        USERS_FILE,
        _migrated_store_paths,
        _state_store_cache,
        get_state_database_path,
        get_state_store,
    )
    from auth import (  # noqa: F401
        create_auth_token,
        hash_password,
        login_email_failure_limiter,
        login_failure_limiter,
        login_ip_failure_limiter,
        redeem_attempt_limiter,
        redeem_failure_limiter,
        registration_limiter,
        reset_login_limiters,
        sign_output_url,
    )
    from billing import FIRST_REGISTER_BONUS_CREDITS  # noqa: F401
    from billing_service import (  # noqa: F401
        get_recharge_package,
        load_credit_transactions,
        load_users,
        save_users,
    )
    from deps import get_current_user, require_admin, require_super_admin  # noqa: F401
    from email_service import EmailDeliveryError  # noqa: F401
    from agent_service import (  # noqa: F401
        execute_generation_task,
        finalize_single_run,
        handle_generation_failure,
        is_retryable_generation_error,
        load_agent_run_from_store,
        maybe_refund_failed_run,
        persist_agent_run,
    )
    from routes.agent_routes import create_agent_run, get_my_agent_runs  # noqa: F401
    from runtime_state import (  # noqa: F401
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        shots_db,
        uploaded_references,
    )
    from schemas import (  # noqa: F401
        RECHARGE_CLOSED_MESSAGE,
        REGISTRATION_CLOSED_MESSAGE,
        AgentCreatePayload,
        AgentRun,
        AgentRunScene,
        Shot,
        UploadedReference,
        UserRecord,
    )
    from security_utils import sign_download_path  # noqa: F401
    from state_store import RecordNotFoundError  # noqa: F401

    generation_scheduler = agent_service.generation_scheduler
    jimeng_account_pool = agent_service.jimeng_account_pool

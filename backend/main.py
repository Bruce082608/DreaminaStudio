"""Dreamina Studio backend composition root.

The historical single-file monolith was split into domain modules; this file
only wires the FastAPI application together and keeps backwards-compatible
re-exports for existing tests and tooling.

Module map:
- app_config: environment-driven settings, paths, StateStore singleton
- schemas: Pydantic request/response models
- runtime_state: process-local mutable caches and coordination primitives
- auth: password hashing, tokens, rate limiting, signed output URLs
- deps: FastAPI authentication dependencies
- file_utils: atomic JSON persistence helpers
- billing_service: users, credit ledger and recharge workflows
- settings_service: agent/notification settings and submission control
- notification_service: in-app notifications and QQ bot delivery
- agent_service: video generation lifecycle, scheduling and reconciliation
- routes/*: HTTP endpoints grouped by domain
"""
import asyncio
import json
import logging
import os
import time  # noqa: F401  (re-exported for backwards-compatible tests)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware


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


def configure_logging() -> None:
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
    from . import agent_service, app_config, billing_service, notification_service, runtime_state
    from .app_config import (
        CORS_ALLOWED_ORIGINS,
        ENABLE_LEGACY_MOCK_WORKER,
        MOCK_GENERATION_ERROR_RATE,
        MOCK_GENERATION_STEP_SECONDS,
        MOCK_VIDEOS,
    )
    from .legacy_mock_worker import legacy_queue_worker
    from .routes import admin_routes, agent_routes, auth_routes, billing_routes, ops_routes
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import agent_service
    import app_config
    import billing_service
    import notification_service
    import runtime_state
    from app_config import (
        CORS_ALLOWED_ORIGINS,
        ENABLE_LEGACY_MOCK_WORKER,
        MOCK_GENERATION_ERROR_RATE,
        MOCK_GENERATION_STEP_SECONDS,
        MOCK_VIDEOS,
    )
    from legacy_mock_worker import legacy_queue_worker
    from routes import admin_routes, agent_routes, auth_routes, billing_routes, ops_routes


app = FastAPI(
    title="Dreamina Studio Backend",
    description="Queue-based backend for Dreamina Studio with cookie pool routing and video generation.",
    version="1.0.0"
)

# Enable CORS for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)

app.include_router(auth_routes.router)
app.include_router(billing_routes.router)
app.include_router(admin_routes.router)
app.include_router(agent_routes.router)
app.include_router(ops_routes.router)


@app.on_event("startup")
async def startup_event():
    billing_service.ensure_default_admin()
    agent_service.restore_persistent_state()
    agent_service.release_stale_generation_leases()
    agent_service.recover_late_downloaded_runs()
    managed_accounts = await agent_service.jimeng_account_pool.initialize()
    for account in managed_accounts:
        agent_service.generation_scheduler.register_account(account)
    await agent_service.generation_scheduler.start()
    await agent_service.resume_persistent_tasks()
    runtime_state.active_workers.append(asyncio.create_task(
        agent_service.late_result_reconciliation_worker(),
        name="late-result-reconciliation",
    ))
    runtime_state.active_workers.append(asyncio.create_task(
        notification_service.qq_notification_delivery_worker(),
        name="qq-notification-delivery",
    ))
    if ENABLE_LEGACY_MOCK_WORKER:
        worker_task = asyncio.create_task(legacy_queue_worker(
            task_queue=runtime_state.task_queue,
            shots_db=runtime_state.shots_db,
            cookie_pool=runtime_state.cookie_pool,
            mock_videos=MOCK_VIDEOS,
            step_seconds=MOCK_GENERATION_STEP_SECONDS,
            error_rate=MOCK_GENERATION_ERROR_RATE,
            logger=logger,
        ))
        runtime_state.active_workers.append(worker_task)


@app.on_event("shutdown")
async def shutdown_event():
    await agent_service.generation_scheduler.stop()
    await agent_service.jimeng_account_pool.stop()
    for w in runtime_state.active_workers:
        w.cancel()
    await asyncio.gather(*runtime_state.active_workers, return_exceptions=True)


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
        ENABLE_SELF_SERVICE_RECHARGE,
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
        login_failure_limiter,
        parse_auth_token,
        registration_limiter,
        sign_output_url,
    )
    from .billing import FIRST_REGISTER_BONUS_CREDITS  # noqa: F401
    from .billing_service import (  # noqa: F401
        get_recharge_package,
        load_credit_transactions,
        load_users,
        save_users,
    )
    from .deps import get_current_user, require_admin  # noqa: F401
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
        cookie_pool,
        shots_db,
        task_queue,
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
        ENABLE_SELF_SERVICE_RECHARGE,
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
        login_failure_limiter,
        parse_auth_token,
        registration_limiter,
        sign_output_url,
    )
    from billing import FIRST_REGISTER_BONUS_CREDITS  # noqa: F401
    from billing_service import (  # noqa: F401
        get_recharge_package,
        load_credit_transactions,
        load_users,
        save_users,
    )
    from deps import get_current_user, require_admin  # noqa: F401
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
        cookie_pool,
        shots_db,
        task_queue,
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

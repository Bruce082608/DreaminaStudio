#!/usr/bin/env python3
"""One-shot splitter: carve backend/main.py into domain modules.

Code is moved verbatim (line ranges are 1-based inclusive). Route decorators
are rewritten from @app to @router. Cross-module references to patchable
constants/singletons are qualified with their owning module so call-time
lookups keep working after the split. Run from the repository root.
"""
import re
from pathlib import Path

SRC = Path("backend/main.py")
lines = SRC.read_text(encoding="utf-8").splitlines(keepends=True)


def rng(a: int, b: int) -> str:
    return "".join(lines[a - 1 : b])


def to_router(text: str) -> str:
    return re.sub(r"^@app\.", "@router.", text, flags=re.MULTILINE)


def qualify(text: str, names: list, owner: str) -> str:
    """Rewrite bare references to patchable names as owner-qualified lookups.

    Cross-module constants must resolve at call time from the owning module so
    tests that patch the owner (e.g. app_config.DATA_DIR) stay effective.
    Import lines are left untouched.
    """
    out = []
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(("from ", "import ")):
            out.append(line)
            continue
        for name in names:
            line = re.sub(rf"(?<![\w.]){name}\b", f"{owner}.{name}", line)
        out.append(line)
    return "".join(out)


def write(path: str, header: str, body: str) -> None:
    Path(path).write_text(header + "\n" + body, encoding="utf-8")
    print(f"wrote {path} ({len(body.splitlines())} body lines)")


# ---------------- schemas.py ----------------
write(
    "backend/schemas.py",
    '''"""Pydantic models and request/response schemas for the Dreamina Studio API."""
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
''',
    rng(172, 656),
)

# ---------------- runtime_state.py ----------------
write(
    "backend/runtime_state.py",
    '''"""Process-local mutable state shared across the application.

Everything here is an in-memory cache or coordination primitive; the SQLite
StateStore remains the source of truth for durable data.
"""
import asyncio
import threading
from typing import Dict, List

try:
    from .schemas import AgentRun, Cookie, Shot, UploadedReference
except ImportError:  # pragma: no cover - flat layout fallback
    from schemas import AgentRun, Cookie, Shot, UploadedReference
''',
    rng(657, 687),
)

# ---------------- app_config.py ----------------
write(
    "backend/app_config.py",
    '''"""Environment-driven configuration, paths and the StateStore singleton."""
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from .security_utils import parse_bool
    from .state_store import StateStore
except ImportError:  # pragma: no cover - flat layout fallback
    from security_utils import parse_bool
    from state_store import StateStore

logger = logging.getLogger("dreamina_backend")
''',
    rng(132, 155) + "\n" + rng(688, 784) + "\n" + rng(804, 897),
)

# ---------------- file_utils.py ----------------
write(
    "backend/file_utils.py",
    '''"""Small filesystem helpers shared by persistence modules."""
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("dreamina_backend")
''',
    rng(1145, 1164),
)

# ---------------- auth.py ----------------
auth_body = rng(791, 803) + "\n" + rng(899, 1140)
auth_body = qualify(
    auth_body,
    [
        "ALLOW_PUBLIC_REGISTRATION",
        "TRUST_PROXY_HEADERS",
        "LOGIN_RATE_LIMIT_WINDOW_SECONDS",
        "LOGIN_RATE_LIMIT_MAX_ATTEMPTS",
    ],
    "app_config",
)
write(
    "backend/auth.py",
    '''"""Authentication primitives: password hashing, tokens, rate limits, signed URLs."""
import base64
import hashlib
import hmac
import json
import logging
import re
import time
from typing import Optional
from urllib.parse import quote, urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException, Request

try:
    from . import app_config
    from .app_config import (
        AUTH_SECRET,
        AUTH_TOKEN_TTL_SECONDS,
        EMAIL_VERIFICATION_SECRET,
        LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
        LOGIN_RATE_LIMIT_MAX_KEYS,
        LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        OUTPUT_URL_TTL_SECONDS,
        REGISTER_RATE_LIMIT_MAX_ATTEMPTS,
        REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    )
    from .schemas import Cookie, PublicCookie, PublicUser, UserRecord
    from .security_utils import (
        BoundedFailureLimiter,
        extract_client_ip,
        sign_download_path,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import (
        AUTH_SECRET,
        AUTH_TOKEN_TTL_SECONDS,
        EMAIL_VERIFICATION_SECRET,
        LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
        LOGIN_RATE_LIMIT_MAX_KEYS,
        LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        OUTPUT_URL_TTL_SECONDS,
        REGISTER_RATE_LIMIT_MAX_ATTEMPTS,
        REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    )
    from schemas import Cookie, PublicCookie, PublicUser, UserRecord
    from security_utils import (
        BoundedFailureLimiter,
        extract_client_ip,
        sign_download_path,
    )

logger = logging.getLogger("dreamina_backend")
''',
    auth_body,
)

# ---------------- deps.py ----------------
write(
    "backend/deps.py",
    '''"""FastAPI dependency helpers for authentication and authorization."""
import logging
from typing import Optional

from fastapi import Depends, Header, HTTPException

try:
    from .auth import parse_auth_token
    from .billing_service import load_users
    from .schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    from auth import parse_auth_token
    from billing_service import load_users
    from schemas import UserRecord

logger = logging.getLogger("dreamina_backend")
''',
    rng(1625, 1641),
)

# ---------------- billing_service.py ----------------
billing_body = rng(1141, 1144) + "\n" + rng(1165, 1624)
billing_body = qualify(
    billing_body,
    [
        "DATA_DIR",
        "ENABLE_SELF_SERVICE_RECHARGE",
        "IS_PRODUCTION",
        "TRANSACTIONS_FILE",
        "USERS_FILE",
    ],
    "app_config",
)
write(
    "backend/billing_service.py",
    '''"""User persistence, credit ledger and recharge workflows."""
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from . import app_config
    from . import billing
    from .app_config import (
        DEFAULT_ADMIN_EMAIL,
        DEFAULT_ADMIN_PASSWORD,
        FIRST_REGISTER_BONUS_CREDITS,
        get_state_store,
    )
    from .auth import hash_password
    from .billing import BillingOverview, CreditTransaction, RechargePackage
    from .file_utils import atomic_write_json, quarantine_corrupt_json
    from .schemas import RechargeRequestRecord, UserRecord
    from .state_store import IdempotencyConflictError, InsufficientBalanceError, RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    import billing
    from app_config import (
        DEFAULT_ADMIN_EMAIL,
        DEFAULT_ADMIN_PASSWORD,
        FIRST_REGISTER_BONUS_CREDITS,
        get_state_store,
    )
    from auth import hash_password
    from billing import BillingOverview, CreditTransaction, RechargePackage
    from file_utils import atomic_write_json, quarantine_corrupt_json
    from schemas import RechargeRequestRecord, UserRecord
    from state_store import IdempotencyConflictError, InsufficientBalanceError, RecordNotFoundError

logger = logging.getLogger("dreamina_backend")
''',
    billing_body,
)

# ---------------- settings_service.py ----------------
settings_body = rng(1644, 1740)
settings_body = qualify(
    settings_body,
    ["DATA_DIR", "NOTIFICATION_SETTINGS_FILE", "SETTINGS_FILE"],
    "app_config",
)
write(
    "backend/settings_service.py",
    '''"""Agent settings, notification settings and submission control persistence."""
import json
import logging
from typing import Any, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

try:
    from . import app_config
    from .app_config import get_state_store
    from .file_utils import atomic_write_json, quarantine_corrupt_json
    from .schemas import (
        AgentSettings,
        NotificationSettings,
        NotificationSettingsPublic,
        SubmissionControlPublic,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from file_utils import atomic_write_json, quarantine_corrupt_json
    from schemas import (
        AgentSettings,
        NotificationSettings,
        NotificationSettingsPublic,
        SubmissionControlPublic,
    )

logger = logging.getLogger("dreamina_backend")
''',
    settings_body,
)

# ---------------- notification_service.py ----------------
write(
    "backend/notification_service.py",
    '''"""Notification fan-out: in-app records, admin alerts and QQ bot delivery."""
import asyncio
import json
import logging
import time
from typing import Any, Dict, List, Optional

import httpx

try:
    from .app_config import (
        QQ_BOT_API_BASE,
        QQ_BOT_TOKEN_URL,
        QQ_NOTIFICATION_MAX_ATTEMPTS,
        get_state_store,
    )
    from .schemas import NotificationSettings, RechargeRequestRecord
    from .settings_service import load_notification_settings, mask_notification_email
except ImportError:  # pragma: no cover - flat layout fallback
    from app_config import (
        QQ_BOT_API_BASE,
        QQ_BOT_TOKEN_URL,
        QQ_NOTIFICATION_MAX_ATTEMPTS,
        get_state_store,
    )
    from schemas import NotificationSettings, RechargeRequestRecord
    from settings_service import load_notification_settings, mask_notification_email

logger = logging.getLogger("dreamina_backend")
''',
    rng(785, 789) + "\n" + rng(1741, 2004),
)

# ---------------- agent_service.py ----------------
agent_body = rng(2006, 3258)
agent_body = qualify(agent_body, ["OUTPUTS_DIR", "UPLOADS_DIR"], "app_config")
write(
    "backend/agent_service.py",
    '''"""Video generation domain: run persistence, scheduling, retries and reconciliation."""
import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from . import app_config
    from .app_config import (
        DREAMINA_ACCOUNTS_JSON,
        JIMENG_ACCOUNTS_DIR,
        get_state_store,
    )
    from .auth import sign_output_url
    from .billing_service import (
        charge_user_credits,
        refund_user_credits,
        settle_run_refund,
    )
    from .generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        QueueCapacityError,
        load_generation_accounts,
    )
    from .jimeng_account_pool import (
        JimengAccountPoolError,
        JimengAccountPoolService,
        JimengLoginAlreadyRunning,
    )
    from .jimeng_cli import (
        JimengCliError,
        JimengCliGenerationFailed,
        JimengCliQueueInfo,
        JimengCliResult,
        JimengCliSubmissionUncertain,
        JimengCliTaskPending,
        JimengCliTaskUpdate,
        generate_video,
        get_account_snapshot,
        resume_dreamina_video,
        validate_generation_request,
    )
    from .runtime_state import (
        agent_run_idempotency,
        agent_runs,
        shots_db,
        uploaded_references,
    )
    from .schemas import (
        AgentOfficialQueueInfo,
        AgentQueueInfo,
        AgentRun,
        AgentRunScene,
        Shot,
        UploadedReference,
    )
    from .settings_service import load_agent_settings
    from .state_store import RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import (
        DREAMINA_ACCOUNTS_JSON,
        JIMENG_ACCOUNTS_DIR,
        get_state_store,
    )
    from auth import sign_output_url
    from billing_service import (
        charge_user_credits,
        refund_user_credits,
        settle_run_refund,
    )
    from generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        QueueCapacityError,
        load_generation_accounts,
    )
    from jimeng_account_pool import (
        JimengAccountPoolError,
        JimengAccountPoolService,
        JimengLoginAlreadyRunning,
    )
    from jimeng_cli import (
        JimengCliError,
        JimengCliGenerationFailed,
        JimengCliQueueInfo,
        JimengCliResult,
        JimengCliSubmissionUncertain,
        JimengCliTaskPending,
        JimengCliTaskUpdate,
        generate_video,
        get_account_snapshot,
        resume_dreamina_video,
        validate_generation_request,
    )
    from runtime_state import (
        agent_run_idempotency,
        agent_runs,
        shots_db,
        uploaded_references,
    )
    from schemas import (
        AgentOfficialQueueInfo,
        AgentQueueInfo,
        AgentRun,
        AgentRunScene,
        Shot,
        UploadedReference,
    )
    from settings_service import load_agent_settings
    from state_store import RecordNotFoundError

logger = logging.getLogger("dreamina_backend")
''',
    agent_body,
)

# ---------------- routes ----------------
Path("backend/routes").mkdir(exist_ok=True)
write(
    "backend/routes/__init__.py",
    '''"""HTTP route modules grouped by domain."""
''',
    "",
)

ROUTE_HEADER_PREFIX = '''"""{doc}

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, urlsplit

import httpx
from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

try:
    from .. import agent_service, app_config, email_service, runtime_state
    from ..agent_service import *  # noqa: F401,F403
    from ..app_config import *  # noqa: F401,F403
    from ..auth import *  # noqa: F401,F403
    from ..billing import *  # noqa: F401,F403
    from ..billing_service import *  # noqa: F401,F403
    from ..deps import *  # noqa: F401,F403
    from ..email_service import EmailDeliveryError
    from ..file_utils import *  # noqa: F401,F403
    from ..generation_scheduler import *  # noqa: F401,F403
    from ..jimeng_account_pool import *  # noqa: F401,F403
    from ..jimeng_cli import *  # noqa: F401,F403
    from ..legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from ..notification_service import *  # noqa: F401,F403
    from ..schemas import *  # noqa: F401,F403
    from ..security_utils import *  # noqa: F401,F403
    from ..settings_service import *  # noqa: F401,F403
    from ..state_store import (  # noqa: F401
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from ..runtime_state import (  # noqa: F401
        _data_lock,
        active_workers,
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        cookie_pool,
        shots_db,
        uploaded_references,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, email_service, runtime_state
    from agent_service import *  # noqa: F401,F403
    from app_config import *  # noqa: F401,F403
    from auth import *  # noqa: F401,F403
    from billing import *  # noqa: F401,F403
    from billing_service import *  # noqa: F401,F403
    from deps import *  # noqa: F401,F403
    from email_service import EmailDeliveryError
    from file_utils import *  # noqa: F401,F403
    from generation_scheduler import *  # noqa: F401,F403
    from jimeng_account_pool import *  # noqa: F401,F403
    from jimeng_cli import *  # noqa: F401,F403
    from legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from notification_service import *  # noqa: F401,F403
    from schemas import *  # noqa: F401,F403
    from security_utils import *  # noqa: F401,F403
    from settings_service import *  # noqa: F401,F403
    from state_store import (  # noqa: F401
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from runtime_state import (  # noqa: F401
        _data_lock,
        active_workers,
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        cookie_pool,
        shots_db,
        uploaded_references,
    )

logger = logging.getLogger("dreamina_backend")

router = APIRouter()

'''

PATCHABLE_APP_CONFIG_NAMES = [
    "ALLOW_PUBLIC_REGISTRATION",
    "DATA_DIR",
    "DATABASE_URL",
    "ENABLE_SELF_SERVICE_RECHARGE",
    "IS_PRODUCTION",
    "NOTIFICATION_SETTINGS_FILE",
    "OUTPUTS_DIR",
    "SETTINGS_FILE",
    "TRANSACTIONS_FILE",
    "TRUST_PROXY_HEADERS",
    "UPLOADS_DIR",
    "USERS_FILE",
]

route_chunks = [
    (
        "backend/routes/auth_routes.py",
        "Authentication, registration and user notification routes.",
        [(3302, 3551), (3579, 3655)],
        [("send_verification_email", "email_service")],
    ),
    (
        "backend/routes/billing_routes.py",
        "Billing and recharge routes.",
        [(3552, 3578)],
        [],
    ),
    (
        "backend/routes/admin_routes.py",
        "Admin console routes.",
        [(3657, 4144)],
        [("generation_scheduler", "agent_service"), ("task_queue", "runtime_state")],
    ),
    (
        "backend/routes/agent_routes.py",
        "Agent upload and video generation routes.",
        [(4145, 4484)],
        [("generation_scheduler", "agent_service"), ("task_queue", "runtime_state")],
    ),
    (
        "backend/routes/ops_routes.py",
        "Health checks, output downloads and legacy diagnostics routes.",
        [(4485, 4653)],
        [("generation_scheduler", "agent_service"), ("task_queue", "runtime_state")],
    ),
]

for path, doc, ranges, extra_pairs in route_chunks:
    body = "".join(rng(a, b) + "\n" for a, b in ranges)
    body = qualify(body, PATCHABLE_APP_CONFIG_NAMES, "app_config")
    for name, owner in extra_pairs:
        body = qualify(body, [name], owner)
    write(path, ROUTE_HEADER_PREFIX.format(doc=doc), to_router(body))

print("done")

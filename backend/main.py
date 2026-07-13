import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Annotated, Any, Dict, List, Literal, Optional
from urllib.parse import quote, unquote, urlsplit
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

try:
    from .jimeng_cli import (
        JimengCliError,
        JimengCliSubmissionUncertain,
        JimengCliTaskPending,
        cli_public_status,
        generate_video,
        get_account_snapshot,
        resume_dreamina_video,
    )
    from .legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from .generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        QueueCapacityError,
        load_generation_accounts,
    )
    from .security_utils import (
        BoundedFailureLimiter,
        detect_image_type,
        extract_client_ip,
        parse_bool,
        sign_download_path,
        verify_download_signature,
    )
    from .state_store import (
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from .video_compiler import compile_video_clips
    from . import billing
    from .billing import (
        BillingOverview,
        CreditTransaction,
        FIRST_REGISTER_BONUS_CREDITS,
        RechargePackage,
        RechargePayload,
    )
except ImportError:
    from jimeng_cli import (
        JimengCliError,
        JimengCliSubmissionUncertain,
        JimengCliTaskPending,
        cli_public_status,
        generate_video,
        get_account_snapshot,
        resume_dreamina_video,
    )
    from legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        QueueCapacityError,
        load_generation_accounts,
    )
    from security_utils import (
        BoundedFailureLimiter,
        detect_image_type,
        extract_client_ip,
        parse_bool,
        sign_download_path,
        verify_download_signature,
    )
    from state_store import (
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from video_compiler import compile_video_clips
    import billing
    from billing import (
        BillingOverview,
        CreditTransaction,
        FIRST_REGISTER_BONUS_CREDITS,
        RechargePackage,
        RechargePayload,
    )

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("dreamina_backend")


def parse_env_list(value: str) -> List[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


APP_ENV = os.getenv("ENV", os.getenv("DREAMINA_ENV", "development")).strip().lower()
IS_PRODUCTION = APP_ENV in {"prod", "production"}


def get_cors_origins() -> List[str]:
    configured = os.getenv("DREAMINA_CORS_ORIGINS") or os.getenv("DREAMINA_CORS_ORIGIN") or ""
    origins = parse_env_list(configured)
    if origins:
        return origins
    if IS_PRODUCTION:
        return []
    return [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]


CORS_ALLOWED_ORIGINS = get_cors_origins()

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

# ==========================================
# Models & Schemas
# ==========================================

AgentStyle = Literal["电影感", "写实", "动漫", "商业广告", "MV", "纪录片"]
AgentRatio = Literal["16:9", "9:16", "1:1"]
ReferenceName = Annotated[str, Field(min_length=1, max_length=255)]
ReferenceRole = Annotated[str, Field(min_length=1, max_length=80)]
ReferenceId = Annotated[str, Field(min_length=1, max_length=80)]


def strip_text(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    return value


def strip_text_list(value: Any) -> Any:
    if isinstance(value, list):
        return [strip_text(item) for item in value]
    return value


class Cookie(BaseModel):
    id: str
    alias: str
    value: str
    status: str = "active"  # active, expired, rate_limited
    activeTasks: int = Field(default=0, alias="activeTasks")
    failCount: int = Field(default=0, alias="failCount")

    class Config:
        populate_by_name = True


class PublicCookie(BaseModel):
    id: str
    alias: str
    status: str
    activeTasks: int = Field(default=0, alias="activeTasks")
    failCount: int = Field(default=0, alias="failCount")

    class Config:
        populate_by_name = True


class Character(BaseModel):
    id: str
    name: str
    basePrompt: str
    avatar: Optional[str] = None
    gender: str

class Shot(BaseModel):
    id: str
    characterIds: List[str] = Field(default_factory=list)
    prompt: str
    duration: int = 8
    engine: str = "jimeng"
    status: str = "idle"  # idle, waiting, generating, completed, failed
    progress: int = 0
    videoUrl: Optional[str] = None
    caption: Optional[str] = None
    error: Optional[str] = None
    attempts: int = 0
    accountId: Optional[str] = None
    externalTaskId: Optional[str] = None
    externalStatus: Optional[str] = None
    externalSubmissionUncertain: bool = False

class CompileParams(BaseModel):
    bgm: str = "lofi"
    bgmVolume: int = 30
    voiceVolume: int = 80
    totalDuration: int = 60
    shotIds: List[str]

class UserRecord(BaseModel):
    id: str
    name: str
    email: str
    passwordHash: str
    role: str = "user"
    status: str = "active"
    creditBalance: int = FIRST_REGISTER_BONUS_CREDITS
    rechargeCount: int = 0
    lifetimeRechargeCny: float = 0
    createdAt: float
    lastLoginAt: Optional[float] = None
    loginCount: int = 0

class PublicUser(BaseModel):
    id: str
    name: str
    email: str
    role: str
    status: str
    creditBalance: int = 0
    rechargeCount: int = 0
    lifetimeRechargeCny: float = 0
    createdAt: float
    lastLoginAt: Optional[float] = None
    loginCount: int = 0

class AuthPayload(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def strip_email(cls, value: Any) -> Any:
        return strip_text(value)

class RegisterPayload(AuthPayload):
    name: str = Field(min_length=2, max_length=80)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: Any) -> Any:
        return strip_text(value)

class AuthResponse(BaseModel):
    token: str
    user: PublicUser


class RechargeRequestRecord(BaseModel):
    id: str
    userId: str
    userEmail: str
    packageId: str
    packageLabel: str
    credits: int
    priceCny: float
    originalPriceCny: Optional[float] = None
    status: str = "pending"
    createdAt: float
    handledAt: Optional[float] = None
    handledBy: Optional[str] = None
    adminNote: Optional[str] = None


class RechargeDecision(BaseModel):
    approved: bool
    adminNote: Optional[str] = Field(default=None, max_length=500)


class RechargeSubmission(BaseModel):
    billing: BillingOverview
    request: Optional[RechargeRequestRecord] = None


class AdminSelfGrantPayload(BaseModel):
    amount: int = Field(ge=1, le=1_000_000)
    reason: str = Field(default="管理员自助补充积分", min_length=2, max_length=200)
    idempotencyKey: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")

    @field_validator("reason", "idempotencyKey", mode="before")
    @classmethod
    def strip_admin_grant_text(cls, value: Any) -> Any:
        return strip_text(value)


class AdminSelfGrantResult(BaseModel):
    billing: BillingOverview
    transaction: CreditTransaction


class AgentSettings(BaseModel):
    deepseekBaseUrl: str = Field(default="https://api.deepseek.com", max_length=500)
    deepseekModel: str = Field(default="deepseek-v4-flash", max_length=120)
    deepseekApiKey: Optional[str] = Field(default=None, max_length=4096)
    jimengMode: str = Field(default="cli", max_length=16)
    jimengApiUrl: Optional[str] = Field(default=None, max_length=500)
    jimengModel: str = Field(default="seedance2.0fast", max_length=80)
    jimengRegion: str = Field(default="cn", max_length=16)
    updatedAt: Optional[float] = None

    @field_validator(
        "deepseekBaseUrl",
        "deepseekModel",
        "deepseekApiKey",
        "jimengMode",
        "jimengApiUrl",
        "jimengModel",
        "jimengRegion",
        mode="before",
    )
    @classmethod
    def strip_settings_text(cls, value: Any) -> Any:
        return strip_text(value)

class AgentSettingsUpdate(BaseModel):
    deepseekBaseUrl: str = Field(default="https://api.deepseek.com", max_length=500)
    deepseekModel: str = Field(default="deepseek-v4-flash", max_length=120)
    deepseekApiKey: Optional[str] = Field(default=None, max_length=4096)
    jimengMode: str = Field(default="cli", max_length=16)
    jimengApiUrl: Optional[str] = Field(default=None, max_length=500)
    jimengModel: str = Field(default="seedance2.0fast", max_length=80)
    jimengRegion: str = Field(default="cn", max_length=16)

    @field_validator(
        "deepseekBaseUrl",
        "deepseekModel",
        "deepseekApiKey",
        "jimengMode",
        "jimengApiUrl",
        "jimengModel",
        "jimengRegion",
        mode="before",
    )
    @classmethod
    def strip_settings_update_text(cls, value: Any) -> Any:
        return strip_text(value)

class AgentSettingsPublic(BaseModel):
    deepseekBaseUrl: str
    deepseekModel: str
    deepseekApiKeySet: bool
    jimengMode: str
    jimengApiUrl: Optional[str] = None
    jimengModel: str
    jimengRegion: str
    jimengCliAvailable: bool = False
    jimengTokenPoolConfigured: bool = False
    updatedAt: Optional[float] = None

class AgentCreatePayload(BaseModel):
    idea: str = Field(min_length=1, max_length=5000)
    duration: int = Field(default=180, ge=15, le=600)
    segmentDuration: int = Field(default=10, ge=4, le=15)
    style: AgentStyle = "电影感"
    ratio: AgentRatio = "16:9"
    jimengModel: str = Field(default="seedance2.0fast", max_length=80)
    imageNames: List[ReferenceName] = Field(default_factory=list, max_length=9)
    imageRoles: List[ReferenceRole] = Field(default_factory=list, max_length=9)
    imageIds: List[ReferenceId] = Field(default_factory=list, max_length=9)

    @field_validator("idea", "style", "ratio", "jimengModel", mode="before")
    @classmethod
    def strip_payload_text(cls, value: Any) -> Any:
        return strip_text(value)

    @field_validator("imageNames", "imageRoles", "imageIds", mode="before")
    @classmethod
    def strip_payload_lists(cls, value: Any) -> Any:
        return strip_text_list(value)

class AgentRunScene(BaseModel):
    id: str
    number: str
    time: str
    title: str
    prompt: str
    duration: int
    status: str = "queued"
    progress: int = 0
    videoUrl: Optional[str] = None
    error: Optional[str] = None
    attempts: int = 0
    accountId: Optional[str] = None

class AgentStoryboardCandidate(BaseModel):
    id: str
    title: str
    summary: str
    scenes: List[AgentRunScene] = Field(default_factory=list)

class AgentSceneEdit(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    prompt: str = Field(min_length=10, max_length=8000)
    duration: int = Field(ge=4, le=15)

class AgentConfirmPayload(BaseModel):
    candidateId: str
    scenes: List[AgentSceneEdit] = Field(min_length=1, max_length=150)

class AgentUploadResponse(BaseModel):
    id: str
    name: str

class AgentRun(BaseModel):
    id: str
    userId: str
    userEmail: str
    status: str = "queued"
    stage: str = "queued"
    progress: int = 0
    idea: str
    duration: int
    segmentDuration: int = 10
    style: str
    ratio: str
    jimengModel: str = "seedance2.0fast"
    estimatedCreditCost: int = 0
    creditCost: int = 0
    creditChargedAt: Optional[float] = None
    creditRefundedAt: Optional[float] = None
    creditRefund: int = 0
    imageNames: List[str] = Field(default_factory=list)
    imageRoles: List[str] = Field(default_factory=list)
    imageIds: List[str] = Field(default_factory=list)
    candidates: List[AgentStoryboardCandidate] = Field(default_factory=list)
    selectedCandidateId: Optional[str] = None
    scenes: List[AgentRunScene] = Field(default_factory=list)
    finalVideoUrl: Optional[str] = None
    error: Optional[str] = None
    agentModel: str = "deepseek-v4-flash"
    idempotencyKey: Optional[str] = None
    confirmationFingerprint: Optional[str] = None
    createdAt: float
    updatedAt: float

class UploadedReference(BaseModel):
    id: str
    userId: str
    name: str
    path: str

# ==========================================
# In-Memory Database / State
# ==========================================

cookie_pool: Dict[str, Cookie] = {
    "cookie-1": Cookie(
        id="cookie-1",
        alias="主账号_VIP (即梦)",
        value="sessionid_ss=vip_cookie_hash_01_a9f3b...",
        status="active",
        activeTasks=0,
        failCount=0
    ),
    "cookie-2": Cookie(
        id="cookie-2",
        alias="备用号_01 (即梦)",
        value="sessionid_ss=free_cookie_hash_02_bc482...",
        status="active",
        activeTasks=0,
        failCount=0
    )
}

shots_db: Dict[str, Shot] = {}
task_queue: asyncio.Queue = asyncio.Queue()
active_workers = []
agent_runs: Dict[str, AgentRun] = {}
agent_run_idempotency: Dict[str, str] = {}
agent_submission_lock = asyncio.Lock()
run_compilation_locks: Dict[str, asyncio.Lock] = {}
uploaded_references: Dict[str, UploadedReference] = {}
_data_lock = threading.RLock()
DATA_DIR = Path(os.getenv("DREAMINA_DATA_DIR", Path(__file__).resolve().parent / "data")).expanduser()
USERS_FILE = DATA_DIR / "users.json"
SETTINGS_FILE = DATA_DIR / "agent_settings.json"
TRANSACTIONS_FILE = DATA_DIR / "credit_transactions.json"
UPLOADS_DIR = DATA_DIR / "uploads"
OUTPUTS_DIR = Path(os.getenv("DREAMINA_OUTPUTS_DIR", DATA_DIR / "outputs")).expanduser()
DATABASE_URL = os.getenv("DREAMINA_DATABASE_URL", "").strip()
DEFAULT_ADMIN_EMAIL = os.getenv("DREAMINA_ADMIN_EMAIL", "admin@dreamina.local").lower()
DEFAULT_ADMIN_PASSWORD = os.getenv("DREAMINA_ADMIN_PASSWORD")
AUTH_SECRET = os.getenv("DREAMINA_AUTH_SECRET")
if not AUTH_SECRET and not IS_PRODUCTION:
    AUTH_SECRET = "dreamina-studio-local-dev-secret"
if not AUTH_SECRET:
    raise RuntimeError("DREAMINA_AUTH_SECRET must be set")
if IS_PRODUCTION and len(AUTH_SECRET) < 32:
    raise RuntimeError("DREAMINA_AUTH_SECRET must be at least 32 characters in production")
if IS_PRODUCTION and AUTH_SECRET.startswith("replace-with-"):
    raise RuntimeError("DREAMINA_AUTH_SECRET still contains the public placeholder value")
if IS_PRODUCTION and DEFAULT_ADMIN_PASSWORD and DEFAULT_ADMIN_PASSWORD.startswith("replace-with-"):
    raise RuntimeError("DREAMINA_ADMIN_PASSWORD still contains the public placeholder value")
AUTH_TOKEN_TTL_SECONDS = max(300, int(os.getenv("DREAMINA_AUTH_TOKEN_TTL_SECONDS", "604800")))
LOGIN_RATE_LIMIT_WINDOW_SECONDS = max(60, int(os.getenv("DREAMINA_LOGIN_RATE_LIMIT_WINDOW_SECONDS", "900")))
LOGIN_RATE_LIMIT_MAX_ATTEMPTS = max(1, int(os.getenv("DREAMINA_LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "5")))
LOGIN_RATE_LIMIT_MAX_KEYS = max(100, int(os.getenv("DREAMINA_LOGIN_RATE_LIMIT_MAX_KEYS", "10000")))
REGISTER_RATE_LIMIT_WINDOW_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_REGISTER_RATE_LIMIT_WINDOW_SECONDS", "3600")),
)
REGISTER_RATE_LIMIT_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("DREAMINA_REGISTER_RATE_LIMIT_MAX_ATTEMPTS", "5")),
)
TRUST_PROXY_HEADERS = parse_bool(os.getenv("DREAMINA_TRUST_PROXY_HEADERS"), default=False)
ALLOW_PUBLIC_REGISTRATION = parse_bool(
    os.getenv("DREAMINA_ALLOW_PUBLIC_REGISTRATION"),
    default=not IS_PRODUCTION,
)
ENABLE_SELF_SERVICE_RECHARGE = parse_bool(
    os.getenv("DREAMINA_ENABLE_SELF_SERVICE_RECHARGE"),
    default=not IS_PRODUCTION,
)
ALLOW_DEGRADED_GENERATION_READINESS = parse_bool(
    os.getenv("DREAMINA_ALLOW_DEGRADED_GENERATION_READINESS"),
    default=False,
)
OUTPUT_URL_TTL_SECONDS = max(300, int(os.getenv("DREAMINA_OUTPUT_URL_TTL_SECONDS", "3600")))
MAX_UPLOAD_BYTES = max(1024, int(os.getenv("DREAMINA_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))))
MAX_UPLOADS_PER_USER = max(1, int(os.getenv("DREAMINA_MAX_UPLOADS_PER_USER", "20")))
MAX_UPLOAD_TOTAL_BYTES_PER_USER = max(
    MAX_UPLOAD_BYTES,
    int(os.getenv("DREAMINA_MAX_UPLOAD_TOTAL_BYTES_PER_USER", str(100 * 1024 * 1024))),
)
MAX_ACTIVE_RUNS_PER_USER = max(1, int(os.getenv("DREAMINA_MAX_ACTIVE_RUNS_PER_USER", "3")))
MAX_RUNS_PER_USER_PER_DAY = max(1, int(os.getenv("DREAMINA_MAX_RUNS_PER_USER_PER_DAY", "20")))
DEEPSEEK_ALLOWED_HOSTS = {
    host.lower()
    for host in parse_env_list(
        os.getenv("DREAMINA_DEEPSEEK_ALLOWED_HOSTS", "api.deepseek.com")
    )
}

login_failure_limiter = BoundedFailureLimiter(
    window_seconds=LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
registration_limiter = BoundedFailureLimiter(
    window_seconds=REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=REGISTER_RATE_LIMIT_MAX_ATTEMPTS,
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
# Kept as an alias for backwards-compatible tests and operational introspection.
login_failures = login_failure_limiter._entries

_state_store_cache: Optional[tuple[Path, StateStore]] = None
_migrated_store_paths: set[Path] = set()


def get_state_database_path() -> Path:
    if DATABASE_URL:
        if not DATABASE_URL.startswith("sqlite:///"):
            raise RuntimeError("DREAMINA_DATABASE_URL currently supports sqlite:/// paths only")
        return Path(DATABASE_URL.removeprefix("sqlite:///")).expanduser().resolve()
    return (DATA_DIR / "dreamina_state.sqlite3").resolve()


def get_state_store() -> StateStore:
    global _state_store_cache
    database_path = get_state_database_path()
    if _state_store_cache is None or _state_store_cache[0] != database_path:
        _state_store_cache = (database_path, StateStore(database_path))
    store = _state_store_cache[1]
    if database_path not in _migrated_store_paths:
        legacy_transactions_path = (
            TRANSACTIONS_FILE
            if TRANSACTIONS_FILE.parent.resolve() == DATA_DIR.resolve()
            else DATA_DIR / "credit_transactions.json"
        )
        store.migrate_legacy_json(
            users_path=USERS_FILE,
            transactions_path=legacy_transactions_path,
        )
        _migrated_store_paths.add(database_path)
    return store

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

SUPPORTED_JIMENG_MODELS = {
    "seedance2.0",
    "seedance2.0fast",
    "seedance2.0_vip",
    "seedance2.0fast_vip",
    "seedance2.0mini",
}

JIMENG_MODEL_ALIASES = {
    "jimeng-video-seedance-2.0": "seedance2.0",
    "jimeng-video-seedance-2.0-fast": "seedance2.0fast",
    "jimeng-video-seedance-2.0-vip": "seedance2.0_vip",
    "jimeng-video-seedance-2.0-fast-vip": "seedance2.0fast_vip",
}

# Mock Video URLs
MOCK_VIDEOS = [
    "https://assets.mixkit.co/videos/preview/mixkit-barista-pouring-milk-into-a-cup-of-coffee-41617-large.mp4",
    "https://assets.mixkit.co/videos/preview/mixkit-pouring-hot-water-into-a-chemex-41712-large.mp4",
    "https://assets.mixkit.co/videos/preview/mixkit-steaming-cup-of-coffee-close-up-41713-large.mp4",
    "https://assets.mixkit.co/videos/preview/mixkit-freshly-brewed-coffee-dripping-into-a-pot-41714-large.mp4"
]
MOCK_GENERATION_STEP_SECONDS = float(os.getenv("DREAMINA_MOCK_STEP_SECONDS", "0.4"))
MOCK_GENERATION_ERROR_RATE = float(os.getenv("DREAMINA_MOCK_ERROR_RATE", "0"))
ENABLE_LEGACY_MOCK_WORKER = os.getenv("DREAMINA_ENABLE_LEGACY_MOCK_WORKER", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
GENERATION_MAX_PENDING = max(1, int(os.getenv("DREAMINA_MAX_PENDING_SCENES", "1000")))
GENERATION_MAX_ATTEMPTS = max(1, int(os.getenv("DREAMINA_GENERATION_MAX_ATTEMPTS", "3")))
GENERATION_RETRY_BASE_SECONDS = max(0.01, float(os.getenv("DREAMINA_RETRY_BASE_SECONDS", "2")))
PLANNING_MAX_PENDING = max(1, int(os.getenv("DREAMINA_MAX_PENDING_RUNS", "500")))
PLANNING_CONCURRENCY = max(1, min(int(os.getenv("DREAMINA_PLANNING_CONCURRENCY", "4")), 20))

# ==========================================
# User Auth Helpers
# ==========================================

def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    iterations = 120000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    encoded_digest = base64.b64encode(digest).decode("ascii")
    return f"pbkdf2_sha256${iterations}${salt}${encoded_digest}"

def verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, iterations, salt, expected_digest = password_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iterations),
        )
        actual_digest = base64.b64encode(digest).decode("ascii")
        return secrets.compare_digest(actual_digest, expected_digest)
    except ValueError:
        return False

def encode_base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

def decode_base64url(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(f"{value}{padding}")

def create_auth_token(email: str) -> str:
    issued_at = time.time()
    payload = {
        "email": email.lower(),
        "iat": issued_at,
        "exp": issued_at + AUTH_TOKEN_TTL_SECONDS,
        "nonce": secrets.token_hex(8),
    }
    encoded_payload = encode_base64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(AUTH_SECRET.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded_payload}.{encode_base64url(signature)}"

def parse_auth_token(token: str) -> str:
    try:
        encoded_payload, encoded_signature = token.split(".", 1)
        expected_signature = hmac.new(
            AUTH_SECRET.encode("utf-8"),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        actual_signature = decode_base64url(encoded_signature)
        if not hmac.compare_digest(actual_signature, expected_signature):
            raise ValueError("Invalid signature")

        payload = json.loads(decode_base64url(encoded_payload).decode("utf-8"))
        now = time.time()
        expires_at = float(payload.get("exp", 0))
        issued_at = float(payload.get("iat", 0))
        if expires_at <= now or issued_at > now + 300:
            raise ValueError("Expired token")
        return str(payload["email"]).lower()
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Invalid or expired session") from None

def user_to_public(user: UserRecord) -> PublicUser:
    return PublicUser(**user.model_dump(exclude={"passwordHash"}))

def cookie_to_public(cookie: Cookie) -> PublicCookie:
    return PublicCookie(**cookie.model_dump(exclude={"value"}))

def request_client_ip(request: Request) -> str:
    peer_ip = request.client.host if request.client else None
    return extract_client_ip(
        peer_ip,
        request.headers.get("x-real-ip"),
        trust_proxy_headers=TRUST_PROXY_HEADERS,
    )


def login_rate_limit_key(request: Request, email: str) -> str:
    return f"{request_client_ip(request)}:{email.lower()}"

def assert_login_allowed(request: Request, email: str) -> None:
    key = login_rate_limit_key(request, email)
    login_failure_limiter.window_seconds = LOGIN_RATE_LIMIT_WINDOW_SECONDS
    login_failure_limiter.max_attempts = LOGIN_RATE_LIMIT_MAX_ATTEMPTS
    allowed, retry_after = login_failure_limiter.is_allowed(key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

def record_login_failure(request: Request, email: str) -> None:
    login_failure_limiter.record_failure(login_rate_limit_key(request, email))

def clear_login_failures(request: Request, email: str) -> None:
    login_failure_limiter.clear(login_rate_limit_key(request, email))


def assert_registration_allowed(request: Request) -> None:
    if not ALLOW_PUBLIC_REGISTRATION:
        raise HTTPException(status_code=403, detail="Public registration is disabled")
    key = request_client_ip(request)
    allowed, retry_after = registration_limiter.is_allowed(key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many registration attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    registration_limiter.record_failure(key)


def normalize_output_relative_path(value: str) -> str:
    decoded = unquote(value).replace("\\", "/").lstrip("/")
    path = Path(decoded)
    if not decoded or path.is_absolute() or ".." in path.parts:
        raise ValueError("Invalid output path")
    return path.as_posix()


def sign_output_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return url
    parsed = urlsplit(url)
    prefixes = ("/api/outputs/", "/outputs/")
    prefix = next((item for item in prefixes if parsed.path.startswith(item)), None)
    if not prefix:
        return url
    relative_path = normalize_output_relative_path(parsed.path.removeprefix(prefix))
    expires_at = int(time.time()) + OUTPUT_URL_TTL_SECONDS
    signature = sign_download_path(relative_path, expires_at, AUTH_SECRET)
    encoded_path = "/".join(quote(part) for part in Path(relative_path).parts)
    return f"/api/outputs/{encoded_path}?expires={expires_at}&signature={signature}"

def load_users() -> Dict[str, UserRecord]:
    users = get_state_store().list_users()
    return {str(data["email"]).lower(): UserRecord(**data) for data in users}

def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    with temp_file.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp_file, path)

def quarantine_corrupt_json(path: Path, error: Exception) -> None:
    if not path.exists():
        return
    quarantine_path = path.with_name(f"{path.name}.corrupt-{int(time.time())}-{secrets.token_hex(4)}")
    try:
        os.replace(path, quarantine_path)
        logger.warning("Quarantined corrupt JSON file %s to %s: %s", path, quarantine_path, error)
    except OSError as quarantine_error:
        logger.error("Failed to quarantine corrupt JSON file %s: %s", path, quarantine_error)

def save_users(users: Dict[str, UserRecord]) -> None:
    store = get_state_store()
    with store.transaction() as connection:
        for user in users.values():
            store.upsert_user(jsonable_encoder(user), connection=connection)

def load_credit_transactions() -> List[CreditTransaction]:
    return [
        CreditTransaction(**transaction)
        for transaction in get_state_store().list_credit_transactions()
    ]

def save_credit_transactions(transactions: List[CreditTransaction]) -> None:
    store = get_state_store()
    with store.transaction() as connection:
        for transaction in transactions:
            store.append_credit_transaction(jsonable_encoder(transaction), connection=connection)

def append_credit_transaction(transaction: CreditTransaction) -> None:
    get_state_store().append_credit_transaction(jsonable_encoder(transaction))

def user_has_recharged(user: UserRecord) -> bool:
    if user.rechargeCount > 0:
        return True
    return bool(
        get_state_store().list_credit_transactions(
            user_id=user.id,
            transaction_type="recharge",
            limit=1,
        )
    )

def create_credit_transaction(
    user: UserRecord,
    transaction_type: str,
    amount: int,
    balance_after: int,
    description: str,
    *,
    package_id: Optional[str] = None,
    run_id: Optional[str] = None,
    price_cny: Optional[float] = None,
    original_price_cny: Optional[float] = None,
) -> CreditTransaction:
    return billing.create_credit_transaction(
        user,
        transaction_type,
        amount,
        balance_after,
        description,
        package_id=package_id,
        run_id=run_id,
        price_cny=price_cny,
        original_price_cny=original_price_cny,
    )

def get_user_transactions(user: UserRecord, limit: int = 20) -> List[CreditTransaction]:
    return [
        CreditTransaction(**transaction)
        for transaction in get_state_store().list_credit_transactions(
            user_id=user.id,
            limit=limit,
        )
    ]


def build_billing_overview(user: UserRecord) -> BillingOverview:
    return BillingOverview(
        balance=user.creditBalance,
        firstRechargeAvailable=not user_has_recharged(user),
        pricing=billing.SITE_CREDIT_PRICES_PER_5_SECONDS,
        packages=billing.RECHARGE_PACKAGES,
        transactions=get_user_transactions(user),
    )

def get_recharge_package(package_id: str) -> RechargePackage:
    return billing.get_recharge_package(package_id)

def calculate_video_credit_cost(model: str, durations: List[int]) -> int:
    return billing.calculate_video_credit_cost(model, durations, normalize_jimeng_model)

def recharge_user_credits(
    email: str,
    package_id: str,
    *,
    request_id: Optional[str] = None,
) -> CreditTransaction:
    with _data_lock:
        try:
            user_data = get_state_store().get_user(email=email)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc
        user = UserRecord(**user_data)
        package = get_recharge_package(package_id)
        if package.firstPurchaseOnly and user_has_recharged(user):
            raise HTTPException(status_code=400, detail="首充尝鲜包仅限首次充值")
        next_balance = user.creditBalance + package.credits
        transaction = create_credit_transaction(
            user,
            "recharge",
            package.credits,
            next_balance,
            f"{package.label}：{package.credits} 积分",
            package_id=package.id,
            run_id=f"recharge:{request_id}" if request_id else None,
            price_cny=package.priceCny,
            original_price_cny=package.originalPriceCny,
        )
        result = get_state_store().apply_credit_change(
            user_id=user.id,
            amount=package.credits,
            transaction=jsonable_encoder(transaction),
            user_updates={
                "rechargeCount": user.rechargeCount + 1,
                "lifetimeRechargeCny": round(user.lifetimeRechargeCny + package.priceCny, 2),
            },
        )
        return CreditTransaction(**result["transaction"])


def submit_recharge_request(user: UserRecord, package_id: str) -> RechargeRequestRecord:
    package = get_recharge_package(package_id)
    store = get_state_store()
    for existing in store.list_recharge_requests(user_id=user.id, status="pending", limit=50):
        if existing["packageId"] == package.id:
            return RechargeRequestRecord(**existing)
    request = RechargeRequestRecord(
        id=f"recharge-request-{int(time.time() * 1000)}-{secrets.token_hex(4)}",
        userId=user.id,
        userEmail=user.email,
        packageId=package.id,
        packageLabel=package.label,
        credits=package.credits,
        priceCny=package.priceCny,
        originalPriceCny=package.originalPriceCny,
        createdAt=time.time(),
    )
    return RechargeRequestRecord(
        **store.create_recharge_request(jsonable_encoder(request))
    )


def decide_recharge_request(
    request_id: str,
    decision: RechargeDecision,
    admin: UserRecord,
) -> RechargeRequestRecord:
    store = get_state_store()
    with _data_lock, store.transaction() as connection:
        try:
            request_data = store.get_recharge_request(request_id, connection=connection)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="充值申请不存在") from exc
        request_record = RechargeRequestRecord(**request_data)
        if request_record.status != "pending":
            return request_record
        if not decision.approved:
            rejected = store.update_recharge_request(
                request_id,
                status="rejected",
                handled_by=admin.id,
                admin_note=decision.adminNote,
                connection=connection,
            )
            return RechargeRequestRecord(**rejected)

        package = get_recharge_package(request_record.packageId)
        try:
            user_data = store.get_user(user_id=request_record.userId)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="充值用户不存在") from exc
        user = UserRecord(**user_data)
        if package.firstPurchaseOnly and user_has_recharged(user):
            raise HTTPException(status_code=409, detail="该用户已不符合首充资格")
        transaction = create_credit_transaction(
            user,
            "recharge",
            package.credits,
            user.creditBalance + package.credits,
            f"管理员确认充值：{package.label} / {package.credits} 积分",
            package_id=package.id,
            run_id=f"recharge:{request_record.id}",
            price_cny=package.priceCny,
            original_price_cny=package.originalPriceCny,
        )
        store.apply_credit_change(
            user_id=user.id,
            amount=package.credits,
            transaction=jsonable_encoder(transaction),
            user_updates={
                "rechargeCount": user.rechargeCount + 1,
                "lifetimeRechargeCny": round(user.lifetimeRechargeCny + package.priceCny, 2),
            },
            connection=connection,
        )
        approved = store.update_recharge_request(
            request_id,
            status="approved",
            handled_by=admin.id,
            admin_note=decision.adminNote,
            connection=connection,
        )
        return RechargeRequestRecord(**approved)


def grant_admin_self_credits(
    admin: UserRecord,
    payload: AdminSelfGrantPayload,
) -> AdminSelfGrantResult:
    store = get_state_store()
    with _data_lock:
        try:
            admin_data = store.get_user(user_id=admin.id)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="管理员账号不存在") from exc
        current_admin = UserRecord(**admin_data)
        if current_admin.role != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")

        run_id = f"admin-grant:{current_admin.id}:{payload.idempotencyKey}"
        transaction = create_credit_transaction(
            current_admin,
            "admin_grant",
            payload.amount,
            current_admin.creditBalance + payload.amount,
            f"管理员自助加分：{payload.reason}",
            run_id=run_id,
        )
        result = store.apply_credit_change(
            user_id=current_admin.id,
            amount=payload.amount,
            transaction=jsonable_encoder(transaction),
        )
        refreshed_admin = UserRecord(**store.get_user(user_id=current_admin.id))
        return AdminSelfGrantResult(
            billing=build_billing_overview(refreshed_admin),
            transaction=CreditTransaction(**result["transaction"]),
        )


def charge_user_credits(email: str, amount: int, description: str, run_id: Optional[str] = None) -> CreditTransaction:
    with _data_lock:
        try:
            user_data = get_state_store().get_user(email=email)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc
        user = UserRecord(**user_data)
        transaction = create_credit_transaction(
            user,
            "debit",
            -amount,
            user.creditBalance - amount,
            description,
            run_id=run_id,
        )
        try:
            result = get_state_store().apply_credit_change(
                user_id=user.id,
                amount=-amount,
                transaction=jsonable_encoder(transaction),
            )
        except InsufficientBalanceError as exc:
            raise HTTPException(
                status_code=402,
                detail=f"积分不足，本次需要 {amount} 积分，当前余额 {user.creditBalance} 积分",
            ) from exc
        return CreditTransaction(**result["transaction"])


def refund_user_credits(email: str, amount: int, description: str, run_id: str) -> CreditTransaction:
    with _data_lock:
        try:
            user_data = get_state_store().get_user(email=email)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc
        user = UserRecord(**user_data)
        transaction = create_credit_transaction(
            user,
            "refund",
            amount,
            user.creditBalance + amount,
            description,
            run_id=run_id,
        )
        result = get_state_store().apply_credit_change(
            user_id=user.id,
            amount=amount,
            transaction=jsonable_encoder(transaction),
        )
        return CreditTransaction(**result["transaction"])


def settle_run_refund(run: AgentRun, amount: int, description: str) -> CreditTransaction:
    if amount <= 0:
        raise ValueError("Refund amount must be positive")
    store = get_state_store()
    try:
        user_data = store.get_user(user_id=run.userId)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="用户不存在") from exc
    user = UserRecord(**user_data)
    settled_run = run.model_copy(deep=True)
    settled_run.creditRefund = amount
    settled_run.creditRefundedAt = time.time()
    settled_run.updatedAt = time.time()
    transaction = create_credit_transaction(
        user,
        "refund",
        amount,
        user.creditBalance + amount,
        description,
        run_id=run.id,
    )

    with store.transaction() as connection:
        result = store.apply_credit_change(
            user_id=run.userId,
            amount=amount,
            transaction=jsonable_encoder(transaction),
            run=jsonable_encoder(settled_run),
            connection=connection,
        )
        if not result["applied"]:
            # Repair the run marker if an older process committed the refund
            # transaction but crashed before persisting creditRefundedAt.
            settled_run.creditRefund = int(result["transaction"]["amount"])
            store.upsert_agent_run(jsonable_encoder(settled_run), connection=connection)

    run.creditRefund = settled_run.creditRefund
    run.creditRefundedAt = settled_run.creditRefundedAt
    run.updatedAt = settled_run.updatedAt
    agent_runs[run.id] = run
    return CreditTransaction(**result["transaction"])

def ensure_default_admin() -> None:
    with _data_lock:
        users = load_users()
        if DEFAULT_ADMIN_EMAIL in users:
            return
        if not DEFAULT_ADMIN_PASSWORD:
            message = "DREAMINA_ADMIN_PASSWORD must be set before creating the default admin user"
            if IS_PRODUCTION:
                raise RuntimeError(message)
            logger.warning("%s. Skipping default admin creation in development.", message)
            return

        users[DEFAULT_ADMIN_EMAIL] = UserRecord(
            id=f"user-{secrets.token_hex(8)}",
            name="Dreamina 管理员",
            email=DEFAULT_ADMIN_EMAIL,
            passwordHash=hash_password(DEFAULT_ADMIN_PASSWORD),
            role="admin",
            status="active",
            creditBalance=FIRST_REGISTER_BONUS_CREDITS,
            createdAt=time.time(),
        )
        bonus_transaction = create_credit_transaction(
            users[DEFAULT_ADMIN_EMAIL],
            "bonus",
            FIRST_REGISTER_BONUS_CREDITS,
            FIRST_REGISTER_BONUS_CREDITS,
            "首次注册赠送积分",
            run_id=f"registration:{users[DEFAULT_ADMIN_EMAIL].id}",
        )
        store = get_state_store()
        with store.transaction() as connection:
            store.upsert_user(
                jsonable_encoder(users[DEFAULT_ADMIN_EMAIL]),
                connection=connection,
            )
            store.append_credit_transaction(
                jsonable_encoder(bonus_transaction),
                connection=connection,
            )
    logger.info("Default admin user created: %s", DEFAULT_ADMIN_EMAIL)

def get_current_user(authorization: Optional[str] = Header(default=None)) -> UserRecord:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing authentication token")

    token = authorization.removeprefix("Bearer ").strip()
    email = parse_auth_token(token)

    user = load_users().get(email)
    if not user or user.status != "active":
        raise HTTPException(status_code=401, detail="User is not active")

    return user

def require_admin(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


def validate_deepseek_base_url(value: str) -> str:
    normalized = value.strip().rstrip("/") or "https://api.deepseek.com"
    try:
        parsed = urlsplit(normalized)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("DeepSeek API 地址格式无效") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or "\\" in normalized
    ):
        raise ValueError("DeepSeek API 地址格式无效")
    if IS_PRODUCTION and (
        parsed.scheme != "https"
        or parsed.hostname.lower() not in DEEPSEEK_ALLOWED_HOSTS
        or port not in {None, 443}
    ):
        raise ValueError("生产环境 DeepSeek API 地址不在 HTTPS 白名单中")
    return normalized

def load_agent_settings() -> AgentSettings:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not SETTINGS_FILE.exists():
        return AgentSettings(deepseekApiKey=os.getenv("DEEPSEEK_API_KEY"))

    try:
        with SETTINGS_FILE.open("r", encoding="utf-8-sig") as file:
            settings = AgentSettings(**json.load(file))
    except (OSError, json.JSONDecodeError, TypeError, ValidationError) as error:
        quarantine_corrupt_json(SETTINGS_FILE, error)
        return AgentSettings(deepseekApiKey=os.getenv("DEEPSEEK_API_KEY"))

    if IS_PRODUCTION:
        settings.deepseekApiKey = os.getenv("DEEPSEEK_API_KEY")
    elif not settings.deepseekApiKey:
        settings.deepseekApiKey = os.getenv("DEEPSEEK_API_KEY")
    try:
        settings.deepseekBaseUrl = validate_deepseek_base_url(settings.deepseekBaseUrl)
    except ValueError:
        logger.error("Rejected unsafe DeepSeek API base URL from persisted settings")
        settings.deepseekBaseUrl = "https://api.deepseek.com"
    return settings

def save_agent_settings(settings: AgentSettings) -> None:
    payload = jsonable_encoder(settings)
    if IS_PRODUCTION:
        payload["deepseekApiKey"] = None
    atomic_write_json(SETTINGS_FILE, payload)


def persist_agent_run(run: AgentRun) -> bool:
    store = get_state_store()
    try:
        store.get_user(user_id=run.userId)
    except RecordNotFoundError:
        logger.warning("Skipping persistence for run %s because user %s is missing", run.id, run.userId)
        return False
    store.upsert_agent_run(jsonable_encoder(run))
    return True


def persist_shot(shot: Shot, run_id: Optional[str] = None) -> None:
    payload = jsonable_encoder(shot)
    if run_id:
        payload["runId"] = run_id
    get_state_store().upsert_shot(payload, default_run_id=run_id)


def persist_runtime_state(run: AgentRun) -> None:
    if not persist_agent_run(run):
        return
    scene_ids = {scene.id for scene in run.scenes}
    for shot_id in scene_ids:
        shot = shots_db.get(shot_id)
        if shot:
            persist_shot(shot, run.id)


def persist_uploaded_reference(reference: UploadedReference) -> None:
    get_state_store().upsert_uploaded_reference(jsonable_encoder(reference))


def load_agent_run_from_store(run_id: str) -> Optional[AgentRun]:
    try:
        payload = get_state_store().get_agent_run(run_id)
    except RecordNotFoundError:
        return None
    run = AgentRun(**payload)
    agent_runs[run.id] = run
    if run.idempotencyKey:
        agent_run_idempotency[f"{run.userId}:{run.idempotencyKey}"] = run.id
    for shot_payload in get_state_store().list_shots(run_id=run.id):
        shot = Shot(**shot_payload)
        shots_db[shot.id] = shot
    return run


def restore_persistent_state() -> None:
    store = get_state_store()
    persisted_runs_by_id = {
        payload["id"]: payload
        for payload in store.list_agent_runs(limit=500)
    }
    for payload in store.list_agent_runs_for_recovery():
        persisted_runs_by_id[payload["id"]] = payload
    persisted_runs = list(persisted_runs_by_id.values())
    persisted_shots = store.list_shots()
    persisted_references = store.list_uploaded_references()

    agent_runs.clear()
    shots_db.clear()
    uploaded_references.clear()
    agent_run_idempotency.clear()

    for payload in persisted_runs:
        run = AgentRun(**payload)
        agent_runs[run.id] = run
        if run.idempotencyKey:
            agent_run_idempotency[f"{run.userId}:{run.idempotencyKey}"] = run.id
    for payload in persisted_shots:
        shot = Shot(**payload)
        shots_db[shot.id] = shot
    for payload in persisted_references:
        reference = UploadedReference(**payload)
        if Path(reference.path).is_file():
            uploaded_references[reference.id] = reference

    logger.info(
        "Restored %s run(s), %s shot(s), and %s upload reference(s) from SQLite.",
        len(agent_runs),
        len(shots_db),
        len(uploaded_references),
    )


async def resume_persistent_tasks() -> None:
    planning_tasks: List[GenerationTask] = []
    generation_tasks: List[GenerationTask] = []
    assembly_runs: List[AgentRun] = []
    for run in agent_runs.values():
        if run.status in {"queued", "planning"} and not run.scenes:
            run.status = "queued"
            run.stage = "queued"
            planning_tasks.append(GenerationTask(run_id=run.id, scene_id="storyboard"))
            persist_agent_run(run)
            continue
        if run.status == "failed":
            maybe_refund_failed_run(run)
            continue
        if run.scenes:
            sync_run_from_shots(run)
            if run.status == "failed":
                maybe_refund_failed_run(run)
                continue
            if run.status != "completed" and all(
                scene.status == "completed" for scene in run.scenes
            ):
                assembly_runs.append(run)
                continue
        if run.status not in {"queued", "generating", "assembling"} or not run.scenes:
            continue
        run.status = "queued"
        run.stage = "jimeng_queued"
        for scene in run.scenes:
            shot = shots_db.get(scene.id)
            if not shot or shot.status in {"completed", "failed"}:
                continue
            shot.status = "waiting"
            shot.progress = 0
            generation_tasks.append(GenerationTask(run_id=run.id, scene_id=scene.id))
        persist_runtime_state(run)

    if planning_tasks:
        await planning_scheduler.submit_many(planning_tasks)
    if generation_tasks:
        await generation_scheduler.submit_many(generation_tasks)
    for run in assembly_runs:
        await maybe_compile_run(run)
    if planning_tasks or generation_tasks or assembly_runs:
        logger.info(
            "Resumed %s planning task(s), %s generation task(s), and %s assembly task(s).",
            len(planning_tasks),
            len(generation_tasks),
            len(assembly_runs),
        )

def normalize_jimeng_model(model: str) -> str:
    normalized = (model or "").strip()
    normalized = JIMENG_MODEL_ALIASES.get(normalized, normalized)
    if normalized not in SUPPORTED_JIMENG_MODELS:
        raise HTTPException(status_code=400, detail="不支持的即梦模型")
    return normalized

def agent_settings_to_public(settings: AgentSettings) -> AgentSettingsPublic:
    cli_status = cli_public_status()
    jimeng_model = JIMENG_MODEL_ALIASES.get(settings.jimengModel, settings.jimengModel)
    if jimeng_model not in SUPPORTED_JIMENG_MODELS:
        jimeng_model = "seedance2.0fast"
    return AgentSettingsPublic(
        deepseekBaseUrl=settings.deepseekBaseUrl,
        deepseekModel=settings.deepseekModel,
        deepseekApiKeySet=bool(settings.deepseekApiKey),
        jimengMode=settings.jimengMode,
        jimengApiUrl=settings.jimengApiUrl,
        jimengModel=jimeng_model,
        jimengRegion=settings.jimengRegion,
        jimengCliAvailable=cli_status["available"],
        jimengTokenPoolConfigured=cli_status["tokenPoolConfigured"],
        updatedAt=settings.updatedAt,
    )

def format_time(seconds: int) -> str:
    minutes = seconds // 60
    remaining_seconds = seconds % 60
    return f"{minutes}:{remaining_seconds:02d}"

def get_scene_durations(payload: AgentCreatePayload) -> List[int]:
    count = max((payload.duration + payload.segmentDuration - 1) // payload.segmentDuration, 1)
    durations = [payload.segmentDuration] * count
    durations[-1] = payload.duration - payload.segmentDuration * (count - 1)
    if len(durations) > 1 and durations[-1] < 4:
        combined = durations[-2] + durations[-1]
        durations[-2] = combined // 2
        durations[-1] = combined - durations[-2]
    return durations


def clean_reference_label(name: str, index: int) -> str:
    file_name = (name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    label = Path(file_name).stem.strip()
    generic_labels = {"", "image", "img", "photo", "picture", "reference", "ref", "upload"}
    if label.lower() in generic_labels or label.lower().startswith("ref-"):
        return f"参考图人物{index}"
    return label


def build_reference_slots(
    image_ids: List[str],
    image_names: List[str],
    image_roles: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    slots = []
    for index, _ in enumerate(image_ids, start=1):
        explicit_role = (image_roles[index - 1] if image_roles and index - 1 < len(image_roles) else "").strip()
        raw_name = image_names[index - 1] if index - 1 < len(image_names) else ""
        slot = f"@image_file_{index}"
        label = explicit_role or clean_reference_label(raw_name, index)
        slots.append({"index": index, "slot": slot, "label": label})
    return slots


def format_reference_slot_pairs(slots: List[Dict[str, Any]]) -> str:
    return "、".join(f"{item['label']}{item['slot']}" for item in slots)


def attach_reference_slots_to_known_labels(prompt: str, slots: List[Dict[str, Any]]) -> str:
    updated = prompt
    for item in sorted(slots, key=lambda entry: len(entry["label"]), reverse=True):
        label = re.escape(str(item["label"]))
        slot = re.escape(str(item["slot"]))
        pattern = re.compile(rf"(?<![\w@])({label})(?!{slot})(?!@image_file_\d)(?![\w])")
        updated = pattern.sub(rf"\1{item['slot']}", updated)
    return updated


def build_storyboard_reference_rule(payload: AgentCreatePayload) -> str:
    slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    if not slots:
        return "没有参考图片，需要完整描述人物的稳定视觉特征。"

    slot_lines = "\n".join(
        f"- {item['label']}：{item['slot']}（上传参考图 {item['index']}）"
        for item in slots
    )
    examples = format_reference_slot_pairs(slots)
    return f"""有参考图片，图片槽位如下：
{slot_lines}
角色引用硬性规则：
1. 必须把每张参考图绑定到对应人物；优先使用用户填写的角色名，缺失时才使用文件名或“参考图人物1”“参考图人物2”等稳定称呼。
2. 每一次写到人物姓名或角色称呼时，后面都必须立刻紧接对应图片槽位，格式如“{examples}”；姓名与 @image_file_N 之间不要加空格、括号或标点。
3. 不要只在首次出现时标注，所有分镜、所有动作主语、对话归属和同一人物的再次出现都要重复标注。
4. 不要出现没有 @image_file_N 的人物姓名；如果剧本里出现用户指定的新名字，也要为它选择最匹配的参考图并在每次出现时紧接同一个槽位。
5. 不要对参考图人物进行任何衣物、服装、配饰上的描述。"""


def confirmation_fingerprint(payload: AgentConfirmPayload) -> str:
    canonical_payload = {
        "candidateId": payload.candidateId,
        "scenes": [
            {
                "title": scene.title.strip(),
                "prompt": scene.prompt.strip(),
                "duration": scene.duration,
            }
            for scene in payload.scenes
        ],
    }
    serialized = json.dumps(canonical_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

def fallback_candidates(payload: AgentCreatePayload, run_id: str) -> List[AgentStoryboardCandidate]:
    titles = [
        "开场氛围建立",
        "主角动机显现",
        "关键线索出现",
        "空间关系推进",
        "情绪转折",
        "动作段落展开",
        "冲突升级",
        "视觉高潮",
        "尾声与回响",
    ]
    direction = "强调叙事清晰、镜头连续、动作可执行和情绪递进"
    reference_slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    scenes = []
    start = 0
    for scene_index, scene_duration in enumerate(get_scene_durations(payload)):
        end = start + scene_duration
        reference_note = (
            f"使用上传参考图保持人物一致。每次出现人物姓名或称呼时，后面必须立刻紧接图片槽位，例如{format_reference_slot_pairs(reference_slots)}。不要描述人物衣物服装。"
            if reference_slots
            else "完整描述人物外观、环境和关键视觉特征。"
        )
        scenes.append(
            AgentRunScene(
                id=f"{run_id}-c1-scene-{scene_index + 1}",
                number=str(scene_index + 1).zfill(2),
                time=f"{format_time(start)} - {format_time(end)}",
                title=titles[scene_index % len(titles)],
                duration=scene_duration,
                prompt=(
                    f"{payload.style}式分镜，{payload.ratio}，{direction}。{reference_note}"
                    f"本段必须独立描述画面主体、动作或对话、环境、光线、情绪和运镜。"
                    f"剧本内容：{payload.idea}"
                ),
            )
        )
        start = end
    return [
        AgentStoryboardCandidate(
            id=f"{run_id}-candidate-1",
            title="分镜剧本",
            summary=direction,
            scenes=scenes,
        )
    ]

def extract_json_object(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("Agent response did not contain JSON")

    json_text = cleaned[start : end + 1]
    try:
        return json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"分镜生成服务返回了非严格 JSON：{exc.msg}，位置 line {exc.lineno} column {exc.colno}"
        ) from exc

def build_storyboard_prompt(payload: AgentCreatePayload) -> str:
    scene_durations = get_scene_durations(payload)
    reference_rule = build_storyboard_reference_rule(payload)
    return f"""【基础设定】
我将使用即梦{payload.jimengModel}模型制作一个总长{payload.duration}秒的分段长视频，请你按照要求生成详细的提示词剧本，并可适当补充细节（人物对话、人物动作等，但必须包含我说的内容）。

【画面分镜风格】
使用{payload.style}式的分镜剧本，画幅为{payload.ratio}。{reference_rule}
每一段分镜目标时长为{payload.segmentDuration}秒，本次各段实际时长依次为：{scene_durations}秒。
需要考虑到视频生成模型无法看到上一段提示词，所以每一段之间应完全独立描述，重复写清人物、场景、时间、光线和必要的连续性信息。如有角色，则在剧本中跟随角色的动作或对话描述运镜。prompt 字段必须可直接提交给即梦；如果有参考图片，prompt 字段内所有人物姓名或称呼都必须紧接对应 @image_file_N。

【剧本描述】
{payload.idea}

【方案方向】
生成一套叙事清晰、镜头连续、动作可执行、适合用户继续修改的分镜剧本。

只输出 JSON，不要输出 Markdown 或解释。JSON 格式：
{{"title":"分镜剧本标题","summary":"一句话说明本方案特点","scenes":[{{"title":"分镜标题","prompt":"可直接提交给即梦 Seedance 2.0 的完整独立提示词"}}]}}
scenes 必须严格输出 {len(scene_durations)} 段。
JSON 字符串内部禁止使用未转义的英文双引号；人物对话请使用中文引号「」或中文冒号，避免破坏 JSON。"""

async def repair_storyboard_json(
    client: httpx.AsyncClient,
    settings: AgentSettings,
    invalid_content: str,
    parse_error: Exception,
    expected_scene_count: int,
) -> Dict[str, Any]:
    repair_prompt = f"""下面是一段分镜生成服务返回的 JSON，但它不是严格合法 JSON。
请只修复 JSON 语法，不要改写分镜内容，不要新增或删除字段，不要输出 Markdown。

要求：
1. 输出必须是一个合法 JSON object。
2. 顶层必须包含 title、summary、scenes。
3. scenes 必须严格保留 {expected_scene_count} 段。
4. JSON 字符串内部如果有对话，使用中文引号「」或正确转义英文双引号。

解析错误：
{parse_error}

待修复内容：
{invalid_content}
"""
    response = await client.post(
        f"{settings.deepseekBaseUrl.rstrip('/')}/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.deepseekApiKey}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.deepseekModel,
            "messages": [
                {
                    "role": "system",
                    "content": "你是严格的 JSON 修复器。只输出可被 json.loads 解析的合法 JSON object。",
                },
                {"role": "user", "content": repair_prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "stream": False,
        },
    )
    response.raise_for_status()
    repaired_content = response.json()["choices"][0]["message"]["content"]
    return extract_json_object(repaired_content)

async def plan_storyboard_candidate(
    payload: AgentCreatePayload,
    run_id: str,
    settings: AgentSettings,
) -> AgentStoryboardCandidate:
    if not settings.deepseekApiKey:
        raise RuntimeError("管理员尚未配置分镜生成服务")
    system_prompt = (
        "你是专业的视频分镜编剧。你只负责写详细、可编辑、可直接交给即梦 Seedance 2.0 的分镜剧本，"
        "不负责生成视频，也不执行任何外部工具。必须输出合法 JSON。"
    )

    scene_durations = get_scene_durations(payload)

    async with httpx.AsyncClient(timeout=180.0) as client:
        response = await client.post(
            f"{settings.deepseekBaseUrl.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.deepseekApiKey}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.deepseekModel,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": build_storyboard_prompt(payload)},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.85,
                "stream": False,
            },
        )
        response.raise_for_status()
        data = response.json()

        content = data["choices"][0]["message"]["content"]
        try:
            planned = extract_json_object(content)
        except ValueError as exc:
            logger.warning(
                "Storyboard generator returned malformed JSON. Attempting repair: %s",
                exc,
            )
            planned = await repair_storyboard_json(
                client,
                settings,
                content,
                exc,
                len(scene_durations),
            )

    raw_scenes = planned.get("scenes") or []
    if len(raw_scenes) != len(scene_durations):
        raise RuntimeError(
            f"分镜生成服务返回了 {len(raw_scenes)} 段，预期 {len(scene_durations)} 段"
        )

    scenes = []
    reference_slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    start = 0
    for index, (scene, scene_duration) in enumerate(zip(raw_scenes, scene_durations)):
        end = start + scene_duration
        scene_prompt = str(scene.get("prompt") or "").strip()
        if reference_slots:
            scene_prompt = attach_reference_slots_to_known_labels(scene_prompt, reference_slots)
        scenes.append(
            AgentRunScene(
                id=f"{run_id}-c1-scene-{index + 1}",
                number=str(index + 1).zfill(2),
                time=f"{format_time(start)} - {format_time(end)}",
                title=str(scene.get("title") or f"分镜 {index + 1}"),
                duration=scene_duration,
                prompt=scene_prompt,
            )
        )
        start = end

    if any(len(scene.prompt) < 10 for scene in scenes):
        raise RuntimeError("分镜生成服务返回了空白或过短的分镜提示词")
    return AgentStoryboardCandidate(
        id=f"{run_id}-candidate-1",
        title=str(planned.get("title") or "分镜剧本"),
        summary=str(planned.get("summary") or "可编辑的 Seedance 2.0 分镜方案"),
        scenes=scenes,
    )

async def build_scene_plan(
    payload: AgentCreatePayload,
    run_id: str,
    settings: AgentSettings,
) -> tuple[List[AgentStoryboardCandidate], str]:
    if not settings.deepseekApiKey:
        logger.warning("DeepSeek is not configured; using the deterministic local storyboard planner")
        return fallback_candidates(payload, run_id), "local-storyboard"

    try:
        candidate = await plan_storyboard_candidate(payload, run_id, settings)
        return [candidate], settings.deepseekModel
    except Exception as exc:
        raise RuntimeError(f"分镜剧本生成失败：{exc}") from exc

def sync_run_from_shots(run: AgentRun) -> AgentRun:
    if not run.scenes:
        return run

    synced_scenes = []
    for scene in run.scenes:
        shot = shots_db.get(scene.id)
        if shot:
            scene.status = backend_status_to_agent_status(shot.status)
            scene.progress = shot.progress
            scene.videoUrl = sign_output_url(shot.videoUrl)
            scene.error = shot.error
            scene.attempts = shot.attempts
            scene.accountId = shot.accountId
        synced_scenes.append(scene)

    run.scenes = synced_scenes
    if run.status in {"queued", "generating", "assembling", "completed", "failed"}:
        total_progress = sum(scene.progress for scene in run.scenes)
        scene_progress = round(total_progress / max(len(run.scenes), 1))
        run.progress = min(95, 20 + round(scene_progress * 0.75))
        if any(scene.status == "generating" for scene in run.scenes):
            run.stage = "jimeng_generating"
        if all(scene.status in {"completed", "failed"} for scene in run.scenes):
            completed_scenes = [scene for scene in run.scenes if scene.status == "completed" and scene.videoUrl]
            failed_scenes = [scene for scene in run.scenes if scene.status == "failed"]
            if failed_scenes:
                run.status = "failed"
                run.stage = "failed"
                run.finalVideoUrl = None
                run.error = (
                    f"{len(failed_scenes)} 个分镜生成失败，"
                    f"已成功 {len(completed_scenes)} 个分镜"
                )
            elif run.status == "completed":
                # Synchronization runs on every read; keep terminal state idempotent.
                run.stage = "completed"
                run.progress = 100
            elif run.status == "failed":
                # Assembly and delivery failures can happen after every scene
                # completed successfully; do not reopen them as assembly work.
                run.stage = "failed"
            else:
                run.status = "assembling"
                run.stage = "assembling"
                run.progress = 96
    run.finalVideoUrl = sign_output_url(run.finalVideoUrl)
    run.updatedAt = time.time()
    agent_runs[run.id] = run
    persist_runtime_state(run)
    return run

def backend_status_to_agent_status(status: str) -> str:
    return {
        "idle": "queued",
        "waiting": "queued",
        "generating": "generating",
        "completed": "completed",
        "failed": "failed",
    }.get(status, status)

async def process_agent_run(run_id: str) -> None:
    run = agent_runs.get(run_id)
    if not run:
        return

    payload = AgentCreatePayload(
        idea=run.idea,
        duration=run.duration,
        segmentDuration=run.segmentDuration,
        style=run.style,
        ratio=run.ratio,
        jimengModel=run.jimengModel,
        imageNames=run.imageNames,
        imageRoles=run.imageRoles,
        imageIds=run.imageIds,
    )

    try:
        settings = load_agent_settings()
        run.status = "planning"
        run.stage = "storyboard_planning" if settings.deepseekApiKey else "local_planning"
        run.progress = 8
        run.updatedAt = time.time()
        agent_runs[run_id] = run
        persist_agent_run(run)

        candidates, planner_model = await build_scene_plan(payload, run_id, settings)
        run.agentModel = planner_model
        run.candidates = candidates
        run.status = "awaiting_confirmation"
        run.stage = "awaiting_confirmation"
        run.progress = 20
        run.updatedAt = time.time()
        agent_runs[run_id] = run
        persist_agent_run(run)
        logger.info("Agent run %s created %s editable storyboard candidates.", run_id, len(candidates))
    except Exception as exc:
        run.status = "failed"
        run.stage = "failed"
        run.error = str(exc)
        run.progress = 0
        run.updatedAt = time.time()
        agent_runs[run_id] = run
        persist_agent_run(run)
        logger.exception("Agent run %s failed: %s", run_id, exc)


async def execute_planning_task(task: GenerationTask, _: GenerationAccount) -> None:
    await process_agent_run(task.run_id)


planning_scheduler = GenerationScheduler(
    accounts=[GenerationAccount(id="storyboard-planner", max_concurrency=PLANNING_CONCURRENCY)],
    executor=execute_planning_task,
    max_pending=PLANNING_MAX_PENDING,
    max_attempts=1,
)

def get_run_reference_paths(run: AgentRun) -> List[Path]:
    paths = []
    for image_id in run.imageIds:
        reference = uploaded_references.get(image_id)
        if reference and reference.userId == run.userId:
            paths.append(Path(reference.path))
    return paths


def local_path_to_output_url(path: Path) -> Optional[str]:
    try:
        relative_path = path.resolve().relative_to(OUTPUTS_DIR.resolve())
    except ValueError:
        return None
    encoded_path = "/".join(quote(part) for part in relative_path.parts)
    return f"/api/outputs/{encoded_path}"


def output_url_to_local_path(url: Optional[str]) -> Optional[Path]:
    if not url:
        return None
    parsed_path = urlsplit(url).path
    prefix = next(
        (value for value in ("/api/outputs/", "/outputs/") if parsed_path.startswith(value)),
        None,
    )
    if not prefix:
        return None
    try:
        relative_path = normalize_output_relative_path(parsed_path.removeprefix(prefix))
    except ValueError:
        return None
    root = OUTPUTS_DIR.resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


async def maybe_compile_run(run: AgentRun) -> None:
    if not run.scenes or not all(scene.status == "completed" for scene in run.scenes):
        return
    lock = run_compilation_locks.setdefault(run.id, asyncio.Lock())
    async with lock:
        if run.status == "completed" and run.finalVideoUrl:
            return
        raw_urls = [shots_db[scene.id].videoUrl for scene in run.scenes if scene.id in shots_db]
        if len(raw_urls) == 1:
            run.finalVideoUrl = raw_urls[0]
            run.status = "completed"
            run.stage = "completed"
            run.progress = 100
            run.error = None
            run.updatedAt = time.time()
            persist_runtime_state(run)
            return

        clip_paths = [output_url_to_local_path(url) for url in raw_urls]
        if len(raw_urls) != len(run.scenes) or any(path is None for path in clip_paths):
            run.finalVideoUrl = None
            run.status = "failed"
            run.stage = "failed"
            run.progress = 95
            run.error = "上游未返回可合成的本地分镜文件，最终视频未交付"
            run.updatedAt = time.time()
            if run.creditChargedAt and not run.creditRefundedAt and run.creditCost > 0:
                settle_run_refund(
                    run,
                    run.creditCost,
                    f"最终视频未交付自动退回：{run.id}",
                )
            else:
                persist_runtime_state(run)
            return

        run.status = "assembling"
        run.stage = "assembling"
        run.progress = 97
        run.updatedAt = time.time()
        persist_runtime_state(run)
        output_path = OUTPUTS_DIR / run.id / "final.mp4"
        try:
            await compile_video_clips(
                [path for path in clip_paths if path is not None],
                output_path,
                timeout_seconds=600,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Video assembly failed for run %s", run.id)
            run.status = "failed"
            run.stage = "failed"
            run.error = f"视频片段合成失败：{exc}"
            run.progress = 97
            run.updatedAt = time.time()
            if run.creditChargedAt and not run.creditRefundedAt and run.creditCost > 0:
                settle_run_refund(
                    run,
                    run.creditCost,
                    f"视频合成失败自动退回：{run.id}",
                )
            else:
                persist_runtime_state(run)
            return

        run.finalVideoUrl = local_path_to_output_url(output_path)
        run.status = "completed"
        run.stage = "completed"
        run.progress = 100
        run.error = None
        run.updatedAt = time.time()
        persist_runtime_state(run)

def is_retryable_generation_error(exc: Exception) -> bool:
    if isinstance(exc, JimengCliTaskPending):
        return True
    if isinstance(exc, JimengCliSubmissionUncertain):
        return False
    if not isinstance(exc, (JimengCliError, TimeoutError, httpx.TimeoutException, httpx.NetworkError)):
        return False
    message = str(exc).lower()
    retryable_markers = (
        "429",
        "rate limit",
        "too many",
        "timeout",
        "timed out",
        "temporarily",
        "connection",
        "502",
        "503",
        "504",
        "并发",
        "超时",
    )
    return any(marker in message for marker in retryable_markers)


def maybe_refund_failed_run(run: AgentRun) -> None:
    if run.status != "failed" or not run.creditChargedAt or run.creditRefundedAt or run.creditCost <= 0:
        return
    failed_durations = [scene.duration for scene in run.scenes if scene.status == "failed"]
    if failed_durations:
        refund_amount = calculate_video_credit_cost(run.jimengModel, failed_durations)
        description = f"失败分镜自动退回：{run.id} / {len(failed_durations)} 段"
    elif run.scenes and all(scene.status == "completed" for scene in run.scenes):
        refund_amount = run.creditCost
        description = f"视频合成失败自动退回：{run.id}"
    else:
        return
    settle_run_refund(
        run,
        refund_amount,
        description,
    )


async def execute_generation_task(task: GenerationTask, account: GenerationAccount) -> None:
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        raise RuntimeError(f"Generation task state is missing: {task.run_id}/{task.scene_id}")
    if shot.status == "completed":
        return

    scene = next((item for item in run.scenes if item.id == task.scene_id), None)
    if not scene:
        raise RuntimeError(f"Scene is missing from Agent run: {task.scene_id}")

    settings = load_agent_settings()
    reference_paths = get_run_reference_paths(run)
    shot.status = "generating"
    shot.progress = 5
    shot.error = None
    shot.attempts = task.attempt
    shot.accountId = account.id
    run.status = "generating"
    run.stage = "jimeng_generating"
    run.error = None
    run.updatedAt = time.time()
    sync_run_from_shots(run)

    if settings.jimengMode == "mock":
        await simulate_mock_video_generation(
            shot.id,
            shots_db=shots_db,
            mock_videos=MOCK_VIDEOS,
            step_seconds=MOCK_GENERATION_STEP_SECONDS,
            error_rate=MOCK_GENERATION_ERROR_RATE,
            logger=logger,
        )
        if shot.status != "completed":
            raise JimengCliError(shot.error or "Mock video generation failed")
    elif settings.jimengMode == "cli":
        reference_instruction = ""
        if reference_paths:
            slots = build_reference_slots(
                run.imageIds[: len(reference_paths)],
                run.imageNames,
                run.imageRoles,
            )
            slot_pairs = format_reference_slot_pairs(slots)
            reference_instruction = (
                f"使用参考图片 {slot_pairs} 保持角色与场景一致。"
                "每次出现人物姓名或角色称呼时，后面必须立刻紧接对应 @image_file_N。"
            )
        scene_output_dir = OUTPUTS_DIR / run.id / scene.id
        if shot.externalTaskId:
            result = await resume_dreamina_video(
                submit_id=shot.externalTaskId,
                output_dir=scene_output_dir,
                public_root=OUTPUTS_DIR,
                public_url_prefix="/api/outputs",
                command_override=account.command,
                env_overrides=account.env,
            )
        else:
            def record_external_task(submit_id: str) -> None:
                shot.externalTaskId = submit_id
                shot.externalStatus = "querying"
                shot.externalSubmissionUncertain = False
                persist_shot(shot, run.id)

            result = await generate_video(
                prompt=f"{reference_instruction}{scene.prompt}",
                duration=scene.duration,
                ratio=run.ratio,
                model=run.jimengModel or settings.jimengModel,
                region=settings.jimengRegion,
                output_dir=scene_output_dir,
                reference_paths=reference_paths,
                public_root=OUTPUTS_DIR,
                public_url_prefix="/api/outputs",
                cli_backend=account.backend,
                command_override=account.command,
                env_overrides=account.env,
                on_submit=record_external_task,
            )
        if result.submit_id:
            shot.externalTaskId = result.submit_id
        shot.externalStatus = "success"
        local_video_url = None
        for file_value in result.files:
            candidate = Path(file_value).expanduser()
            if not candidate.is_absolute():
                candidate = scene_output_dir / candidate
            if candidate.is_file() and candidate.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}:
                local_video_url = local_path_to_output_url(candidate)
                if local_video_url:
                    break
        shot.videoUrl = local_video_url or result.video_url
        shot.progress = 100
        shot.status = "completed"
    else:
        raise RuntimeError(f"不支持的即梦接入模式：{settings.jimengMode}")

    sync_run_from_shots(run)
    await maybe_compile_run(run)
    maybe_refund_failed_run(run)
    logger.info(
        "Jimeng scene %s completed on account %s (attempt %s).",
        scene.id,
        account.id,
        task.attempt,
    )


async def handle_generation_failure(
    task: GenerationTask,
    account: GenerationAccount,
    exc: Exception,
    will_retry: bool,
) -> None:
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        return
    if isinstance(exc, JimengCliTaskPending):
        shot.status = "waiting"
        shot.progress = max(shot.progress, 5)
        shot.attempts = task.attempt
        shot.accountId = account.id
        shot.externalTaskId = exc.submit_id
        shot.externalStatus = exc.status
        shot.error = str(exc)
        sync_run_from_shots(run)
        run.status = "generating"
        run.stage = "jimeng_waiting_external"
        run.error = None
        run.updatedAt = time.time()
        persist_runtime_state(run)
        logger.info(
            "Jimeng scene %s remains pending upstream; the same task will be queried again.",
            task.scene_id,
        )
        return
    if isinstance(exc, JimengCliSubmissionUncertain):
        shot.status = "waiting"
        shot.progress = max(shot.progress, 5)
        shot.attempts = task.attempt
        shot.accountId = account.id
        shot.externalSubmissionUncertain = True
        shot.externalStatus = "submission_uncertain"
        shot.error = str(exc)
        sync_run_from_shots(run)
        run.status = "failed"
        run.stage = "manual_reconciliation"
        run.error = str(exc)
        run.updatedAt = time.time()
        persist_runtime_state(run)
        logger.error(
            "Jimeng scene %s has an uncertain submission and requires manual reconciliation.",
            task.scene_id,
        )
        return
    shot.progress = 0
    shot.attempts = task.attempt
    shot.accountId = account.id
    shot.error = str(exc)
    if will_retry:
        shot.status = "waiting"
        run.status = "generating"
        run.stage = "jimeng_retrying"
    else:
        shot.status = "failed"
    run.updatedAt = time.time()
    sync_run_from_shots(run)
    maybe_refund_failed_run(run)
    logger.warning(
        "Jimeng scene %s failed on account %s (attempt %s, retry=%s): %s",
        task.scene_id,
        account.id,
        task.attempt,
        will_retry,
        exc,
    )


generation_scheduler = GenerationScheduler(
    accounts=load_generation_accounts(),
    executor=execute_generation_task,
    failure_handler=handle_generation_failure,
    retry_predicate=is_retryable_generation_error,
    max_pending=GENERATION_MAX_PENDING,
    max_attempts=GENERATION_MAX_ATTEMPTS,
    retry_base_seconds=GENERATION_RETRY_BASE_SECONDS,
)

@app.on_event("startup")
async def startup_event():
    ensure_default_admin()
    restore_persistent_state()
    await planning_scheduler.start()
    await generation_scheduler.start()
    await resume_persistent_tasks()
    if ENABLE_LEGACY_MOCK_WORKER:
        worker_task = asyncio.create_task(legacy_queue_worker(
            task_queue=task_queue,
            shots_db=shots_db,
            cookie_pool=cookie_pool,
            mock_videos=MOCK_VIDEOS,
            step_seconds=MOCK_GENERATION_STEP_SECONDS,
            error_rate=MOCK_GENERATION_ERROR_RATE,
            logger=logger,
        ))
        active_workers.append(worker_task)

@app.on_event("shutdown")
async def shutdown_event():
    await planning_scheduler.stop()
    await generation_scheduler.stop()
    for w in active_workers:
        w.cancel()
    await asyncio.gather(*active_workers, return_exceptions=True)

# ==========================================
# REST API Routes
# ==========================================

@app.post("/auth/register", response_model=AuthResponse)
def register_user(payload: RegisterPayload, request: Request):
    assert_registration_allowed(request)
    email = payload.email.strip().lower()
    name = payload.name.strip()

    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Name must be at least 2 characters")
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    with _data_lock:
        users = load_users()
        if email in users:
            raise HTTPException(status_code=400, detail="Email is already registered")

        user = UserRecord(
            id=f"user-{secrets.token_hex(8)}",
            name=name,
            email=email,
            passwordHash=hash_password(payload.password),
            role="user",
            status="active",
            creditBalance=FIRST_REGISTER_BONUS_CREDITS,
            createdAt=time.time(),
            lastLoginAt=time.time(),
            loginCount=1,
        )
        users[email] = user
        bonus_transaction = create_credit_transaction(
            user,
            "bonus",
            FIRST_REGISTER_BONUS_CREDITS,
            user.creditBalance,
            "首次注册赠送积分",
            run_id=f"registration:{user.id}",
        )
        store = get_state_store()
        with store.transaction() as connection:
            store.upsert_user(jsonable_encoder(user), connection=connection)
            store.append_credit_transaction(
                jsonable_encoder(bonus_transaction),
                connection=connection,
            )

    return AuthResponse(token=create_auth_token(email), user=user_to_public(user))

@app.post("/auth/login", response_model=AuthResponse)
def login_user(payload: AuthPayload, request: Request):
    email = payload.email.strip().lower()
    assert_login_allowed(request, email)
    with _data_lock:
        users = load_users()
        user = users.get(email)

        if not user or not verify_password(payload.password, user.passwordHash):
            record_login_failure(request, email)
            raise HTTPException(status_code=401, detail="Invalid email or password")
        if user.status != "active":
            record_login_failure(request, email)
            raise HTTPException(status_code=403, detail="User has been disabled")

        user.lastLoginAt = time.time()
        user.loginCount += 1
        users[email] = user
        save_users(users)
        clear_login_failures(request, email)

    return AuthResponse(token=create_auth_token(email), user=user_to_public(user))

@app.get("/auth/me", response_model=PublicUser)
def get_me(current_user: UserRecord = Depends(get_current_user)):
    return user_to_public(current_user)

@app.post("/auth/refresh", response_model=AuthResponse)
def refresh_auth(current_user: UserRecord = Depends(get_current_user)):
    return AuthResponse(token=create_auth_token(current_user.email), user=user_to_public(current_user))

@app.get("/billing/me", response_model=BillingOverview)
def get_billing_overview(current_user: UserRecord = Depends(get_current_user)):
    return build_billing_overview(current_user)

@app.post("/billing/recharge", response_model=RechargeSubmission)
def create_recharge(payload: RechargePayload, current_user: UserRecord = Depends(get_current_user)):
    request_record: Optional[RechargeRequestRecord] = None
    if ENABLE_SELF_SERVICE_RECHARGE:
        recharge_user_credits(current_user.email, payload.packageId)
    else:
        request_record = submit_recharge_request(current_user, payload.packageId)
    refreshed_user = load_users()[current_user.email.lower()]
    return RechargeSubmission(
        billing=build_billing_overview(refreshed_user),
        request=request_record,
    )


@app.get("/billing/recharge-requests", response_model=List[RechargeRequestRecord])
def get_my_recharge_requests(current_user: UserRecord = Depends(get_current_user)):
    return [
        RechargeRequestRecord(**item)
        for item in get_state_store().list_recharge_requests(user_id=current_user.id, limit=50)
    ]


@app.get("/admin/recharge-requests", response_model=List[RechargeRequestRecord])
def get_admin_recharge_requests(
    status: Optional[str] = None,
    _: UserRecord = Depends(require_admin),
):
    if status and status not in {"pending", "approved", "rejected"}:
        raise HTTPException(status_code=400, detail="不支持的充值申请状态")
    return [
        RechargeRequestRecord(**item)
        for item in get_state_store().list_recharge_requests(status=status, limit=200)
    ]


@app.post("/admin/recharge-requests/{request_id}/decision", response_model=RechargeRequestRecord)
def handle_recharge_request(
    request_id: str,
    decision: RechargeDecision,
    admin: UserRecord = Depends(require_admin),
):
    return decide_recharge_request(request_id, decision, admin)


@app.get("/admin/credit-transactions", response_model=List[CreditTransaction])
def get_admin_credit_transactions(
    transaction_type: Optional[str] = None,
    user_id: Optional[str] = None,
    limit: int = 200,
    _: UserRecord = Depends(require_admin),
):
    bounded_limit = min(max(int(limit), 1), 500)
    return [
        CreditTransaction(**item)
        for item in get_state_store().list_credit_transactions(
            user_id=user_id,
            transaction_type=transaction_type,
            limit=bounded_limit,
        )
    ]


@app.post("/admin/billing/self-grant", response_model=AdminSelfGrantResult)
def create_admin_self_grant(
    payload: AdminSelfGrantPayload,
    admin: UserRecord = Depends(require_admin),
):
    return grant_admin_self_credits(admin, payload)


@app.get("/admin/users", response_model=List[PublicUser])
def get_users(_: UserRecord = Depends(require_admin)):
    users = load_users()
    return sorted(
        [user_to_public(user) for user in users.values()],
        key=lambda user: user.createdAt,
        reverse=True,
    )

@app.get("/admin/stats")
def get_admin_stats(_: UserRecord = Depends(require_admin)):
    scheduler_status = generation_scheduler.snapshot()
    planning_status = planning_scheduler.snapshot()
    users = list(load_users().values())
    transactions = load_credit_transactions()
    active_users = [user for user in users if user.status == "active"]
    recent_logins = [user for user in users if user.lastLoginAt and time.time() - user.lastLoginAt < 86400 * 7]
    active_agent_runs = [
        run for run in agent_runs.values()
        if run.status in {"queued", "planning", "awaiting_confirmation", "generating"}
    ]
    failed_agent_runs = [run for run in agent_runs.values() if run.status == "failed"]

    return {
        "totalUsers": len(users),
        "activeUsers": len(active_users),
        "recentLogins": len(recent_logins),
        "adminUsers": len([user for user in users if user.role == "admin"]),
        "generatedShots": len(shots_db),
        "queueSize": scheduler_status["pending"] + planning_status["pending"],
        "generationQueueSize": scheduler_status["pending"],
        "planningQueueSize": planning_status["pending"],
        "queueActive": scheduler_status["active"],
        "queueConcurrency": scheduler_status["totalConcurrency"],
        "legacyQueueSize": task_queue.qsize(),
        "agentRuns": len(agent_runs),
        "activeAgentRuns": len(active_agent_runs),
        "failedAgentRuns": len(failed_agent_runs),
        "userCreditBalance": sum(user.creditBalance for user in users),
        "rechargeRevenueCny": round(sum(
            transaction.priceCny or 0
            for transaction in transactions
            if transaction.type == "recharge"
        ), 2),
    }

@app.get("/admin/agent/config", response_model=AgentSettingsPublic)
def get_agent_config(_: UserRecord = Depends(require_admin)):
    return agent_settings_to_public(load_agent_settings())

@app.put("/admin/agent/config", response_model=AgentSettingsPublic)
def update_agent_config(payload: AgentSettingsUpdate, _: UserRecord = Depends(require_admin)):
    current = load_agent_settings()
    if IS_PRODUCTION and payload.deepseekApiKey:
        raise HTTPException(
            status_code=400,
            detail="生产环境的 DeepSeek API Key 只能通过 DEEPSEEK_API_KEY 环境变量配置",
        )
    next_key = (
        os.getenv("DEEPSEEK_API_KEY")
        if IS_PRODUCTION
        else (payload.deepseekApiKey.strip() if payload.deepseekApiKey else current.deepseekApiKey)
    )

    jimeng_mode = payload.jimengMode.strip().lower()
    if jimeng_mode not in {"cli", "mock"}:
        raise HTTPException(status_code=400, detail="即梦接入模式仅支持 cli 或 mock")
    jimeng_region = payload.jimengRegion.strip().lower()
    if jimeng_region not in {"cn", "us", "hk", "jp", "sg"}:
        raise HTTPException(status_code=400, detail="不支持的即梦区域")

    try:
        deepseek_base_url = validate_deepseek_base_url(payload.deepseekBaseUrl)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = AgentSettings(
        deepseekBaseUrl=deepseek_base_url,
        deepseekModel=payload.deepseekModel.strip() or "deepseek-v4-flash",
        deepseekApiKey=next_key,
        jimengMode=jimeng_mode,
        jimengApiUrl=payload.jimengApiUrl,
        jimengModel=normalize_jimeng_model(payload.jimengModel),
        jimengRegion=jimeng_region,
        updatedAt=time.time(),
    )
    save_agent_settings(settings)
    return agent_settings_to_public(settings)

@app.get("/admin/agent/status")
def get_agent_status(_: UserRecord = Depends(require_admin)):
    settings = load_agent_settings()
    scheduler_status = generation_scheduler.snapshot()
    planning_status = planning_scheduler.snapshot()
    active_runs = [sync_run_from_shots(run) for run in agent_runs.values()]
    active_runs = sorted(active_runs, key=lambda item: item.updatedAt, reverse=True)
    return {
        "config": agent_settings_to_public(settings),
        "queueSize": scheduler_status["pending"] + planning_status["pending"],
        "planningQueueSize": planning_status["pending"],
        "queuedScenes": scheduler_status["queued"],
        "activeScenes": scheduler_status["active"],
        "generationScheduler": scheduler_status,
        "planningScheduler": planning_status,
        "activeCookies": scheduler_status["accountCount"],
        "busyCookies": len([
            account for account in scheduler_status["accounts"] if account["active"] > 0
        ]),
        "runningRuns": len([
            run for run in active_runs
            if run.status in {"queued", "planning", "awaiting_confirmation", "generating"}
        ]),
        "failedRuns": len([run for run in active_runs if run.status == "failed"]),
        "recentRuns": active_runs[:8],
    }

@app.get("/admin/jimeng/account")
async def get_jimeng_account(_: UserRecord = Depends(require_admin), limit: int = 10):
    task_limit = max(1, min(limit, 30))
    return await get_account_snapshot(task_limit=task_limit)

@app.post("/agent/uploads", response_model=AgentUploadResponse)
async def upload_agent_reference(
    image: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
):
    allowed_types = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
    extension = allowed_types.get(image.content_type or "")
    if not extension:
        raise HTTPException(status_code=400, detail="仅支持 JPG、PNG 或 WebP 参考图片")

    owned_references = [
        reference for reference in uploaded_references.values()
        if reference.userId == current_user.id
    ]
    if len(owned_references) >= MAX_UPLOADS_PER_USER:
        raise HTTPException(status_code=429, detail="参考图片数量已达到账号上限")
    current_total = sum(
        Path(reference.path).stat().st_size
        for reference in owned_references
        if Path(reference.path).is_file()
    )
    if current_total >= MAX_UPLOAD_TOTAL_BYTES_PER_USER:
        raise HTTPException(status_code=429, detail="参考图片存储空间已达到账号上限")

    content = await image.read(MAX_UPLOAD_BYTES + 1)
    await image.close()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="单张参考图片超过大小限制")
    if not content:
        raise HTTPException(status_code=400, detail="参考图片为空")
    detected_type = detect_image_type(content)
    if detected_type != image.content_type:
        raise HTTPException(status_code=400, detail="参考图片内容与文件类型不匹配")
    if current_total + len(content) > MAX_UPLOAD_TOTAL_BYTES_PER_USER:
        raise HTTPException(status_code=429, detail="参考图片存储空间已达到账号上限")

    image_id = f"ref-{secrets.token_hex(12)}"
    user_dir = UPLOADS_DIR / current_user.id
    user_dir.mkdir(parents=True, exist_ok=True)
    file_path = user_dir / f"{image_id}{extension}"
    file_path.write_bytes(content)
    safe_name = re.sub(
        r"[\x00-\x1f\x7f]",
        "",
        Path(image.filename or f"reference{extension}").name,
    )[:255]
    reference = UploadedReference(
        id=image_id,
        userId=current_user.id,
        name=safe_name or f"reference{extension}",
        path=str(file_path),
    )
    uploaded_references[image_id] = reference
    persist_uploaded_reference(reference)
    return AgentUploadResponse(id=image_id, name=reference.name)

@app.post("/agent/runs", response_model=AgentRun)
async def create_agent_run(
    payload: AgentCreatePayload,
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    if not payload.idea.strip():
        raise HTTPException(status_code=400, detail="请先填写视频创意")
    invalid_references = [
        image_id for image_id in payload.imageIds
        if image_id not in uploaded_references
        or uploaded_references[image_id].userId != current_user.id
    ]
    if invalid_references:
        raise HTTPException(status_code=400, detail="存在无效或无权访问的参考图片")
    if payload.imageIds:
        if len(payload.imageRoles) != len(payload.imageIds):
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应角色名")
        if any(not role.strip() for role in payload.imageRoles):
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应角色名")
    jimeng_model = normalize_jimeng_model(payload.jimengModel)
    estimated_credit_cost = calculate_video_credit_cost(jimeng_model, get_scene_durations(payload))
    normalized_idempotency_key = (idempotency_key or "").strip()
    if len(normalized_idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key cannot exceed 128 characters")
    scoped_idempotency_key = (
        f"{current_user.id}:{normalized_idempotency_key}" if normalized_idempotency_key else None
    )
    async with agent_submission_lock:
        store = get_state_store()
        if scoped_idempotency_key:
            existing_run_id = agent_run_idempotency.get(scoped_idempotency_key)
            existing_run = agent_runs.get(existing_run_id) if existing_run_id else None
            if existing_run:
                return sync_run_from_shots(existing_run)
            persisted_run = store.find_agent_run_by_idempotency(
                current_user.id,
                normalized_idempotency_key,
            )
            if persisted_run:
                existing_run = AgentRun(**persisted_run)
                agent_runs[existing_run.id] = existing_run
                agent_run_idempotency[scoped_idempotency_key] = existing_run.id
                for shot_payload in store.list_shots(run_id=existing_run.id):
                    shot = Shot(**shot_payload)
                    shots_db[shot.id] = shot
                return sync_run_from_shots(existing_run)

        active_statuses = ("queued", "planning", "generating", "assembling")
        if store.count_agent_runs(
            user_id=current_user.id,
            statuses=active_statuses,
        ) >= MAX_ACTIVE_RUNS_PER_USER:
            raise HTTPException(
                status_code=429,
                detail="同时处理中的视频任务已达上限，请等待现有任务完成",
                headers={"Retry-After": "30"},
            )
        if store.count_agent_runs(
            user_id=current_user.id,
            created_after=time.time() - 86400,
        ) >= MAX_RUNS_PER_USER_PER_DAY:
            raise HTTPException(
                status_code=429,
                detail="过去 24 小时创建的视频任务已达上限",
                headers={"Retry-After": "3600"},
            )

        run_id = f"agent-{int(time.time() * 1000)}-{secrets.token_hex(4)}"
        run = AgentRun(
            id=run_id,
            userId=current_user.id,
            userEmail=current_user.email,
            status="queued",
            stage="queued",
            progress=2,
            idea=payload.idea.strip(),
            duration=payload.duration,
            segmentDuration=payload.segmentDuration,
            style=payload.style,
            ratio=payload.ratio,
            jimengModel=jimeng_model,
            estimatedCreditCost=estimated_credit_cost,
            imageNames=payload.imageNames,
            imageRoles=payload.imageRoles,
            imageIds=payload.imageIds,
            idempotencyKey=normalized_idempotency_key or None,
            createdAt=time.time(),
            updatedAt=time.time(),
        )

        duplicate_run: Optional[AgentRun] = None

        def commit_agent_run() -> None:
            nonlocal duplicate_run
            persisted = store.upsert_agent_run(jsonable_encoder(run))
            if persisted["id"] != run_id:
                duplicate_run = AgentRun(**persisted)
                raise IdempotencyConflictError("Agent run idempotency key was committed concurrently")
            agent_runs[run_id] = run
            if scoped_idempotency_key:
                agent_run_idempotency[scoped_idempotency_key] = run_id

        try:
            await planning_scheduler.submit_many(
                [GenerationTask(run_id=run_id, scene_id="storyboard")],
                before_enqueue=commit_agent_run,
            )
        except IdempotencyConflictError:
            if duplicate_run is None:
                raise
            agent_runs[duplicate_run.id] = duplicate_run
            if scoped_idempotency_key:
                agent_run_idempotency[scoped_idempotency_key] = duplicate_run.id
            return sync_run_from_shots(duplicate_run)
        except QueueCapacityError as exc:
            raise HTTPException(
                status_code=503,
                detail="分镜规划队列已满，请稍后重试",
                headers={"Retry-After": "5"},
            ) from exc
        return run

@app.post("/agent/runs/{run_id}/confirm", response_model=AgentRun)
async def confirm_agent_run(
    run_id: str,
    payload: AgentConfirmPayload,
    current_user: UserRecord = Depends(get_current_user),
):
    async with agent_submission_lock:
        return await _confirm_agent_run_locked(run_id, payload, current_user)


async def _confirm_agent_run_locked(
    run_id: str,
    payload: AgentConfirmPayload,
    current_user: UserRecord,
):
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if current_user.role != "admin" and run.userId != current_user.id:
        raise HTTPException(status_code=403, detail="You cannot edit this Agent run")
    request_fingerprint = confirmation_fingerprint(payload)
    if run.status != "awaiting_confirmation":
        if run.confirmationFingerprint == request_fingerprint:
            return sync_run_from_shots(run)
        raise HTTPException(status_code=409, detail="当前任务不在分镜确认阶段")
    if payload.candidateId not in {candidate.id for candidate in run.candidates}:
        raise HTTPException(status_code=400, detail="候选剧本不存在")
    if sum(scene.duration for scene in payload.scenes) != run.duration:
        raise HTTPException(status_code=400, detail="分镜总时长必须与目标视频时长一致")

    start = 0
    confirmed_scenes = []
    for index, scene in enumerate(payload.scenes):
        end = start + scene.duration
        confirmed_scenes.append(
            AgentRunScene(
                id=f"{run.id}-scene-{index + 1}",
                number=str(index + 1).zfill(2),
                time=f"{format_time(start)} - {format_time(end)}",
                title=scene.title.strip(),
                prompt=scene.prompt.strip(),
                duration=scene.duration,
            )
        )
        start = end

    credit_cost = calculate_video_credit_cost(run.jimengModel, [scene.duration for scene in payload.scenes])
    generation_tasks = [
        GenerationTask(run_id=run.id, scene_id=scene.id)
        for scene in confirmed_scenes
    ]

    def commit_confirmed_run() -> None:
        nonlocal run
        next_run = run.model_copy(deep=True)
        next_run.selectedCandidateId = payload.candidateId
        next_run.confirmationFingerprint = request_fingerprint
        next_run.scenes = confirmed_scenes
        next_run.estimatedCreditCost = credit_cost
        next_run.creditCost = credit_cost
        next_run.creditChargedAt = time.time()
        next_run.status = "queued"
        next_run.stage = "jimeng_queued"
        next_run.progress = 20
        next_run.error = None
        next_run.updatedAt = time.time()
        confirmed_shots = [
            Shot(
                id=scene.id,
                prompt=scene.prompt,
                duration=scene.duration,
                engine="jimeng",
                status="waiting",
                progress=0,
                caption=f"{scene.title} / {next_run.ratio}",
            )
            for scene in confirmed_scenes
        ]
        try:
            user_data = get_state_store().get_user(user_id=next_run.userId)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="生成任务所属用户不存在") from exc
        billing_user = UserRecord(**user_data)
        transaction = create_credit_transaction(
            billing_user,
            "debit",
            -credit_cost,
            billing_user.creditBalance - credit_cost,
            f"视频生成扣费：{next_run.duration} 秒 / {len(confirmed_scenes)} 段 / {next_run.jimengModel}",
            run_id=next_run.id,
        )
        try:
            get_state_store().apply_credit_change(
                user_id=next_run.userId,
                amount=-credit_cost,
                transaction=jsonable_encoder(transaction),
                run=jsonable_encoder(next_run),
                shots=[
                    {**jsonable_encoder(shot), "runId": next_run.id}
                    for shot in confirmed_shots
                ],
            )
        except InsufficientBalanceError as exc:
            raise HTTPException(
                status_code=402,
                detail=(
                    f"积分不足，本次需要 {credit_cost} 积分，"
                    f"当前余额 {billing_user.creditBalance} 积分"
                ),
            ) from exc
        run = next_run
        for shot in confirmed_shots:
            shots_db[shot.id] = shot
        agent_runs[run.id] = run

    try:
        await generation_scheduler.submit_many(
            generation_tasks,
            before_enqueue=commit_confirmed_run,
        )
    except QueueCapacityError as exc:
        raise HTTPException(
            status_code=503,
            detail="视频生成队列已满，请稍后重试",
            headers={"Retry-After": "10"},
        ) from exc
    return run

@app.get("/agent/runs/{run_id}", response_model=AgentRun)
def get_agent_run(run_id: str, current_user: UserRecord = Depends(get_current_user)):
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if current_user.role != "admin" and run.userId != current_user.id:
        raise HTTPException(status_code=403, detail="You cannot view this Agent run")
    return sync_run_from_shots(run)

@app.get("/health")
def health_check():
    return {"status": "alive", "service": "dreamina-backend"}


def probe_writable_directory(path: Path) -> bool:
    marker = path / f".readiness-{secrets.token_hex(6)}"
    try:
        path.mkdir(parents=True, exist_ok=True)
        with marker.open("xb") as file:
            file.write(b"ready")
            file.flush()
            os.fsync(file.fileno())
        return True
    except OSError:
        logger.exception("Readiness write probe failed for %s", path)
        return False
    finally:
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove readiness probe %s", marker)


@app.get("/health/ready")
def readiness_check():
    scheduler_status = generation_scheduler.snapshot()
    planning_status = planning_scheduler.snapshot()
    database_ready = False
    try:
        get_state_store().database_info()
        database_ready = True
    except Exception:
        logger.exception("Readiness database probe failed")

    settings = load_agent_settings()
    cli_status = cli_public_status()
    checks = {
        "database": database_ready,
        "dataDirectory": probe_writable_directory(DATA_DIR),
        "outputDirectory": probe_writable_directory(OUTPUTS_DIR),
        "planningScheduler": bool(planning_status["started"]),
        "generationScheduler": bool(scheduler_status["started"]),
        "generationCli": settings.jimengMode != "cli" or bool(cli_status["available"]),
    }
    generation_credentials_ready = (
        settings.jimengMode != "cli"
        or (
            bool(cli_status["officialCliAvailable"])
            and bool(cli_status["officialCredentialsConfigured"])
        )
        or bool(cli_status["tokenPoolConfigured"])
    )
    infrastructure_ready = all(checks.values())
    generation_ready = checks["generationCli"] and generation_credentials_ready
    ready = infrastructure_ready and (
        generation_ready or ALLOW_DEGRADED_GENERATION_READINESS
    )
    if ready and not generation_ready:
        readiness_status = "degraded"
    else:
        readiness_status = "ready" if ready else "not_ready"
    payload = {
        "status": readiness_status,
        "checks": checks,
        "capabilities": {
            "generationCredentials": generation_credentials_ready,
            "storyboardMode": "deepseek" if settings.deepseekApiKey else "local",
        },
    }
    return payload if ready else JSONResponse(status_code=503, content=payload)


@app.get("/outputs/{file_path:path}", response_class=FileResponse)
def download_output(file_path: str, expires: int, signature: str):
    try:
        relative_path = normalize_output_relative_path(file_path)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Output file not found") from exc
    if not verify_download_signature(relative_path, expires, signature, AUTH_SECRET):
        raise HTTPException(status_code=403, detail="Output link is invalid or expired")

    output_root = OUTPUTS_DIR.resolve()
    target = (output_root / relative_path).resolve()
    try:
        target.relative_to(output_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Output file not found") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Output file not found")
    return FileResponse(
        target,
        headers={"Cache-Control": f"private, max-age={min(OUTPUT_URL_TTL_SECONDS, 3600)}"},
    )

# --- Cookie Pool CRUD ---

@app.get("/cookies", response_model=List[PublicCookie])
def get_all_cookies(_: UserRecord = Depends(require_admin)):
    return [cookie_to_public(cookie) for cookie in cookie_pool.values()]

@app.post("/cookies", response_model=PublicCookie)
def add_cookie(cookie: Cookie, _: UserRecord = Depends(require_admin)):
    if cookie.id in cookie_pool:
        raise HTTPException(status_code=400, detail="Cookie ID already exists")
    cookie_pool[cookie.id] = cookie
    return cookie_to_public(cookie)

@app.put("/cookies/{cookie_id}", response_model=PublicCookie)
def update_cookie(cookie_id: str, updates: Cookie, _: UserRecord = Depends(require_admin)):
    if cookie_id not in cookie_pool:
        raise HTTPException(status_code=404, detail="Cookie not found")
    cookie_pool[cookie_id] = updates
    return cookie_to_public(updates)

@app.delete("/cookies/{cookie_id}")
def delete_cookie(cookie_id: str, _: UserRecord = Depends(require_admin)):
    if cookie_id not in cookie_pool:
        raise HTTPException(status_code=404, detail="Cookie not found")
    del cookie_pool[cookie_id]
    return {"message": f"Cookie {cookie_id} successfully deleted"}

@app.post("/cookies/{cookie_id}/validate")
async def validate_cookie(cookie_id: str, _: UserRecord = Depends(require_admin)):
    if cookie_id not in cookie_pool:
        raise HTTPException(status_code=404, detail="Cookie not found")
    
    # Simulate validation latency
    await asyncio.sleep(1.0)
    c = cookie_pool[cookie_id]
    c.status = "active"
    c.failCount = 0
    return {"status": "success", "message": f"Cookie {c.alias} verified successfully."}

# --- Storyboard & Task Dispatch ---

@app.get("/shots", response_model=List[Shot])
def get_all_shots(_: UserRecord = Depends(require_admin)):
    return list(shots_db.values())

@app.post("/shots", response_model=Shot)
def upsert_shot(shot: Shot, _: UserRecord = Depends(require_admin)):
    shots_db[shot.id] = shot
    return shot

@app.post("/generate/{shot_id}")
async def queue_generation(
    shot_id: str,
    shot_payload: Optional[Shot] = None,
    _: UserRecord = Depends(require_admin),
):
    """Adds a shot to the asynchronous video generation queue."""
    if not ENABLE_LEGACY_MOCK_WORKER:
        raise HTTPException(status_code=410, detail="Legacy mock generation queue is disabled")

    if shot_payload:
        shots_db[shot_id] = shot_payload
    elif shot_id not in shots_db:
        raise HTTPException(status_code=404, detail="Shot not found in database")

    shot = shots_db[shot_id]
    shot.status = "waiting"
    shot.progress = 0
    shot.error = None
    
    await task_queue.put(shot_id)
    return {"status": "queued", "shot_id": shot_id, "queue_position": task_queue.qsize()}

@app.post("/compile")
async def compile_final_video(params: CompileParams, _: UserRecord = Depends(require_admin)):
    """
    Mock endpoint representing the final ffmpeg mixing process.
    Mixes BGM audio, voice-overs, and stacks the completed video clips.
    """
    logger.info(f"Starting compile task for shots {params.shotIds}")
    
    # Verify all referenced shots exist and are completed
    completed_videos = []
    for s_id in params.shotIds:
        shot = shots_db.get(s_id)
        if shot and shot.status == "completed" and shot.videoUrl:
            completed_videos.append(shot.videoUrl)
            
    if not completed_videos:
        raise HTTPException(
            status_code=400, 
            detail="Must have at least one successfully generated shot to compile."
        )

    # Return the first clip as the compiled result, simulating a successful edit
    result_url = completed_videos[0]
    
    return {
        "status": "success",
        "video_url": result_url,
        "bgm": params.bgm,
        "total_duration": params.totalDuration,
        "message": f"Compilation successful with BGM: {params.bgm}"
    }

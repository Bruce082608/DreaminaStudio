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
from typing import Annotated, Any, Dict, Iterable, List, Literal, Optional
from urllib.parse import quote, unquote, urlsplit
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
import httpx
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

try:
    from .jimeng_cli import (
        JimengCliError,
        JimengCliConcurrencyLimited,
        JimengCliGenerationFailed,
        JimengCliResult,
        JimengCliTaskUpdate,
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
    from .jimeng_account_pool import (
        JimengAccountPoolError,
        JimengAccountPoolService,
        JimengLoginAlreadyRunning,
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
    from .email_service import EmailDeliveryError, send_verification_email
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
        JimengCliConcurrencyLimited,
        JimengCliGenerationFailed,
        JimengCliResult,
        JimengCliTaskUpdate,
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
    from jimeng_account_pool import (
        JimengAccountPoolError,
        JimengAccountPoolService,
        JimengLoginAlreadyRunning,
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
    from email_service import EmailDeliveryError, send_verification_email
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
    externalQueueAhead: Optional[int] = None
    externalQueuePosition: Optional[int] = None
    externalQueueTotal: Optional[int] = None
    externalEstimatedWaitSeconds: Optional[int] = None
    externalQueueUpdatedAt: Optional[float] = None
    externalSubmissionUncertain: bool = False
    externalReconciliationState: Optional[str] = None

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
    emailVerifiedAt: Optional[float] = None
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
    emailVerifiedAt: Optional[float] = None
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
    challengeId: str = Field(min_length=16, max_length=128)
    verificationCode: str = Field(min_length=6, max_length=12)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: Any) -> Any:
        return strip_text(value)

    @field_validator("challengeId", "verificationCode", mode="before")
    @classmethod
    def strip_verification_value(cls, value: Any) -> Any:
        return strip_text(value)


class EmailVerificationRequest(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def strip_email(cls, value: Any) -> Any:
        return strip_text(value)


class EmailVerificationResponse(BaseModel):
    challengeId: str
    expiresIn: int
    retryAfter: int
    message: str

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


class NotificationRecord(BaseModel):
    id: str
    eventKey: str
    recipientUserId: str
    type: str
    severity: str = "info"
    title: str
    message: str
    actionPath: Optional[str] = None
    entityId: Optional[str] = None
    createdAt: float
    readAt: Optional[float] = None


SUBMISSION_PAUSED_MESSAGE = "开发者正在进行网站测试，暂停任务提交功能，请耐心等待或联系客服。"
SUBMISSION_CONTROL_METADATA_KEY = "submission_control_v1"
LONG_MODE_CLOSED_MESSAGE = "长片创作台因稳定性问题暂时关闭，请使用单片创作台。"
LONG_MODE_CONTROL_METADATA_KEY = "long_mode_control_v1"
REGISTRATION_CLOSED_MESSAGE = "新用户注册暂时关闭，请稍后再试或联系客服。"
RECHARGE_CLOSED_MESSAGE = "充值功能暂时关闭，请稍后再试或联系客服。"


class SubmissionControlPublic(BaseModel):
    paused: bool = False
    message: str = SUBMISSION_PAUSED_MESSAGE
    updatedAt: Optional[float] = None
    longModeEnabled: bool = True
    longModeMessage: str = LONG_MODE_CLOSED_MESSAGE
    longModeUpdatedAt: Optional[float] = None
    registrationEnabled: bool = True
    registrationMessage: str = REGISTRATION_CLOSED_MESSAGE
    registrationUpdatedAt: Optional[float] = None
    rechargeEnabled: bool = True
    rechargeMessage: str = RECHARGE_CLOSED_MESSAGE
    rechargeUpdatedAt: Optional[float] = None


class SubmissionControlUpdate(BaseModel):
    paused: Optional[bool] = None
    registrationEnabled: Optional[bool] = None
    rechargeEnabled: Optional[bool] = None

    @model_validator(mode="after")
    def require_control_update(self) -> "SubmissionControlUpdate":
        if (
            self.paused is None
            and self.registrationEnabled is None
            and self.rechargeEnabled is None
        ):
            raise ValueError("至少需要更新一个控制开关")
        return self


class SubmissionControlAdminResult(SubmissionControlPublic):
    notifiedUsers: int = 0


class NotificationSettings(BaseModel):
    qqBotEnabled: bool = False
    qqBotAppId: Optional[str] = Field(default=None, max_length=128)
    qqBotClientSecret: Optional[str] = Field(default=None, max_length=4096)
    qqBotGroupOpenId: Optional[str] = Field(default=None, max_length=512)
    updatedAt: Optional[float] = None

    @field_validator("qqBotAppId", "qqBotClientSecret", "qqBotGroupOpenId", mode="before")
    @classmethod
    def strip_notification_setting_text(cls, value: Any) -> Any:
        return strip_text(value)


class NotificationSettingsUpdate(BaseModel):
    qqBotEnabled: bool = False
    qqBotAppId: Optional[str] = Field(default=None, max_length=128)
    qqBotClientSecret: Optional[str] = Field(default=None, max_length=4096)
    qqBotGroupOpenId: Optional[str] = Field(default=None, max_length=512)

    @field_validator("qqBotAppId", "qqBotClientSecret", "qqBotGroupOpenId", mode="before")
    @classmethod
    def strip_notification_setting_update_text(cls, value: Any) -> Any:
        return strip_text(value)


class NotificationSettingsPublic(BaseModel):
    qqBotEnabled: bool
    qqBotAppId: Optional[str] = None
    qqBotClientSecretSet: bool
    qqBotGroupOpenId: Optional[str] = None
    updatedAt: Optional[float] = None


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


class AdminUserGrantResult(BaseModel):
    user: PublicUser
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
    creationMode: Literal["long", "single"] = "long"
    idea: str = Field(min_length=1, max_length=5000)
    duration: int = Field(default=180, ge=5, le=600)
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

    @model_validator(mode="after")
    def validate_creation_duration(self) -> "AgentCreatePayload":
        if self.creationMode == "long" and self.duration < 15:
            raise ValueError("长片创作的目标时长不能少于 15 秒")
        if self.creationMode == "single" and not 5 <= self.duration <= 15:
            raise ValueError("单片创作时长必须在 5-15 秒之间")
        return self

class AgentOfficialQueueInfo(BaseModel):
    submitId: str
    status: str
    tasksAhead: Optional[int] = None
    position: Optional[int] = None
    total: Optional[int] = None
    estimatedWaitSeconds: Optional[int] = None
    updatedAt: Optional[float] = None


class JimengAccountCreatePayload(BaseModel):
    displayName: str = Field(min_length=1, max_length=80)
    region: Literal["cn", "us", "hk", "jp", "sg"] = "cn"

    @field_validator("displayName", mode="before")
    @classmethod
    def strip_display_name(cls, value: Any) -> Any:
        return strip_text(value)


class JimengAccountEnabledUpdate(BaseModel):
    enabled: bool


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
    officialQueue: Optional[AgentOfficialQueueInfo] = None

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

class AgentQueueInfo(BaseModel):
    phase: str
    status: str
    source: str = "studio"
    position: Optional[int] = None
    total: Optional[int] = None
    tasksAhead: Optional[int] = None
    usersAhead: Optional[int] = None
    usersTotal: Optional[int] = None
    furthestTasksAhead: Optional[int] = None
    runQueued: int = 0
    runActive: int = 0
    runRetrying: int = 0
    concurrency: Optional[int] = None
    estimatedWaitSeconds: Optional[int] = None
    estimatedTaskSeconds: Optional[int] = None
    updatedAt: float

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
    creationMode: Literal["long", "single"] = "long"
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
    queue: Optional[AgentQueueInfo] = None
    officialQueue: Optional[AgentQueueInfo] = None
    upstreamOfficialQueue: Optional[AgentQueueInfo] = None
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
NOTIFICATION_SETTINGS_FILE = DATA_DIR / "notification_settings.json"
TRANSACTIONS_FILE = DATA_DIR / "credit_transactions.json"
UPLOADS_DIR = DATA_DIR / "uploads"
OUTPUTS_DIR = Path(os.getenv("DREAMINA_OUTPUTS_DIR", DATA_DIR / "outputs")).expanduser()
JIMENG_ACCOUNTS_DIR = Path(
    os.getenv("DREAMINA_JIMENG_ACCOUNTS_DIR", DATA_DIR / "jimeng-accounts")
).expanduser()
JIMENG_LOGIN_HEADLESS = parse_bool(
    os.getenv("DREAMINA_JIMENG_LOGIN_HEADLESS"),
    default=IS_PRODUCTION,
)
JIMENG_LOGIN_TIMEOUT_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_JIMENG_LOGIN_TIMEOUT_SECONDS", "300")),
)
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
EMAIL_VERIFICATION_SECRET = os.getenv("DREAMINA_EMAIL_VERIFICATION_SECRET") or f"{AUTH_SECRET}:email-verification"
EMAIL_VERIFICATION_TTL_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_EMAIL_VERIFICATION_TTL_SECONDS", "300")),
)
EMAIL_VERIFICATION_RESEND_SECONDS = max(
    10,
    int(os.getenv("DREAMINA_EMAIL_VERIFICATION_RESEND_SECONDS", "60")),
)
EMAIL_VERIFICATION_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("DREAMINA_EMAIL_VERIFICATION_MAX_ATTEMPTS", "5")),
)
EMAIL_VERIFICATION_RATE_WINDOW_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_EMAIL_VERIFICATION_RATE_WINDOW_SECONDS", "3600")),
)
EMAIL_VERIFICATION_MAX_PER_EMAIL = max(
    1,
    int(os.getenv("DREAMINA_EMAIL_VERIFICATION_MAX_PER_EMAIL", "5")),
)
EMAIL_VERIFICATION_MAX_PER_IP = max(
    1,
    int(os.getenv("DREAMINA_EMAIL_VERIFICATION_MAX_PER_IP", "10")),
)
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
QQ_BOT_TOKEN_URL = "https://bots.qq.com/app/getAppAccessToken"
QQ_BOT_API_BASE = "https://api.sgroup.qq.com"
QQ_NOTIFICATION_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("DREAMINA_QQ_NOTIFICATION_MAX_ATTEMPTS", "10")),
)
_qq_access_token_cache: Dict[str, Any] = {
    "credentialKey": None,
    "accessToken": None,
    "expiresAt": 0.0,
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
PLANNING_ESTIMATED_TASK_SECONDS = max(
    1.0,
    float(os.getenv("DREAMINA_PLANNING_ESTIMATED_TASK_SECONDS", "45")),
)
GENERATION_ESTIMATED_TASK_SECONDS = max(
    1.0,
    float(os.getenv("DREAMINA_GENERATION_ESTIMATED_TASK_SECONDS", "300")),
)
GENERATION_RUN_TIMEOUT_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_GENERATION_RUN_TIMEOUT_SECONDS", "21600")),
)
LATE_RECONCILIATION_INTERVAL_SECONDS = max(
    10,
    int(os.getenv("DREAMINA_LATE_RECONCILIATION_INTERVAL_SECONDS", "60")),
)
LATE_RECONCILIATION_RETENTION_SECONDS = max(
    3600,
    int(os.getenv("DREAMINA_LATE_RECONCILIATION_RETENTION_SECONDS", "604800")),
)
LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS = max(
    10,
    min(int(os.getenv("DREAMINA_LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS", "20")), 120),
)
LATE_RECONCILIATION_BATCH_SIZE = max(
    1,
    min(int(os.getenv("DREAMINA_LATE_RECONCILIATION_BATCH_SIZE", "20")), 100),
)

# ==========================================
# User Auth Helpers
# ==========================================

EMAIL_LOCAL_PATTERN = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$")
PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19 * 1024,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)


def normalize_email_address(value: str) -> str:
    email = value.strip()
    if not email or len(email) > 254 or email.count("@") != 1:
        raise ValueError("Please enter a valid email")
    local_part, domain = email.rsplit("@", 1)
    if (
        not local_part
        or len(local_part) > 64
        or local_part.startswith(".")
        or local_part.endswith(".")
        or ".." in local_part
        or not EMAIL_LOCAL_PATTERN.fullmatch(local_part)
    ):
        raise ValueError("Please enter a valid email")
    try:
        ascii_domain = domain.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError as error:
        raise ValueError("Please enter a valid email") from error
    labels = ascii_domain.split(".")
    if (
        len(labels) < 2
        or any(
            not label
            or len(label) > 63
            or label.startswith("-")
            or label.endswith("-")
            or not re.fullmatch(r"[a-z0-9-]+", label)
            for label in labels
        )
    ):
        raise ValueError("Please enter a valid email")
    normalized = f"{local_part.lower()}@{ascii_domain}"
    if len(normalized) > 254:
        raise ValueError("Please enter a valid email")
    return normalized


def hash_password(password: str, salt: Optional[str] = None) -> str:
    if salt is not None:
        # Retained only for deterministic compatibility with older maintenance tooling.
        iterations = 600000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
        encoded_digest = base64.b64encode(digest).decode("ascii")
        return f"pbkdf2_sha256${iterations}${salt}${encoded_digest}"
    return PASSWORD_HASHER.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    if password_hash.startswith("$argon2"):
        try:
            return PASSWORD_HASHER.verify(password_hash, password)
        except (InvalidHashError, VerificationError, VerifyMismatchError):
            return False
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


def password_hash_needs_rehash(password_hash: str) -> bool:
    if not password_hash.startswith("$argon2"):
        return True
    try:
        return PASSWORD_HASHER.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True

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


def email_verification_digest(*, challenge_id: str, email: str, purpose: str, code: str) -> str:
    value = f"{challenge_id}:{purpose}:{email}:{code}".encode("utf-8")
    return hmac.new(
        EMAIL_VERIFICATION_SECRET.encode("utf-8"),
        value,
        hashlib.sha256,
    ).hexdigest()


def email_verification_request_ip_hash(request: Request) -> str:
    value = f"email-verification-ip:{request_client_ip(request)}".encode("utf-8")
    return hmac.new(
        EMAIL_VERIFICATION_SECRET.encode("utf-8"),
        value,
        hashlib.sha256,
    ).hexdigest()


def assert_public_registration_enabled() -> None:
    if not ALLOW_PUBLIC_REGISTRATION:
        raise HTTPException(status_code=403, detail="Public registration is disabled")
    control = load_submission_control()
    if not control.registrationEnabled:
        raise HTTPException(
            status_code=503,
            detail=control.registrationMessage,
            headers={"Retry-After": "3600"},
        )


def assert_recharge_enabled() -> None:
    control = load_submission_control()
    if not control.rechargeEnabled:
        raise HTTPException(
            status_code=503,
            detail=control.rechargeMessage,
            headers={"Retry-After": "3600"},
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
    assert_public_registration_enabled()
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
    os.chmod(temp_file, 0o600)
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


def user_has_purchased_package(user: UserRecord, package_id: str) -> bool:
    return any(
        transaction.get("packageId") == package_id
        for transaction in get_state_store().list_credit_transactions(
            user_id=user.id,
            transaction_type="recharge",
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
        firstRechargeAvailable=not user_has_purchased_package(
            user,
            billing.FIRST_TRIAL_PACKAGE_ID,
        ),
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
        if package.firstPurchaseOnly and user_has_purchased_package(user, package.id):
            raise HTTPException(status_code=400, detail="首充体验每位用户限购一次")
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
    if package.firstPurchaseOnly and user_has_purchased_package(user, package.id):
        raise HTTPException(status_code=400, detail="首充体验每位用户限购一次")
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
    with store.transaction() as connection:
        persisted = RechargeRequestRecord(**store.create_recharge_request(
            jsonable_encoder(request),
            connection=connection,
        ))
        if persisted.id == request.id:
            create_admin_recharge_notifications(persisted, connection=connection)
        return persisted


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
            rejected_record = RechargeRequestRecord(**rejected)
            create_user_recharge_notification(
                rejected_record,
                approved=False,
                connection=connection,
            )
            return rejected_record

        package = get_recharge_package(request_record.packageId)
        try:
            user_data = store.get_user(user_id=request_record.userId)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="充值用户不存在") from exc
        user = UserRecord(**user_data)
        if package.firstPurchaseOnly and user_has_purchased_package(user, package.id):
            raise HTTPException(status_code=409, detail="首充体验每位用户限购一次")
        transaction = create_credit_transaction(
            user,
            "recharge",
            request_record.credits,
            user.creditBalance + request_record.credits,
            f"管理员确认充值：{request_record.packageLabel} / {request_record.credits} 积分",
            package_id=package.id,
            run_id=f"recharge:{request_record.id}",
            price_cny=request_record.priceCny,
            original_price_cny=request_record.originalPriceCny,
        )
        store.apply_credit_change(
            user_id=user.id,
            amount=request_record.credits,
            transaction=jsonable_encoder(transaction),
            user_updates={
                "rechargeCount": user.rechargeCount + 1,
                "lifetimeRechargeCny": round(user.lifetimeRechargeCny + request_record.priceCny, 2),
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
        approved_record = RechargeRequestRecord(**approved)
        create_user_recharge_notification(
            approved_record,
            approved=True,
            connection=connection,
        )
        return approved_record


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


def grant_user_credits(
    admin: UserRecord,
    user_id: str,
    payload: AdminSelfGrantPayload,
) -> AdminUserGrantResult:
    store = get_state_store()
    with _data_lock:
        try:
            current_admin = UserRecord(**store.get_user(user_id=admin.id))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="管理员账号不存在") from exc
        if current_admin.role != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")

        try:
            target_user = UserRecord(**store.get_user(user_id=user_id))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc

        run_id = (
            f"admin-user-grant:{current_admin.id}:{target_user.id}:"
            f"{payload.idempotencyKey}"
        )
        transaction = create_credit_transaction(
            target_user,
            "admin_grant",
            payload.amount,
            target_user.creditBalance + payload.amount,
            (
                f"管理员加分：{payload.reason}"
                f"（操作人：{current_admin.email}）"
            ),
            run_id=run_id,
        )
        try:
            result = store.apply_credit_change(
                user_id=target_user.id,
                amount=payload.amount,
                transaction=jsonable_encoder(transaction),
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail="该加分请求与已完成操作冲突") from exc

        refreshed_user = UserRecord(**store.get_user(user_id=target_user.id))
        return AdminUserGrantResult(
            user=user_to_public(refreshed_user),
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
            store.upsert_agent_run(agent_run_storage_payload(settled_run), connection=connection)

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

        created_at = time.time()
        users[DEFAULT_ADMIN_EMAIL] = UserRecord(
            id=f"user-{secrets.token_hex(8)}",
            name="Dreamina 管理员",
            email=DEFAULT_ADMIN_EMAIL,
            passwordHash=hash_password(DEFAULT_ADMIN_PASSWORD),
            role="admin",
            status="active",
            creditBalance=FIRST_REGISTER_BONUS_CREDITS,
            createdAt=created_at,
            emailVerifiedAt=created_at,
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


def validate_deepseek_credentials(base_url: str, api_key: str, model: str) -> List[str]:
    try:
        response = httpx.get(
            f"{base_url.rstrip('/')}/models",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
            timeout=20.0,
        )
    except httpx.TimeoutException as exc:
        raise ValueError("DeepSeek API 连接超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise ValueError("无法连接 DeepSeek API，请检查网络与服务地址") from exc

    if response.status_code in {401, 403}:
        raise ValueError("DeepSeek API Key 验证失败，请检查密钥是否正确")
    if response.status_code >= 400:
        raise ValueError(f"DeepSeek API 验证失败，服务返回 HTTP {response.status_code}")
    try:
        model_ids = [
            str(item["id"])
            for item in response.json().get("data", [])
            if isinstance(item, dict) and item.get("id")
        ]
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("DeepSeek API 返回了无法识别的模型列表") from exc
    if not model_ids:
        raise ValueError("DeepSeek API 未返回可用模型")
    if model not in model_ids:
        raise ValueError(f"DeepSeek 模型 {model} 当前不可用，可用模型：{'、'.join(model_ids)}")
    return model_ids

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

    environment_key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    if environment_key:
        settings.deepseekApiKey = environment_key
    try:
        settings.deepseekBaseUrl = validate_deepseek_base_url(settings.deepseekBaseUrl)
    except ValueError:
        logger.error("Rejected unsafe DeepSeek API base URL from persisted settings")
        settings.deepseekBaseUrl = "https://api.deepseek.com"
    return settings

def save_agent_settings(settings: AgentSettings) -> None:
    payload = jsonable_encoder(settings)
    atomic_write_json(SETTINGS_FILE, payload)


def load_notification_settings() -> NotificationSettings:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    settings = NotificationSettings()
    if NOTIFICATION_SETTINGS_FILE.exists():
        try:
            with NOTIFICATION_SETTINGS_FILE.open("r", encoding="utf-8-sig") as file:
                settings = NotificationSettings(**json.load(file))
        except (OSError, json.JSONDecodeError, TypeError, ValidationError) as error:
            quarantine_corrupt_json(NOTIFICATION_SETTINGS_FILE, error)

    environment_values = {
        "qqBotAppId": (os.getenv("DREAMINA_QQ_BOT_APP_ID") or "").strip(),
        "qqBotClientSecret": (os.getenv("DREAMINA_QQ_BOT_CLIENT_SECRET") or "").strip(),
        "qqBotGroupOpenId": (os.getenv("DREAMINA_QQ_BOT_GROUP_OPEN_ID") or "").strip(),
    }
    for field_name, value in environment_values.items():
        if value:
            setattr(settings, field_name, value)
    enabled_value = os.getenv("DREAMINA_QQ_BOT_ENABLED")
    if enabled_value is not None and enabled_value.strip():
        settings.qqBotEnabled = parse_bool(enabled_value, default=settings.qqBotEnabled)
    return settings


def save_notification_settings(settings: NotificationSettings) -> None:
    atomic_write_json(NOTIFICATION_SETTINGS_FILE, jsonable_encoder(settings))


def notification_settings_public(settings: NotificationSettings) -> NotificationSettingsPublic:
    return NotificationSettingsPublic(
        qqBotEnabled=settings.qqBotEnabled,
        qqBotAppId=settings.qqBotAppId,
        qqBotClientSecretSet=bool(settings.qqBotClientSecret),
        qqBotGroupOpenId=settings.qqBotGroupOpenId,
        updatedAt=settings.updatedAt,
    )


def notification_id_for(event_key: str) -> str:
    digest = hashlib.sha256(event_key.encode("utf-8")).hexdigest()[:24]
    return f"notification-{digest}"


def load_submission_control(*, connection: Any = None) -> SubmissionControlPublic:
    stored = get_state_store().get_metadata(
        SUBMISSION_CONTROL_METADATA_KEY,
        connection=connection,
    )
    try:
        control = SubmissionControlPublic(**stored) if stored else SubmissionControlPublic()
    except ValidationError:
        logger.exception("Invalid submission control metadata; using the safe default")
        control = SubmissionControlPublic()

    long_mode_stored = get_state_store().get_metadata(
        LONG_MODE_CONTROL_METADATA_KEY,
        connection=connection,
    )
    if not long_mode_stored:
        return control
    long_mode_enabled = long_mode_stored.get("enabled")
    return control.model_copy(
        update={
            "longModeEnabled": (
                long_mode_enabled
                if isinstance(long_mode_enabled, bool)
                else control.longModeEnabled
            ),
            "longModeMessage": (
                str(long_mode_stored.get("message") or "").strip()
                or control.longModeMessage
            ),
            "longModeUpdatedAt": long_mode_stored.get("updatedAt"),
        }
    )


def assert_task_submission_allowed(
    current_user: UserRecord,
    *,
    creation_mode: Optional[str] = None,
) -> None:
    control = load_submission_control()
    if creation_mode == "long" and not control.longModeEnabled:
        raise HTTPException(
            status_code=503,
            detail=control.longModeMessage,
            headers={"Retry-After": "3600"},
        )
    if current_user.role == "admin":
        return
    if control.paused:
        raise HTTPException(
            status_code=503,
            detail=control.message,
            headers={"Retry-After": "300"},
        )


def mask_notification_email(email: str) -> str:
    local, separator, domain = email.partition("@")
    if not separator:
        return "***"
    prefix = local[:2] if len(local) > 2 else local[:1]
    return f"{prefix}***@{domain}"


def create_admin_recharge_notifications(
    request_record: RechargeRequestRecord,
    *,
    connection: Any,
) -> None:
    store = get_state_store()
    admin_users = [
        user for user in store.list_users(status="active", limit=500)
        if user.get("role") == "admin"
    ]
    for admin_user in admin_users:
        event_key = f"recharge:{request_record.id}:pending:admin:{admin_user['id']}"
        store.create_notification(
            {
                "id": notification_id_for(event_key),
                "eventKey": event_key,
                "recipientUserId": admin_user["id"],
                "type": "recharge_pending",
                "severity": "urgent",
                "title": "新的充值申请待审核",
                "message": (
                    f"{mask_notification_email(request_record.userEmail)} 申请"
                    f"{request_record.packageLabel}，{request_record.credits} 积分 / "
                    f"{request_record.priceCny:g} 元。"
                ),
                "actionPath": "#/admin",
                "entityId": request_record.id,
                "createdAt": request_record.createdAt,
            },
            connection=connection,
        )

    qq_event_key = f"recharge:{request_record.id}:pending:qq_group"
    store.enqueue_notification_delivery(
        {
            "id": f"delivery-{hashlib.sha256(qq_event_key.encode('utf-8')).hexdigest()[:24]}",
            "eventKey": qq_event_key,
            "channel": "qq_group",
            "payload": {
                "content": (
                    "【Dreamina Studio 充值提醒】\n"
                    f"用户：{mask_notification_email(request_record.userEmail)}\n"
                    f"套餐：{request_record.packageLabel}\n"
                    f"积分：{request_record.credits}\n"
                    f"金额：{request_record.priceCny:g} 元\n"
                    f"申请号：{request_record.id[-12:]}\n"
                    "请登录管理后台完成审核。"
                )
            },
            "createdAt": request_record.createdAt,
            "nextAttemptAt": request_record.createdAt,
        },
        connection=connection,
    )


def create_user_recharge_notification(
    request_record: RechargeRequestRecord,
    *,
    approved: bool,
    connection: Any,
) -> None:
    outcome = "approved" if approved else "rejected"
    event_key = f"recharge:{request_record.id}:{outcome}:user:{request_record.userId}"
    title = "充值积分已到账" if approved else "充值申请未通过"
    message = (
        f"{request_record.packageLabel}已到账，已增加 {request_record.credits} 积分。"
        if approved
        else f"{request_record.packageLabel}申请未通过。{request_record.adminNote or ''}".strip()
    )
    get_state_store().create_notification(
        {
            "id": notification_id_for(event_key),
            "eventKey": event_key,
            "recipientUserId": request_record.userId,
            "type": f"recharge_{outcome}",
            "severity": "success" if approved else "warning",
            "title": title,
            "message": message,
            "actionPath": "#/credits",
            "entityId": request_record.id,
            "createdAt": request_record.handledAt or time.time(),
        },
        connection=connection,
    )


def validate_qq_notification_settings(settings: NotificationSettings) -> None:
    if not settings.qqBotEnabled:
        return
    if not settings.qqBotAppId:
        raise ValueError("请填写 QQ 机器人 AppID")
    if not settings.qqBotClientSecret:
        raise ValueError("请填写 QQ 机器人 ClientSecret")
    if not settings.qqBotGroupOpenId:
        raise ValueError("请填写接收通知的 QQ 群 OpenID")


async def get_qq_bot_access_token(
    settings: NotificationSettings,
    *,
    force_refresh: bool = False,
) -> str:
    validate_qq_notification_settings(settings)
    credential_key = hashlib.sha256(
        f"{settings.qqBotAppId}:{settings.qqBotClientSecret}".encode("utf-8")
    ).hexdigest()
    if (
        not force_refresh
        and _qq_access_token_cache["credentialKey"] == credential_key
        and _qq_access_token_cache["accessToken"]
        and float(_qq_access_token_cache["expiresAt"] or 0) > time.time() + 60
    ):
        return str(_qq_access_token_cache["accessToken"])

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                QQ_BOT_TOKEN_URL,
                json={
                    "appId": settings.qqBotAppId,
                    "clientSecret": settings.qqBotClientSecret,
                },
                headers={"Content-Type": "application/json"},
            )
    except httpx.TimeoutException as exc:
        raise RuntimeError("QQ 机器人鉴权超时") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("无法连接 QQ 机器人鉴权服务") from exc

    if response.status_code >= 400:
        raise RuntimeError(f"QQ 机器人鉴权失败，HTTP {response.status_code}")
    try:
        payload = response.json()
        access_token = str(payload.get("access_token") or "").strip()
        expires_in = max(int(payload.get("expires_in") or 0), 1)
    except (ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError("QQ 机器人鉴权返回格式无效") from exc
    if not access_token:
        error_message = str(payload.get("message") or payload.get("msg") or "未返回 AccessToken")
        raise RuntimeError(f"QQ 机器人鉴权失败：{error_message}")
    _qq_access_token_cache.update(
        {
            "credentialKey": credential_key,
            "accessToken": access_token,
            "expiresAt": time.time() + expires_in,
        }
    )
    return access_token


async def send_qq_group_message(
    content: str,
    *,
    settings: Optional[NotificationSettings] = None,
) -> Dict[str, Any]:
    active_settings = settings or load_notification_settings()
    validate_qq_notification_settings(active_settings)
    normalized_content = str(content or "").strip()
    if not normalized_content:
        raise ValueError("QQ 通知内容不能为空")
    access_token = await get_qq_bot_access_token(active_settings)
    group_open_id = quote(str(active_settings.qqBotGroupOpenId), safe="")
    endpoint = f"{QQ_BOT_API_BASE}/v2/groups/{group_open_id}/messages"

    async def post_message(token: str) -> httpx.Response:
        async with httpx.AsyncClient(timeout=15.0) as client:
            return await client.post(
                endpoint,
                headers={
                    "Authorization": f"QQBot {token}",
                    "Content-Type": "application/json",
                },
                json={"content": normalized_content[:1800], "msg_type": 0},
            )

    try:
        response = await post_message(access_token)
        if response.status_code in {401, 403}:
            access_token = await get_qq_bot_access_token(active_settings, force_refresh=True)
            response = await post_message(access_token)
    except httpx.TimeoutException as exc:
        raise RuntimeError("QQ 群通知发送超时") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("无法连接 QQ 群消息服务") from exc

    if response.status_code >= 400:
        try:
            error_payload = response.json()
            detail = error_payload.get("message") or error_payload.get("msg") or response.text
        except (ValueError, TypeError, AttributeError):
            detail = response.text
        raise RuntimeError(f"QQ 群通知发送失败，HTTP {response.status_code}：{str(detail)[:240]}")
    try:
        result = response.json()
    except ValueError:
        result = {"status": "sent"}
    return result if isinstance(result, dict) else {"status": "sent"}


async def process_qq_notification_deliveries() -> int:
    settings = load_notification_settings()
    if not settings.qqBotEnabled:
        return 0
    try:
        validate_qq_notification_settings(settings)
    except ValueError as exc:
        logger.warning("QQ notification delivery is enabled but incomplete: %s", exc)
        return 0
    processed = 0
    store = get_state_store()
    for delivery in store.list_due_notification_deliveries(channel="qq_group", limit=20):
        attempts = int(delivery["attempts"] or 0) + 1
        try:
            await send_qq_group_message(
                str(delivery["payload"].get("content") or ""),
                settings=settings,
            )
        except Exception as exc:
            retry_delay = min(10 * (3 ** max(attempts - 1, 0)), 3600)
            next_attempt = time.time() + retry_delay
            exhausted = attempts >= QQ_NOTIFICATION_MAX_ATTEMPTS
            store.update_notification_delivery(
                delivery["id"],
                status="exhausted" if exhausted else "failed",
                attempts=attempts,
                next_attempt_at=next_attempt,
                last_error=str(exc)[:500],
            )
            if exhausted:
                logger.error(
                    "QQ notification %s exhausted after %s attempt(s): %s",
                    delivery["id"],
                    attempts,
                    exc,
                )
            else:
                logger.warning(
                    "QQ notification %s failed; retrying in %s seconds: %s",
                    delivery["id"],
                    retry_delay,
                    exc,
                )
        else:
            store.update_notification_delivery(
                delivery["id"],
                status="sent",
                attempts=attempts,
                sent_at=time.time(),
            )
        processed += 1
    return processed


async def qq_notification_delivery_worker() -> None:
    while True:
        try:
            await process_qq_notification_deliveries()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("QQ notification delivery worker failed")
        await asyncio.sleep(2)


def agent_run_storage_payload(run: AgentRun) -> dict[str, Any]:
    return jsonable_encoder(
        run,
        exclude={"queue", "officialQueue", "upstreamOfficialQueue"},
    )


def persist_agent_run(run: AgentRun) -> bool:
    store = get_state_store()
    try:
        store.get_user(user_id=run.userId)
    except RecordNotFoundError:
        logger.warning("Skipping persistence for run %s because user %s is missing", run.id, run.userId)
        return False
    store.upsert_agent_run(agent_run_storage_payload(run))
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


def release_stale_generation_leases() -> int:
    released = get_state_store().release_stale_jimeng_account_leases()
    if released:
        logger.warning(
            "Released %s stale Jimeng account lease(s): %s",
            len(released),
            ", ".join(
                f"{lease['runId']}/{lease['sceneId']}"
                for lease in released
            ),
        )
    return len(released)


def recover_late_downloaded_runs() -> int:
    recovered = 0
    video_extensions = {".mp4", ".mov", ".mkv", ".webm"}
    for run in agent_runs.values():
        if run.status not in {"failed", "reconciling"} or not run.scenes:
            continue
        scene_recoveries: List[tuple[Shot, Path]] = []
        recoverable = True
        for scene in run.scenes:
            shot = shots_db.get(scene.id)
            if not shot:
                recoverable = False
                break
            if shot.status == "completed" and shot.videoUrl:
                continue
            scene_dir = OUTPUTS_DIR / run.id / scene.id
            candidates = sorted(
                path
                for path in scene_dir.glob("**/*")
                if path.is_file() and path.suffix.lower() in video_extensions
            ) if scene_dir.is_dir() else []
            if not candidates:
                recoverable = False
                break
            scene_recoveries.append((shot, candidates[0]))
        if not recoverable:
            continue
        for shot, video_path in scene_recoveries:
            shot.status = "completed"
            shot.progress = 100
            shot.videoUrl = local_path_to_output_url(video_path)
            shot.error = None
            shot.externalStatus = "success"
            shot.externalReconciliationState = "completed"
        run.status = "assembling"
        run.stage = "assembling"
        run.progress = 96
        run.error = None
        run.updatedAt = time.time()
        sync_run_from_shots(run)
        persist_runtime_state(run)
        recovered += 1
        logger.warning(
            "Recovered late downloaded output for previously failed run %s; existing refund remains intact.",
            run.id,
        )
    return recovered


async def resume_persistent_tasks() -> None:
    planning_tasks: List[GenerationTask] = []
    generation_tasks: List[GenerationTask] = []
    assembly_runs: List[AgentRun] = []
    for run in agent_runs.values():
        if (
            run.status in {"queued", "generating"}
            and run.scenes
            and generation_run_remaining_seconds(run) <= 0
        ):
            expire_generation_run(run)
            continue
        if run.status in {"queued", "planning"} and not run.scenes:
            run.status = "queued"
            run.stage = "queued"
            planning_tasks.append(
                GenerationTask(run_id=run.id, scene_id="storyboard", owner_id=run.userId)
            )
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
            generation_tasks.append(
                GenerationTask(run_id=run.id, scene_id=scene.id, owner_id=run.userId)
            )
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


def format_storyboard_timestamp(seconds: int) -> str:
    minutes = seconds // 60
    remaining_seconds = seconds % 60
    return f"{minutes:02d}:{remaining_seconds:02d}"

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


def resolve_reference_mentions(prompt: str, slots: List[Dict[str, Any]]) -> str:
    """Translate user-facing @names into the image slots expected by Jimeng."""
    updated = prompt
    for item in sorted(slots, key=lambda entry: len(str(entry["label"])), reverse=True):
        label = str(item["label"]).strip()
        slot = str(item["slot"])
        if not label:
            continue
        pattern = re.compile(rf"@{re.escape(label)}(?![\w])")
        updated = pattern.sub(lambda _match: f"{label}{slot}", updated)
    return updated


def attach_reference_slots_to_known_labels(prompt: str, slots: List[Dict[str, Any]]) -> str:
    updated = resolve_reference_mentions(prompt, slots)
    for item in sorted(slots, key=lambda entry: len(entry["label"]), reverse=True):
        label = re.escape(str(item["label"]))
        slot = re.escape(str(item["slot"]))
        pattern = re.compile(rf"(?<![\w@])({label})(?!{slot})(?!@image_file_\d)(?![\w])")
        updated = pattern.sub(rf"\1{item['slot']}", updated)
    return updated


def build_storyboard_reference_rule(payload: AgentCreatePayload) -> str:
    slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    if not slots:
        return (
            "没有参考图片。人物只能通过姓名、年龄段、发型、面部特征、体态和动作习惯保持一致，"
            "严禁描述任何衣物、服装、鞋帽或配饰。"
        )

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


def build_storyboard_cast(payload: AgentCreatePayload) -> str:
    slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    if not slots:
        return "未提供参考图角色；请从【剧本描述】中识别出场角色，不要擅自增加无关核心角色。"
    return "\n".join(
        f"{item['index']}（{item['label']}，对应 {item['slot']}）"
        for item in slots
    )


def build_storyboard_timing_plan(scene_durations: List[int]) -> str:
    lines = []
    start = 0
    for index, duration in enumerate(scene_durations, start=1):
        end = start + duration
        lines.append(
            f"- 分镜 {index}：整片绝对时间 {format_storyboard_timestamp(start)}-"
            f"{format_storyboard_timestamp(end)}；段内相对时间 00:00-00:{duration:02d}；"
            f"时长 {duration} 秒"
        )
        start = end
    return "\n".join(lines)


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
    direction = f"{payload.style}分镜，强调动作、对话、运镜与音频同步"
    reference_slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    idea_with_references = resolve_reference_mentions(payload.idea, reference_slots)
    cast = "、".join(item["label"] for item in reference_slots) or "根据剧本描述确定的角色"
    scenes = []
    start = 0
    for scene_index, scene_duration in enumerate(get_scene_durations(payload)):
        end = start + scene_duration
        reference_note = (
            f"每次出现人物姓名或称呼时紧接对应图片槽位：{format_reference_slot_pairs(reference_slots)}。"
            if reference_slots
            else "通过姓名、面部、发型、体态和动作习惯保持人物一致。"
        )
        scenes.append(
            AgentRunScene(
                id=f"{run_id}-c1-scene-{scene_index + 1}",
                number=str(scene_index + 1).zfill(2),
                time=f"{format_time(start)} - {format_time(end)}",
                title=titles[scene_index % len(titles)],
                duration=scene_duration,
                prompt=(
                    f"分镜 {scene_index + 1} 时长：{format_storyboard_timestamp(start)}-"
                    f"{format_storyboard_timestamp(end)}（{titles[scene_index % len(titles)]}）\n"
                    "【独立生成基础设定】\n"
                    f"人物：{cast}\n"
                    f"场景：根据剧本内容建立独立完整的{payload.style}场景，画幅{payload.ratio}；"
                    "跟随人物动作或对话灵活运镜，严禁描述任何衣物、服装、鞋帽或配饰。\n"
                    f"前情上下文：承接完整故事进度，同时保证本段无需读取其他分镜也能独立生成。{reference_note}\n"
                    f"【{scene_duration} 秒画面与音频同步内容】\n"
                    f"[00:00-00:{scene_duration:02d}]\n"
                    f"画面：围绕用户剧本「{idea_with_references}」推进本段动作、对话和镜头变化。\n"
                    "音频：只允许人物说话声音和与动作同步的现场音效；不要出现字幕，不要生成背景音乐。"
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
    reference_slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    idea_with_references = resolve_reference_mentions(payload.idea, reference_slots)
    reference_rule = build_storyboard_reference_rule(payload)
    cast = build_storyboard_cast(payload)
    scene_count = len(scene_durations)
    timing_plan = build_storyboard_timing_plan(scene_durations)
    reference_role_count = len(reference_slots)
    role_count = str(reference_role_count) if reference_role_count else "由剧本描述自动识别"
    return f"""【基础设定】
我将使用 AI 视频生成工具制作一个总长 {payload.duration} 秒的分段长视频，请你按照要求生成详细的提示词剧本，并可适当补充细节（人物对话、人物动作等，但必须包含我说的内容）。

【本次创作台参数】
视频模型：{payload.jimengModel}
总时长：{payload.duration} 秒
目标分镜段长：{payload.segmentDuration} 秒
实际分镜数量：{scene_count} 段
各段实际时长：{scene_durations} 秒
视觉风格：{payload.style}
画幅：{payload.ratio}
参考角色数量：{role_count}

【画面分镜风格】
严格使用用户在创作台选择的“{payload.style}”分镜风格，画幅为 {payload.ratio}，不得擅自替换成其他风格。
不要对人物进行任何衣物、服装、鞋帽或配饰上的描述。
每一段分镜目标时长为 {payload.segmentDuration} 秒，每一段之间必须独立描述；本次共 {scene_count} 段，各段实际时长依次为：{scene_durations} 秒。
在剧本中跟随角色的动作或对话灵活描述运镜和切镜头。不要出现任何字幕，不要生成背景音乐，只允许出现现场音效和人物说话声音。
视频生成模型无法看到上一段提示词，因此每段都必须重新写清人物、场景、人物位置、动作起点、光线、情绪、前情上下文和运镜。

{reference_rule}

【出场角色】
{cast}

【剧本描述】
{idea_with_references}

【分镜时间表】
{timing_plan}

【分镜结果模板】
每个 scenes[i].prompt 必须严格按照下面的纯文本结构填写，不得省略任何标题：

分镜 N 时长：绝对开始时间-绝对结束时间（本段标题）
【独立生成基础设定】
人物：写明本段所有出场人物及开场时的位置、姿态和关系；不得描述服装
场景：写明环境、人物空间关系、光线、画幅和本段完整运镜方案
前情上下文：写明承接上一段的剧情状态；第一段写明“故事开篇”
【本段实际秒数 秒画面与音频同步内容】
[00:00-00:XX]
画面：写明该时间区间内可执行的人物动作、表情、对话状态、镜头景别和切换
音频（角色名，情绪或语气）：人物台词
音频：与画面动作同步的现场音效

要求：
1. 每段使用 2-4 个连续时间区间，区间必须从 00:00 开始并无缝覆盖本段全部时长，不得重叠或留空。
2. 分镜标题中的时间使用整条视频的绝对时间；分镜内部时间从 00:00 重新开始。
3. 人物台词、动作和音效必须在时间上能够真实完成，不要在短时间内堆叠过多内容。
4. 每段 prompt 必须可脱离其他分镜单独提交给视频生成模型。
5. 必须包含用户在【剧本描述】中提出的内容，只能补充细节，不能篡改核心剧情。
6. 禁止服装描述、字幕、旁白字幕、画面文字、背景音乐；音频只能是人物说话和现场音效。
7. 如有参考图片，prompt 中每次出现角色姓名或称呼时，都必须紧接同一个 @image_file_N。

只输出 JSON，不要输出 Markdown 或解释。JSON 格式：
{{"title":"分镜剧本标题","summary":"一句话说明本方案特点","scenes":[{{"title":"分镜标题","prompt":"严格按照上方模板生成的完整独立分镜文本"}}]}}
scenes 必须严格输出 {scene_count} 段，并与各段实际时长一一对应。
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
        "你是专业的 AI 视频分镜编剧。你只负责写详细、可编辑、可独立提交给视频生成模型的分镜剧本。"
        "视频模型、总时长、分镜段长、分镜数量、视觉风格、画幅和角色都必须服从用户本次创作台参数，禁止写死。"
        "必须严格同步画面、人物对话、现场音效和运镜；禁止服装描述、字幕与背景音乐。"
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
                "temperature": 0.7,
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

def sync_run_from_shots(run: AgentRun, *, persist: bool = True) -> AgentRun:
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
            scene.officialQueue = (
                AgentOfficialQueueInfo(
                    submitId=shot.externalTaskId,
                    status=shot.externalStatus or "querying",
                    tasksAhead=shot.externalQueueAhead,
                    position=shot.externalQueuePosition,
                    total=shot.externalQueueTotal,
                    estimatedWaitSeconds=shot.externalEstimatedWaitSeconds,
                    updatedAt=shot.externalQueueUpdatedAt,
                )
                if shot.externalTaskId
                else None
            )
        synced_scenes.append(scene)

    run.scenes = synced_scenes
    if run.status in {"queued", "generating", "reconciling", "assembling", "completed", "failed"}:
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
                failure_reason = next(
                    (scene.error for scene in failed_scenes if scene.error),
                    "即梦官方未返回详细失败原因",
                )
                run.error = (
                    f"{len(failed_scenes)} 个分镜生成失败，"
                    f"已成功 {len(completed_scenes)} 个分镜。失败原因：{failure_reason}"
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
    if persist:
        run.updatedAt = time.time()
        agent_runs[run.id] = run
        persist_runtime_state(run)
    return run

def backend_status_to_agent_status(status: str) -> str:
    return {
        "idle": "queued",
        "waiting": "queued",
        "generating": "generating",
        "reconciling": "reconciling",
        "completed": "completed",
        "failed": "failed",
    }.get(status, status)

async def process_agent_run(run_id: str) -> None:
    run = agent_runs.get(run_id)
    if not run:
        return

    payload = AgentCreatePayload(
        creationMode=run.creationMode,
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
    estimated_task_seconds=PLANNING_ESTIMATED_TASK_SECONDS,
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
    if isinstance(exc, JimengCliConcurrencyLimited):
        return True
    if isinstance(exc, JimengCliTaskPending):
        return True
    if isinstance(exc, JimengCliSubmissionUncertain):
        return False
    if isinstance(exc, JimengCliGenerationFailed):
        return (
            exc.retry_with_new_submission
            or getattr(exc, "retry_with_same_submission", False)
        )
    if not isinstance(exc, (JimengCliError, TimeoutError, httpx.TimeoutException, httpx.NetworkError)):
        return False
    message = str(exc).lower()
    retryable_markers = (
        "429",
        "rate limit",
        "too many",
        "exceedconcurrencylimit",
        "ret=1310",
        "concurrency",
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
    if run.status != "failed":
        return
    released_leases = get_state_store().release_jimeng_account_leases_for_run(run.id)
    if released_leases:
        logger.info(
            "Released %s Jimeng account lease(s) for terminal run %s.",
            released_leases,
            run.id,
        )
    if (
        run.stage == "manual_reconciliation"
        or not run.creditChargedAt
        or run.creditRefundedAt
        or run.creditCost <= 0
    ):
        return
    settle_run_refund(
        run,
        run.creditCost,
        f"最终视频未交付自动全额退回：{run.id}",
    )


def generation_run_remaining_seconds(run: AgentRun, *, now: Optional[float] = None) -> float:
    started_at = run.creditChargedAt or run.createdAt
    elapsed = (time.time() if now is None else now) - started_at
    return max(float(GENERATION_RUN_TIMEOUT_SECONDS) - elapsed, 0.0)


LATE_RECONCILIATION_TERMINAL_STATES = {"completed", "failed", "expired"}


def is_timeout_failure(run: AgentRun, shot: Shot) -> bool:
    message = f"{run.error or ''} {shot.error or ''}"
    return "视频生成超过" in message and "分钟" in message


def should_reconcile_late_shot(run: AgentRun, shot: Shot) -> bool:
    if not shot.externalTaskId or shot.status == "completed":
        return False
    state = (shot.externalReconciliationState or "").strip().lower()
    if state in LATE_RECONCILIATION_TERMINAL_STATES:
        return False
    return state == "pending" or (not state and is_timeout_failure(run, shot))


def expire_generation_run(run: AgentRun, *, now: Optional[float] = None) -> bool:
    if run.status in {"completed", "failed", "reconciling"}:
        return False
    expired_at = time.time() if now is None else now
    timeout_minutes = max(1, round(GENERATION_RUN_TIMEOUT_SECONDS / 60))
    reason = f"视频生成超过 {timeout_minutes} 分钟，任务已自动终止"
    incomplete_shots = [
        shot
        for scene in run.scenes
        if (shot := shots_db.get(scene.id)) and shot.status not in {"completed", "failed"}
    ]
    if not incomplete_shots:
        return False
    can_reconcile = bool(incomplete_shots) and all(
        shot.externalTaskId and not shot.externalSubmissionUncertain
        for shot in incomplete_shots
    )
    changed = bool(incomplete_shots)
    for scene in run.scenes:
        shot = shots_db.get(scene.id)
        if not shot or shot.status in {"completed", "failed"}:
            continue
        if can_reconcile:
            shot.status = "reconciling"
            shot.progress = max(shot.progress, 5)
            shot.error = None
            shot.externalReconciliationState = "pending"
        else:
            shot.status = "failed"
            shot.progress = 0
            shot.error = reason
            shot.externalStatus = "failed"
            shot.externalQueueAhead = None
            shot.externalQueuePosition = None
            shot.externalQueueTotal = None
            shot.externalEstimatedWaitSeconds = None
        shot.externalQueueUpdatedAt = expired_at

    run.status = "failed"
    run.stage = "failed"
    run.progress = 95
    run.error = reason
    run.updatedAt = expired_at
    sync_run_from_shots(run, persist=False)
    run.status = "failed"
    run.stage = "failed"
    run.progress = 95
    run.error = reason
    run.updatedAt = expired_at
    persist_runtime_state(run)
    maybe_refund_failed_run(run)
    if can_reconcile:
        run.status = "reconciling"
        run.stage = "late_reconciliation"
        run.progress = 95
        run.error = (
            f"视频生成超过 {timeout_minutes} 分钟，积分已自动退回；"
            "即梦官方任务仍在后台处理中，成功后将自动恢复结果"
        )
        run.updatedAt = expired_at
        sync_run_from_shots(run)
    if changed:
        logger.warning(
            "Generation run %s exceeded %s seconds (late_reconciliation=%s).",
            run.id,
            GENERATION_RUN_TIMEOUT_SECONDS,
            can_reconcile,
        )
    return changed


def estimate_official_queue_wait_seconds(
    *,
    previous_position: Optional[int],
    previous_updated_at: Optional[float],
    current_position: Optional[int],
    current_updated_at: float,
) -> Optional[int]:
    if (
        previous_position is None
        or previous_updated_at is None
        or current_position is None
        or current_position >= previous_position
    ):
        return None
    elapsed_seconds = current_updated_at - previous_updated_at
    if elapsed_seconds < 1:
        return None
    tasks_per_second = (previous_position - current_position) / elapsed_seconds
    if tasks_per_second <= 0:
        return None
    return max(0, int(round(current_position / tasks_per_second)))


def apply_dreamina_result_to_shot(
    shot: Shot,
    result: JimengCliResult,
    scene_output_dir: Path,
) -> None:
    if result.submit_id:
        shot.externalTaskId = result.submit_id
    shot.externalStatus = "success"
    shot.externalReconciliationState = "completed"
    shot.externalQueueAhead = None
    shot.externalQueuePosition = None
    shot.externalQueueTotal = None
    shot.externalEstimatedWaitSeconds = None
    shot.externalQueueUpdatedAt = time.time()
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
    shot.error = None


def late_reconciliation_candidates(*, now: Optional[float] = None) -> List[tuple[AgentRun, Shot]]:
    checked_at = time.time() if now is None else now
    candidates: List[tuple[AgentRun, Shot]] = []
    for run in agent_runs.values():
        if run.status not in {"failed", "reconciling"} or not run.scenes:
            continue
        run_candidates: List[Shot] = []
        fully_recoverable = True
        for scene in run.scenes:
            shot = shots_db.get(scene.id)
            if not shot:
                fully_recoverable = False
                break
            if shot.status == "completed" and shot.videoUrl:
                continue
            if should_reconcile_late_shot(run, shot):
                run_candidates.append(shot)
                continue
            fully_recoverable = False
            break
        if not fully_recoverable or not run_candidates:
            continue
        reconciliation_started_at = run.creditRefundedAt or run.updatedAt or run.createdAt
        if checked_at - reconciliation_started_at > LATE_RECONCILIATION_RETENTION_SECONDS:
            for shot in run_candidates:
                shot.status = "failed"
                shot.externalReconciliationState = "expired"
                shot.externalStatus = "failed"
                shot.error = "即梦官方任务超过后台回收期限，未能取得生成结果"
            run.status = "failed"
            run.stage = "failed"
            run.error = "即梦官方任务超过后台回收期限，未能取得生成结果"
            run.updatedAt = checked_at
            sync_run_from_shots(run)
            continue
        candidates.extend((run, shot) for shot in run_candidates)
        if len(candidates) >= LATE_RECONCILIATION_BATCH_SIZE:
            break
    return candidates[:LATE_RECONCILIATION_BATCH_SIZE]


def late_reconciliation_account(shot: Shot) -> Optional[GenerationAccount]:
    accounts = jimeng_account_pool.runtime_accounts()
    if shot.accountId:
        matched = next((account for account in accounts if account.id == shot.accountId), None)
        if matched:
            return matched
    return accounts[0] if len(accounts) == 1 else None


def fail_late_reconciliation_run(
    run: AgentRun,
    failed_shot: Shot,
    reason: str,
    *,
    reconciliation_state: str,
) -> None:
    for scene in run.scenes:
        shot = shots_db.get(scene.id)
        if not shot or shot.status == "completed":
            continue
        shot.status = "failed"
        shot.progress = 0
        shot.externalQueueAhead = None
        shot.externalQueuePosition = None
        shot.externalQueueTotal = None
        shot.externalEstimatedWaitSeconds = None
        shot.externalQueueUpdatedAt = time.time()
        if shot.id == failed_shot.id:
            shot.externalStatus = "failed"
            shot.externalReconciliationState = reconciliation_state
            shot.error = reason
        else:
            shot.externalReconciliationState = "expired"
            shot.error = "同一任务的其他分镜未能回收，已停止后台追踪"
    run.status = "failed"
    run.stage = "failed"
    run.error = reason
    run.updatedAt = time.time()
    sync_run_from_shots(run)


async def reconcile_late_official_results() -> int:
    recovered = 0
    for run, shot in late_reconciliation_candidates():
        account = late_reconciliation_account(shot)
        if not account:
            logger.warning(
                "Late reconciliation for scene %s is waiting for its original account %s.",
                shot.id,
                shot.accountId,
            )
            continue
        shot.status = "reconciling"
        shot.error = None
        shot.externalReconciliationState = "pending"
        run.status = "reconciling"
        run.stage = "late_reconciliation"
        run.error = "积分已退回；正在后台回收即梦官方生成结果"
        run.updatedAt = time.time()
        persist_runtime_state(run)

        def record_late_update(update: JimengCliTaskUpdate) -> None:
            updated_at = time.time()
            shot.externalTaskId = update.submit_id
            shot.externalStatus = update.status
            if update.queue_info:
                shot.externalQueueAhead = update.queue_info.tasks_ahead
                shot.externalQueuePosition = update.queue_info.position
                shot.externalQueueTotal = update.queue_info.total
                shot.externalEstimatedWaitSeconds = update.queue_info.estimated_wait_seconds
            shot.externalQueueUpdatedAt = updated_at
            persist_shot(shot, run.id)
            run.updatedAt = updated_at
            persist_agent_run(run)

        scene_output_dir = OUTPUTS_DIR / run.id / shot.id
        try:
            result = await resume_dreamina_video(
                submit_id=shot.externalTaskId or "",
                output_dir=scene_output_dir,
                public_root=OUTPUTS_DIR,
                public_url_prefix="/api/outputs",
                command_override=account.command,
                env_overrides=account.env,
                on_update=record_late_update,
                timeout_seconds=LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
            )
        except JimengCliTaskPending:
            persist_runtime_state(run)
            continue
        except JimengCliGenerationFailed as exc:
            fail_late_reconciliation_run(
                run,
                shot,
                str(exc),
                reconciliation_state="failed",
            )
            logger.warning("Late reconciliation failed for scene %s: %s", shot.id, exc)
            continue
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Late reconciliation query failed for scene %s; will retry: %s", shot.id, exc)
            persist_runtime_state(run)
            continue

        apply_dreamina_result_to_shot(shot, result, scene_output_dir)
        if all(
            (current := shots_db.get(scene.id))
            and current.status == "completed"
            and current.videoUrl
            for scene in run.scenes
        ):
            run.status = "assembling"
            run.stage = "assembling"
            run.error = None
            run.updatedAt = time.time()
        sync_run_from_shots(run)
        await maybe_compile_run(run)
        recovered += 1
        logger.warning(
            "Recovered late official result for run %s scene %s; existing refund remains intact.",
            run.id,
            shot.id,
        )
    return recovered


async def late_result_reconciliation_worker() -> None:
    while True:
        try:
            await reconcile_late_official_results()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Late official result reconciliation pass failed")
        await asyncio.sleep(LATE_RECONCILIATION_INTERVAL_SECONDS)


async def _execute_generation_task(task: GenerationTask, account: GenerationAccount) -> None:
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        raise RuntimeError(f"Generation task state is missing: {task.run_id}/{task.scene_id}")
    if shot.status in {"completed", "failed"}:
        return

    scene = next((item for item in run.scenes if item.id == task.scene_id), None)
    if not scene:
        raise RuntimeError(f"Scene is missing from Agent run: {task.scene_id}")

    remaining_run_seconds = generation_run_remaining_seconds(run)
    if remaining_run_seconds <= 0:
        expire_generation_run(run)
        return
    # Keep the scheduler slot and account lease attached to the submitted
    # official task for the full run deadline. This prevents a long Dreamina
    # queue from making the account look idle and accepting another task.
    command_timeout_seconds = max(1, int(remaining_run_seconds))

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

        def record_external_update(update: JimengCliTaskUpdate) -> None:
            queue_updated_at = time.time()
            shot.externalTaskId = update.submit_id
            shot.externalStatus = update.status
            shot.externalSubmissionUncertain = False
            if update.queue_info:
                observed_estimate = estimate_official_queue_wait_seconds(
                    previous_position=shot.externalQueuePosition,
                    previous_updated_at=shot.externalQueueUpdatedAt,
                    current_position=update.queue_info.position,
                    current_updated_at=queue_updated_at,
                )
                shot.externalQueueAhead = update.queue_info.tasks_ahead
                shot.externalQueuePosition = update.queue_info.position
                shot.externalQueueTotal = update.queue_info.total
                shot.externalEstimatedWaitSeconds = (
                    update.queue_info.estimated_wait_seconds
                    if update.queue_info.estimated_wait_seconds is not None
                    else observed_estimate
                    if observed_estimate is not None
                    else shot.externalEstimatedWaitSeconds
                )
            shot.externalQueueUpdatedAt = queue_updated_at
            persist_shot(shot, run.id)
            if update.status in {"pending", "processing", "querying", "running", "queued", "queueing"}:
                run.status = "generating"
                run.stage = "jimeng_waiting_external"
                run.updatedAt = time.time()
                persist_agent_run(run)

        if shot.externalTaskId:
            result = await resume_dreamina_video(
                submit_id=shot.externalTaskId,
                output_dir=scene_output_dir,
                public_root=OUTPUTS_DIR,
                public_url_prefix="/api/outputs",
                command_override=account.command,
                env_overrides=account.env,
                on_update=record_external_update,
                timeout_seconds=command_timeout_seconds,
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
                on_update=record_external_update,
                timeout_seconds=command_timeout_seconds,
            )
        apply_dreamina_result_to_shot(shot, result, scene_output_dir)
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


async def execute_generation_task(task: GenerationTask, account: GenerationAccount) -> None:
    """Execute one scene under a persistent per-account lease.

    The in-process scheduler already dedicates slots to accounts.  The SQLite
    lease additionally prevents a second backend process from using the same
    account concurrently and expires automatically after a crashed worker.
    """
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        raise RuntimeError(f"Generation task state is missing: {task.run_id}/{task.scene_id}")
    if run.status in {"completed", "failed"} or shot.status in {"completed", "failed"}:
        if run.status in {"completed", "failed"}:
            get_state_store().release_jimeng_account_leases_for_run(run.id)
        return
    # Check the six-hour delivery deadline before trying to acquire an account
    # lease. Otherwise an occupied account can cause an expired task to be
    # requeued forever without reaching _execute_generation_task's timeout
    # guard or refund path.
    if generation_run_remaining_seconds(run) <= 0:
        expire_generation_run(run)
        return

    try:
        account_record = get_state_store().get_jimeng_account(account.id)
    except RecordNotFoundError:
        await _execute_generation_task(task, account)
        return

    lease_id = f"jimeng-lease-{secrets.token_hex(12)}"
    lease = get_state_store().acquire_jimeng_account_lease(
        lease_id=lease_id,
        account_id=account.id,
        run_id=task.run_id,
        scene_id=task.scene_id,
        max_concurrency=int(account_record.get("maxConcurrency") or account.max_concurrency),
        ttl_seconds=max(GENERATION_RUN_TIMEOUT_SECONDS + 300, 900),
    )
    if lease is None:
        raise JimengCliConcurrencyLimited("该即梦账号已由另一个执行进程占用")
    active_lease_id = str(lease["id"])
    get_state_store().update_jimeng_account(
        account.id,
        {"lastUsedAt": time.time(), "lastError": None},
    )
    try:
        await _execute_generation_task(task, account)
    finally:
        get_state_store().release_jimeng_account_lease(active_lease_id)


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
    if isinstance(exc, JimengCliConcurrencyLimited):
        shot.status = "waiting"
        shot.progress = 0
        shot.attempts = task.attempt
        shot.accountId = account.id
        shot.externalTaskId = None
        shot.externalStatus = None
        shot.externalQueueAhead = None
        shot.externalQueuePosition = None
        shot.externalQueueTotal = None
        shot.externalEstimatedWaitSeconds = None
        shot.externalQueueUpdatedAt = None
        shot.externalSubmissionUncertain = False
        shot.error = None
        sync_run_from_shots(run)
        run.status = "queued"
        run.stage = "jimeng_queued"
        run.error = None
        run.updatedAt = time.time()
        persist_runtime_state(run)
        logger.info(
            "Jimeng account %s reached its upstream concurrency limit; scene %s returned to the studio queue.",
            account.id,
            task.scene_id,
        )
        return
    if isinstance(exc, JimengCliTaskPending):
        if generation_run_remaining_seconds(run) <= 0:
            expire_generation_run(run)
            return
        shot.status = "waiting"
        shot.progress = max(shot.progress, 5)
        shot.attempts = task.attempt
        shot.accountId = account.id
        shot.externalTaskId = exc.submit_id
        shot.externalStatus = exc.status
        if exc.queue_info:
            shot.externalQueueAhead = exc.queue_info.tasks_ahead
            shot.externalQueuePosition = exc.queue_info.position
            shot.externalQueueTotal = exc.queue_info.total
            shot.externalEstimatedWaitSeconds = exc.queue_info.estimated_wait_seconds
        shot.externalQueueUpdatedAt = time.time()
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
        if isinstance(exc, JimengCliGenerationFailed):
            retry_with_replacement = exc.retry_with_new_submission or (
                getattr(exc, "retry_with_same_submission", False)
                and task.attempt >= 2
            )
            if retry_with_replacement:
                shot.externalTaskId = None
                shot.externalStatus = "retrying"
                shot.externalQueueAhead = None
                shot.externalQueuePosition = None
                shot.externalQueueTotal = None
                shot.externalEstimatedWaitSeconds = None
                shot.externalQueueUpdatedAt = time.time()
                shot.externalSubmissionUncertain = False
            elif getattr(exc, "retry_with_same_submission", False):
                shot.externalStatus = "verifying_failure"
                shot.externalQueueUpdatedAt = time.time()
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


configured_generation_accounts = load_generation_accounts()
jimeng_account_pool = JimengAccountPoolService(
    store_factory=get_state_store,
    accounts_dir=JIMENG_ACCOUNTS_DIR,
    configured_accounts=configured_generation_accounts,
    login_headless=JIMENG_LOGIN_HEADLESS,
    login_timeout_seconds=JIMENG_LOGIN_TIMEOUT_SECONDS,
)


def is_generation_account_available(account: GenerationAccount) -> bool:
    return jimeng_account_pool.is_available(
        account.id,
        allow_mock=load_agent_settings().jimengMode == "mock",
    )


generation_scheduler = GenerationScheduler(
    accounts=configured_generation_accounts,
    executor=execute_generation_task,
    failure_handler=handle_generation_failure,
    retry_predicate=is_retryable_generation_error,
    max_pending=GENERATION_MAX_PENDING,
    max_attempts=GENERATION_MAX_ATTEMPTS,
    retry_base_seconds=GENERATION_RETRY_BASE_SECONDS,
    estimated_task_seconds=GENERATION_ESTIMATED_TASK_SECONDS,
    availability_predicate=is_generation_account_available,
)


OFFICIAL_QUEUE_TERMINAL_STATUSES = {
    "success",
    "done",
    "completed",
    "fail",
    "failed",
    "error",
}


def live_official_queues(run: AgentRun) -> List[AgentOfficialQueueInfo]:
    if run.status in {"completed", "failed"}:
        return []
    return [
        scene.officialQueue
        for scene in run.scenes
        if scene.officialQueue
        and scene.officialQueue.status not in OFFICIAL_QUEUE_TERMINAL_STATUSES
    ]


def summarize_official_queues(
    queues: Iterable[AgentOfficialQueueInfo],
    *,
    phase: str = "jimeng_official",
    source: str = "jimeng_cli",
) -> Optional[AgentQueueInfo]:
    official_queues = list(queues)
    if not official_queues:
        return None

    ahead_values = [
        queue.tasksAhead for queue in official_queues if queue.tasksAhead is not None
    ]
    position_values = [
        queue.position for queue in official_queues if queue.position is not None
    ]
    total_values = [queue.total for queue in official_queues if queue.total is not None]
    eta_values = [
        queue.estimatedWaitSeconds
        for queue in official_queues
        if queue.estimatedWaitSeconds is not None
    ]
    updated_values = [queue.updatedAt for queue in official_queues if queue.updatedAt]
    queued_count = sum(
        1
        for queue in official_queues
        if (
            (queue.tasksAhead is not None and queue.tasksAhead > 0)
            or queue.status in {"queued", "queueing", "pending", "querying"}
        )
    )
    return AgentQueueInfo(
        phase=phase,
        source=source,
        status="queued" if queued_count else "processing",
        position=min(position_values) if position_values else None,
        total=max(total_values) if total_values else None,
        tasksAhead=min(ahead_values) if ahead_values else None,
        furthestTasksAhead=max(ahead_values) if ahead_values else None,
        runQueued=queued_count,
        runActive=len(official_queues) - queued_count,
        concurrency=None,
        estimatedWaitSeconds=max(eta_values) if eta_values else None,
        estimatedTaskSeconds=None,
        updatedAt=max(updated_values) if updated_values else time.time(),
    )


def agent_run_with_queue_info(run: AgentRun) -> AgentRun:
    synced_run = sync_run_from_shots(run.model_copy(deep=True), persist=False)
    official_queue_info = summarize_official_queues(
        live_official_queues(synced_run)
    )

    details = planning_scheduler.queue_details(synced_run.id)
    phase = "storyboard_planning"
    if details is None:
        details = generation_scheduler.queue_details(synced_run.id)
        phase = "video_generation"

    queue_info = None
    if details is not None:
        if details["runActive"] > 0:
            queue_status = "processing"
        elif details["runQueued"] > 0:
            queue_status = "queued"
        else:
            queue_status = "retrying"
        queue_info = AgentQueueInfo(
            phase=phase,
            status=queue_status,
            **details,
        )

    upstream_official_queue_info = None
    if (
        phase == "video_generation"
        and details is not None
        and details["runQueued"] > 0
        and official_queue_info is None
    ):
        upstream_queues: List[AgentOfficialQueueInfo] = []
        for active_run_id in generation_scheduler.active_run_ids():
            if active_run_id == synced_run.id:
                continue
            active_run = agent_runs.get(active_run_id)
            if not active_run:
                continue
            synced_active_run = sync_run_from_shots(
                active_run.model_copy(deep=True),
                persist=False,
            )
            upstream_queues.extend(live_official_queues(synced_active_run))
        upstream_official_queue_info = summarize_official_queues(
            upstream_queues,
            phase="jimeng_official_upstream",
            source="jimeng_cli_upstream",
        )

    return synced_run.model_copy(
        update={
            "queue": queue_info or official_queue_info,
            "officialQueue": official_queue_info,
            "upstreamOfficialQueue": upstream_official_queue_info,
        }
    )

@app.on_event("startup")
async def startup_event():
    ensure_default_admin()
    restore_persistent_state()
    release_stale_generation_leases()
    recover_late_downloaded_runs()
    managed_accounts = await jimeng_account_pool.initialize()
    for account in managed_accounts:
        generation_scheduler.register_account(account)
    await planning_scheduler.start()
    await generation_scheduler.start()
    await resume_persistent_tasks()
    active_workers.append(asyncio.create_task(
        late_result_reconciliation_worker(),
        name="late-result-reconciliation",
    ))
    active_workers.append(asyncio.create_task(
        qq_notification_delivery_worker(),
        name="qq-notification-delivery",
    ))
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
    await jimeng_account_pool.stop()
    for w in active_workers:
        w.cancel()
    await asyncio.gather(*active_workers, return_exceptions=True)

# ==========================================
# REST API Routes
# ==========================================

@app.get("/submission-control", response_model=SubmissionControlPublic)
def get_submission_control():
    return load_submission_control()


@app.post("/auth/register/code", response_model=EmailVerificationResponse)
def request_registration_verification_code(payload: EmailVerificationRequest, request: Request):
    assert_public_registration_enabled()
    try:
        email = normalize_email_address(payload.email)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    now = time.time()
    purpose = "register"
    challenge_id = f"verify-{secrets.token_urlsafe(24)}"
    verification_code = f"{secrets.randbelow(1_000_000):06d}"
    request_ip_hash = email_verification_request_ip_hash(request)
    store = get_state_store()
    already_registered = False

    with store.transaction() as connection:
        latest = store.latest_email_verification_challenge(
            email=email,
            purpose=purpose,
            connection=connection,
        )
        if latest is not None:
            retry_after = int(
                max(
                    0,
                    EMAIL_VERIFICATION_RESEND_SECONDS - (now - float(latest["lastSentAt"])),
                )
            )
            if retry_after > 0:
                raise HTTPException(
                    status_code=429,
                    detail="请稍后再获取验证码",
                    headers={"Retry-After": str(retry_after)},
                )

        window_start = now - EMAIL_VERIFICATION_RATE_WINDOW_SECONDS
        email_count = store.count_email_verification_challenges(
            created_after=window_start,
            email=email,
            purpose=purpose,
            connection=connection,
        )
        ip_count = store.count_email_verification_challenges(
            created_after=window_start,
            request_ip_hash=request_ip_hash,
            purpose=purpose,
            connection=connection,
        )
        if email_count >= EMAIL_VERIFICATION_MAX_PER_EMAIL or ip_count >= EMAIL_VERIFICATION_MAX_PER_IP:
            raise HTTPException(
                status_code=429,
                detail="验证码发送过于频繁，请稍后再试",
                headers={"Retry-After": str(EMAIL_VERIFICATION_RATE_WINDOW_SECONDS)},
            )

        try:
            store.get_user(email=email, connection=connection)
            already_registered = True
        except RecordNotFoundError:
            already_registered = False

        store.create_email_verification_challenge(
            {
                "id": challenge_id,
                "email": email,
                "purpose": purpose,
                "codeDigest": email_verification_digest(
                    challenge_id=challenge_id,
                    email=email,
                    purpose=purpose,
                    code=verification_code,
                ),
                "expiresAt": now + EMAIL_VERIFICATION_TTL_SECONDS,
                "maxAttempts": EMAIL_VERIFICATION_MAX_ATTEMPTS,
                "createdAt": now,
                "lastSentAt": now,
                "requestIpHash": request_ip_hash,
            },
            connection=connection,
        )

    if not already_registered:
        try:
            delivery_receipt = send_verification_email(
                recipient=email,
                code=verification_code,
                expires_minutes=max(1, EMAIL_VERIFICATION_TTL_SECONDS // 60),
                purpose=purpose,
                production=IS_PRODUCTION,
            )
            if delivery_receipt is not None:
                store.record_email_verification_delivery(
                    challenge_id,
                    provider=delivery_receipt.provider,
                    message_id=delivery_receipt.message_id,
                    request_id=delivery_receipt.request_id,
                )
                logger.info(
                    "Verification email accepted provider=%s challenge_id=%s "
                    "message_id=%s request_id=%s",
                    delivery_receipt.provider,
                    challenge_id,
                    delivery_receipt.message_id or "none",
                    delivery_receipt.request_id or "none",
                )
        except EmailDeliveryError as error:
            store.invalidate_email_verification_challenge(challenge_id)
            raise HTTPException(
                status_code=503,
                detail="验证码邮件暂时无法发送，请稍后再试",
            ) from error

    return EmailVerificationResponse(
        challengeId=challenge_id,
        expiresIn=EMAIL_VERIFICATION_TTL_SECONDS,
        retryAfter=EMAIL_VERIFICATION_RESEND_SECONDS,
        message="如果该邮箱可用于注册，验证码已发送",
    )


@app.post("/auth/register", response_model=AuthResponse)
def register_user(payload: RegisterPayload, request: Request):
    assert_registration_allowed(request)
    try:
        email = normalize_email_address(payload.email)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    name = payload.name.strip()
    verification_code = payload.verificationCode.strip()

    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Name must be at least 2 characters")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if not re.fullmatch(r"\d{6}", verification_code):
        raise HTTPException(status_code=400, detail="验证码无效或已过期")

    now = time.time()
    purpose = "register"
    registration_error: Optional[str] = None
    user: Optional[UserRecord] = None
    with _data_lock:
        store = get_state_store()
        with store.transaction() as connection:
            challenge = store.get_email_verification_challenge(
                payload.challengeId,
                email=email,
                purpose=purpose,
                connection=connection,
            )
            if (
                challenge is None
                or challenge["consumedAt"] is not None
                or float(challenge["expiresAt"]) <= now
                or int(challenge["attemptCount"]) >= int(challenge["maxAttempts"])
            ):
                registration_error = "验证码无效或已过期"
            else:
                presented_digest = email_verification_digest(
                    challenge_id=payload.challengeId,
                    email=email,
                    purpose=purpose,
                    code=verification_code,
                )
                if not secrets.compare_digest(presented_digest, str(challenge["codeDigest"])):
                    store.record_email_verification_attempt(
                        payload.challengeId,
                        connection=connection,
                    )
                    registration_error = "验证码无效或已过期"
                else:
                    try:
                        store.get_user(email=email, connection=connection)
                        registration_error = "该邮箱已注册，请直接登录"
                    except RecordNotFoundError:
                        user = UserRecord(
                            id=f"user-{secrets.token_hex(8)}",
                            name=name,
                            email=email,
                            passwordHash=hash_password(payload.password),
                            role="user",
                            status="active",
                            creditBalance=FIRST_REGISTER_BONUS_CREDITS,
                            createdAt=now,
                            emailVerifiedAt=now,
                            lastLoginAt=now,
                            loginCount=1,
                        )
                        bonus_transaction = create_credit_transaction(
                            user,
                            "bonus",
                            FIRST_REGISTER_BONUS_CREDITS,
                            user.creditBalance,
                            "首次注册赠送积分",
                            run_id=f"registration:{user.id}",
                        )
                        store.record_email_verification_attempt(
                            payload.challengeId,
                            consumed_at=now,
                            connection=connection,
                        )
                        store.upsert_user(jsonable_encoder(user), connection=connection)
                        store.append_credit_transaction(
                            jsonable_encoder(bonus_transaction),
                            connection=connection,
                        )

    if registration_error is not None or user is None:
        raise HTTPException(status_code=400, detail=registration_error or "注册失败")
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

        if password_hash_needs_rehash(user.passwordHash):
            user.passwordHash = hash_password(payload.password)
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
    assert_recharge_enabled()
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


@app.get("/notifications", response_model=List[NotificationRecord])
def get_my_notifications(
    unread_only: bool = False,
    limit: int = 50,
    current_user: UserRecord = Depends(get_current_user),
):
    return [
        NotificationRecord(**item)
        for item in get_state_store().list_notifications(
            recipient_user_id=current_user.id,
            unread_only=unread_only,
            limit=min(max(int(limit), 1), 200),
        )
    ]


@app.post("/notifications/read-all")
def read_all_notifications(current_user: UserRecord = Depends(get_current_user)):
    count = get_state_store().mark_all_notifications_read(recipient_user_id=current_user.id)
    return {"updated": count}


@app.post("/notifications/{notification_id}/read", response_model=NotificationRecord)
def read_notification(
    notification_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    try:
        notification = get_state_store().mark_notification_read(
            notification_id,
            recipient_user_id=current_user.id,
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="通知不存在") from exc
    return NotificationRecord(**notification)


@app.get("/notifications/stream")
async def stream_notifications(
    request: Request,
    after: float = 0,
    current_user: UserRecord = Depends(get_current_user),
):
    async def event_stream():
        cursor = max(float(after), 0.0)
        heartbeat_at = time.monotonic()
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            notifications = get_state_store().list_notifications(
                recipient_user_id=current_user.id,
                after_created_at=cursor,
                limit=100,
            )
            for notification in reversed(notifications):
                cursor = max(cursor, float(notification["createdAt"]))
                payload = json.dumps(
                    jsonable_encoder(NotificationRecord(**notification)),
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                yield f"event: notification\ndata: {payload}\n\n"
                heartbeat_at = time.monotonic()
            if time.monotonic() - heartbeat_at >= 15:
                yield ": heartbeat\n\n"
                heartbeat_at = time.monotonic()
            await asyncio.sleep(1)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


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


@app.post("/admin/users/{user_id}/credits", response_model=AdminUserGrantResult)
def create_admin_user_grant(
    user_id: str,
    payload: AdminSelfGrantPayload,
    admin: UserRecord = Depends(require_admin),
):
    return grant_user_credits(admin, user_id, payload)


@app.get("/admin/agent/runs", response_model=List[AgentRun])
def get_admin_agent_runs(
    status: Optional[str] = None,
    user_id: Optional[str] = None,
    limit: int = 500,
    _: UserRecord = Depends(require_admin),
):
    allowed_statuses = {
        "queued",
        "planning",
        "awaiting_confirmation",
        "generating",
        "assembling",
        "completed",
        "failed",
    }
    if status and status not in allowed_statuses:
        raise HTTPException(status_code=400, detail="不支持的任务状态")
    bounded_limit = min(max(int(limit), 1), 1000)
    persisted_runs = get_state_store().list_agent_runs(
        user_id=user_id,
        statuses=[status] if status else None,
        limit=bounded_limit,
        order_by_created=True,
    )
    results: List[AgentRun] = []
    for payload in persisted_runs:
        run = agent_runs.get(payload["id"]) or load_agent_run_from_store(payload["id"])
        if run:
            results.append(agent_run_with_queue_info(run))
    return results


@app.get("/admin/submission-control", response_model=SubmissionControlAdminResult)
def get_admin_submission_control(_: UserRecord = Depends(require_admin)):
    return SubmissionControlAdminResult(**load_submission_control().model_dump())


@app.put("/admin/submission-control", response_model=SubmissionControlAdminResult)
async def update_submission_control(
    payload: SubmissionControlUpdate,
    admin: UserRecord = Depends(require_admin),
):
    notified_users = 0
    async with agent_submission_lock:
        store = get_state_store()
        with store.transaction() as connection:
            current = load_submission_control(connection=connection)
            next_paused = current.paused if payload.paused is None else payload.paused
            next_registration_enabled = (
                current.registrationEnabled
                if payload.registrationEnabled is None
                else payload.registrationEnabled
            )
            next_recharge_enabled = (
                current.rechargeEnabled
                if payload.rechargeEnabled is None
                else payload.rechargeEnabled
            )
            if (
                current.paused == next_paused
                and current.registrationEnabled == next_registration_enabled
                and current.rechargeEnabled == next_recharge_enabled
            ):
                return SubmissionControlAdminResult(
                    **current.model_dump(),
                    notifiedUsers=0,
                )

            updated_at = time.time()
            next_control = SubmissionControlPublic(
                paused=next_paused,
                message=SUBMISSION_PAUSED_MESSAGE,
                updatedAt=(
                    updated_at
                    if current.paused != next_paused
                    else current.updatedAt
                ),
                longModeEnabled=current.longModeEnabled,
                longModeMessage=current.longModeMessage,
                longModeUpdatedAt=current.longModeUpdatedAt,
                registrationEnabled=next_registration_enabled,
                registrationMessage=REGISTRATION_CLOSED_MESSAGE,
                registrationUpdatedAt=(
                    updated_at
                    if current.registrationEnabled != next_registration_enabled
                    else current.registrationUpdatedAt
                ),
                rechargeEnabled=next_recharge_enabled,
                rechargeMessage=RECHARGE_CLOSED_MESSAGE,
                rechargeUpdatedAt=(
                    updated_at
                    if current.rechargeEnabled != next_recharge_enabled
                    else current.rechargeUpdatedAt
                ),
            )
            store.set_metadata(
                SUBMISSION_CONTROL_METADATA_KEY,
                {
                    **next_control.model_dump(),
                    "updatedBy": admin.id,
                },
                connection=connection,
            )
            if current.paused != next_paused and next_paused:
                pause_event = int(updated_at * 1000)
                recipients = [
                    user
                    for user in store.list_users(status="active", connection=connection)
                    if user.get("role") != "admin"
                ]
                for user in recipients:
                    event_key = f"submission-control:paused:{pause_event}:{user['id']}"
                    store.create_notification(
                        {
                            "id": notification_id_for(event_key),
                            "eventKey": event_key,
                            "recipientUserId": user["id"],
                            "type": "submission_paused",
                            "severity": "warning",
                            "title": "任务提交功能暂时关闭",
                            "message": SUBMISSION_PAUSED_MESSAGE,
                            "actionPath": "#/create",
                            "entityId": "submission-control",
                            "createdAt": updated_at,
                        },
                        connection=connection,
                    )
                notified_users = len(recipients)

    return SubmissionControlAdminResult(
        **next_control.model_dump(),
        notifiedUsers=notified_users,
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


@app.get("/admin/notification-config", response_model=NotificationSettingsPublic)
def get_notification_config(_: UserRecord = Depends(require_admin)):
    return notification_settings_public(load_notification_settings())


@app.put("/admin/notification-config", response_model=NotificationSettingsPublic)
async def update_notification_config(
    payload: NotificationSettingsUpdate,
    _: UserRecord = Depends(require_admin),
):
    current = load_notification_settings()
    settings = NotificationSettings(
        qqBotEnabled=payload.qqBotEnabled,
        qqBotAppId=payload.qqBotAppId or current.qqBotAppId,
        qqBotClientSecret=payload.qqBotClientSecret or current.qqBotClientSecret,
        qqBotGroupOpenId=payload.qqBotGroupOpenId or current.qqBotGroupOpenId,
        updatedAt=time.time(),
    )
    try:
        validate_qq_notification_settings(settings)
        if settings.qqBotEnabled:
            await get_qq_bot_access_token(settings, force_refresh=True)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    save_notification_settings(settings)
    return notification_settings_public(settings)


@app.post("/admin/notification-config/qq/test")
async def test_qq_notification_config(_: UserRecord = Depends(require_admin)):
    settings = load_notification_settings()
    try:
        result = await send_qq_group_message(
            "【Dreamina Studio 测试通知】\nQQ 群充值提醒配置成功。",
            settings=settings,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "sent", "messageId": result.get("id")}

@app.get("/admin/agent/config", response_model=AgentSettingsPublic)
def get_agent_config(_: UserRecord = Depends(require_admin)):
    return agent_settings_to_public(load_agent_settings())

@app.put("/admin/agent/config", response_model=AgentSettingsPublic)
def update_agent_config(payload: AgentSettingsUpdate, _: UserRecord = Depends(require_admin)):
    current = load_agent_settings()
    next_key = payload.deepseekApiKey.strip() if payload.deepseekApiKey else current.deepseekApiKey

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

    deepseek_model = payload.deepseekModel.strip() or "deepseek-v4-flash"
    if next_key:
        try:
            validate_deepseek_credentials(deepseek_base_url, next_key, deepseek_model)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = AgentSettings(
        deepseekBaseUrl=deepseek_base_url,
        deepseekModel=deepseek_model,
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
        "activeCookies": scheduler_status.get("availableAccountCount", scheduler_status["accountCount"]),
        "busyCookies": len([
            account for account in scheduler_status["accounts"]
            if account["active"] > 0 and account.get("available", True)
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


@app.get("/admin/jimeng/accounts")
def get_jimeng_accounts(_: UserRecord = Depends(require_admin)):
    return jimeng_account_pool.snapshot(generation_scheduler.snapshot())


@app.post("/admin/jimeng/accounts", status_code=201)
async def create_jimeng_account(
    payload: JimengAccountCreatePayload,
    current_user: UserRecord = Depends(require_admin),
):
    try:
        record = jimeng_account_pool.create_account(
            display_name=payload.displayName,
            region=payload.region,
            actor=current_user.email,
        )
        generation_scheduler.register_account(jimeng_account_pool.runtime_account(record))
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(generation_scheduler.snapshot())


@app.post("/admin/jimeng/accounts/{account_id}/login", status_code=202)
async def login_jimeng_account(
    account_id: str,
    current_user: UserRecord = Depends(require_admin),
):
    try:
        await jimeng_account_pool.start_login(account_id, actor=current_user.email)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengLoginAlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(generation_scheduler.snapshot())


@app.post("/admin/jimeng/accounts/{account_id}/login/restart", status_code=202)
async def restart_jimeng_account_login(
    account_id: str,
    current_user: UserRecord = Depends(require_admin),
):
    try:
        await jimeng_account_pool.start_login(
            account_id,
            actor=current_user.email,
            restart=True,
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(generation_scheduler.snapshot())


@app.post("/admin/jimeng/accounts/{account_id}/health")
async def check_jimeng_account_health(
    account_id: str,
    current_user: UserRecord = Depends(require_admin),
):
    try:
        await jimeng_account_pool.refresh_account(account_id, actor=current_user.email)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(generation_scheduler.snapshot())


@app.put("/admin/jimeng/accounts/{account_id}/enabled")
async def update_jimeng_account_enabled(
    account_id: str,
    payload: JimengAccountEnabledUpdate,
    current_user: UserRecord = Depends(require_admin),
):
    try:
        jimeng_account_pool.set_enabled(
            account_id,
            enabled=payload.enabled,
            actor=current_user.email,
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(generation_scheduler.snapshot())


@app.get("/admin/jimeng/accounts/{account_id}/login-qr", response_class=FileResponse)
def get_jimeng_account_login_qr(
    account_id: str,
    _: UserRecord = Depends(require_admin),
):
    try:
        qr_path = jimeng_account_pool.login_qr_path(account_id)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if qr_path is None:
        raise HTTPException(status_code=404, detail="登录二维码尚未生成")
    return FileResponse(
        path=str(qr_path),
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )

@app.post("/agent/uploads", response_model=AgentUploadResponse)
async def upload_agent_reference(
    image: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
):
    allowed_types = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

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
    extension = allowed_types.get(detected_type or "")
    if not extension:
        raise HTTPException(
            status_code=400,
            detail="参考图片内容不是有效的 JPG、PNG 或 WebP 文件",
        )
    declared_type = (image.content_type or "").split(";", 1)[0].strip().lower()
    normalized_declared_type = {
        "image/jpg": "image/jpeg",
        "image/pjpeg": "image/jpeg",
        "image/x-png": "image/png",
    }.get(declared_type, declared_type)
    if normalized_declared_type != detected_type:
        logger.info(
            "Normalized reference upload content type from %s to %s.",
            declared_type or "unspecified",
            detected_type,
        )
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
    compatible_suffixes = {
        "image/jpeg": {".jpg", ".jpeg"},
        "image/png": {".png"},
        "image/webp": {".webp"},
    }[detected_type]
    if Path(safe_name).suffix.lower() not in compatible_suffixes:
        safe_stem = Path(safe_name).stem.strip()[: 255 - len(extension)] or "reference"
        safe_name = f"{safe_stem}{extension}"
    reference = UploadedReference(
        id=image_id,
        userId=current_user.id,
        name=safe_name or f"reference{extension}",
        path=str(file_path),
    )
    uploaded_references[image_id] = reference
    persist_uploaded_reference(reference)
    return AgentUploadResponse(id=image_id, name=reference.name)


@app.get("/agent/uploads/{image_id}")
async def get_agent_reference(
    image_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    reference = uploaded_references.get(image_id)
    if not reference or reference.userId != current_user.id:
        raise HTTPException(status_code=404, detail="参考图片不存在")

    file_path = Path(reference.path).resolve()
    user_upload_root = (UPLOADS_DIR / current_user.id).resolve()
    try:
        file_path.relative_to(user_upload_root)
    except ValueError as exc:
        logger.warning(
            "Rejected reference path outside the user's upload directory: %s",
            reference.path,
        )
        raise HTTPException(status_code=404, detail="参考图片不存在") from exc
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="参考图片不存在")

    media_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }
    media_type = media_types.get(file_path.suffix.lower())
    if not media_type:
        raise HTTPException(status_code=404, detail="参考图片不存在")
    return FileResponse(
        file_path,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )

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
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应名称")
        if any(not role.strip() for role in payload.imageRoles):
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应名称")
        normalized_reference_names = [role.strip().casefold() for role in payload.imageRoles]
        if len(set(normalized_reference_names)) != len(normalized_reference_names):
            raise HTTPException(status_code=400, detail="参考图名称不可重复")
    jimeng_model = normalize_jimeng_model(payload.jimengModel)
    estimated_credit_cost = calculate_video_credit_cost(
        jimeng_model,
        [payload.duration] if payload.creationMode == "single" else get_scene_durations(payload),
    )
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
                return agent_run_with_queue_info(existing_run)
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
                return agent_run_with_queue_info(existing_run)

        assert_task_submission_allowed(
            current_user,
            creation_mode=payload.creationMode,
        )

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
            creationMode=payload.creationMode,
            idea=payload.idea.strip(),
            duration=payload.duration,
            segmentDuration=payload.duration if payload.creationMode == "single" else payload.segmentDuration,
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

        if payload.creationMode == "single":
            reference_slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
            scene = AgentRunScene(
                id=f"{run.id}-scene-1",
                number="01",
                time=f"{format_time(0)} - {format_time(payload.duration)}",
                title="单片视频",
                prompt=resolve_reference_mentions(payload.idea.strip(), reference_slots),
                duration=payload.duration,
            )
            run.scenes = [scene]
            run.estimatedCreditCost = estimated_credit_cost
            run.creditCost = estimated_credit_cost
            run.creditChargedAt = time.time()
            run.status = "queued"
            run.stage = "jimeng_queued"
            run.progress = 20
            shot = Shot(
                id=scene.id,
                prompt=scene.prompt,
                duration=scene.duration,
                engine="jimeng",
                status="waiting",
                progress=0,
                caption=f"{scene.title} / {run.ratio}",
            )

            def commit_single_run() -> None:
                try:
                    user_data = store.get_user(user_id=current_user.id)
                except RecordNotFoundError as exc:
                    raise HTTPException(status_code=404, detail="生成任务所属用户不存在") from exc
                billing_user = UserRecord(**user_data)
                transaction = create_credit_transaction(
                    billing_user,
                    "debit",
                    -estimated_credit_cost,
                    billing_user.creditBalance - estimated_credit_cost,
                    f"单片视频生成扣费：{run.duration} 秒 / {run.jimengModel}",
                    run_id=run.id,
                )
                try:
                    result = store.apply_credit_change(
                        user_id=current_user.id,
                        amount=-estimated_credit_cost,
                        transaction=jsonable_encoder(transaction),
                        run=agent_run_storage_payload(run),
                        shots=[{**jsonable_encoder(shot), "runId": run.id}],
                    )
                except InsufficientBalanceError as exc:
                    raise HTTPException(
                        status_code=402,
                        detail=(
                            f"积分不足，本次需要 {estimated_credit_cost} 积分，"
                            f"当前余额 {billing_user.creditBalance} 积分"
                        ),
                    ) from exc
                persisted_run = result.get("run")
                if persisted_run and persisted_run["id"] != run.id:
                    raise IdempotencyConflictError("单片任务幂等键已由其他任务使用")
                agent_runs[run.id] = run
                shots_db[shot.id] = shot
                if scoped_idempotency_key:
                    agent_run_idempotency[scoped_idempotency_key] = run.id

            try:
                await generation_scheduler.submit_many(
                    [GenerationTask(run_id=run.id, scene_id=scene.id, owner_id=current_user.id)],
                    before_enqueue=commit_single_run,
                )
            except IdempotencyConflictError as exc:
                existing_payload = store.find_agent_run_by_idempotency(
                    current_user.id,
                    normalized_idempotency_key,
                ) if normalized_idempotency_key else None
                if not existing_payload:
                    raise HTTPException(status_code=409, detail="重复的单片任务提交冲突") from exc
                existing_run = AgentRun(**existing_payload)
                agent_runs[existing_run.id] = existing_run
                if scoped_idempotency_key:
                    agent_run_idempotency[scoped_idempotency_key] = existing_run.id
                for shot_payload in store.list_shots(run_id=existing_run.id):
                    existing_shot = Shot(**shot_payload)
                    shots_db[existing_shot.id] = existing_shot
                return agent_run_with_queue_info(existing_run)
            except QueueCapacityError as exc:
                raise HTTPException(
                    status_code=503,
                    detail="视频生成队列已满，请稍后重试",
                    headers={"Retry-After": "10"},
                ) from exc
            return agent_run_with_queue_info(run)

        duplicate_run: Optional[AgentRun] = None

        def commit_agent_run() -> None:
            nonlocal duplicate_run
            persisted = store.upsert_agent_run(agent_run_storage_payload(run))
            if persisted["id"] != run_id:
                duplicate_run = AgentRun(**persisted)
                raise IdempotencyConflictError("Agent run idempotency key was committed concurrently")
            agent_runs[run_id] = run
            if scoped_idempotency_key:
                agent_run_idempotency[scoped_idempotency_key] = run_id

        try:
            await planning_scheduler.submit_many(
                [GenerationTask(run_id=run_id, scene_id="storyboard", owner_id=current_user.id)],
                before_enqueue=commit_agent_run,
            )
        except IdempotencyConflictError:
            if duplicate_run is None:
                raise
            agent_runs[duplicate_run.id] = duplicate_run
            if scoped_idempotency_key:
                agent_run_idempotency[scoped_idempotency_key] = duplicate_run.id
            return agent_run_with_queue_info(duplicate_run)
        except QueueCapacityError as exc:
            raise HTTPException(
                status_code=503,
                detail="分镜规划队列已满，请稍后重试",
                headers={"Retry-After": "5"},
            ) from exc
        return agent_run_with_queue_info(run)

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
            return agent_run_with_queue_info(run)
        raise HTTPException(status_code=409, detail="当前任务不在分镜确认阶段")
    assert_task_submission_allowed(
        current_user,
        creation_mode=run.creationMode,
    )
    if payload.candidateId not in {candidate.id for candidate in run.candidates}:
        raise HTTPException(status_code=400, detail="候选剧本不存在")
    if sum(scene.duration for scene in payload.scenes) != run.duration:
        raise HTTPException(status_code=400, detail="分镜总时长必须与目标视频时长一致")

    reference_slots = build_reference_slots(run.imageIds, run.imageNames, run.imageRoles)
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
                prompt=attach_reference_slots_to_known_labels(scene.prompt.strip(), reference_slots),
                duration=scene.duration,
            )
        )
        start = end

    credit_cost = calculate_video_credit_cost(run.jimengModel, [scene.duration for scene in payload.scenes])
    generation_tasks = [
        GenerationTask(run_id=run.id, scene_id=scene.id, owner_id=run.userId)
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
                run=agent_run_storage_payload(next_run),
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
    return agent_run_with_queue_info(run)


@app.get("/agent/runs", response_model=List[AgentRun])
def get_my_agent_runs(
    limit: int = 50,
    current_user: UserRecord = Depends(get_current_user),
):
    bounded_limit = min(max(int(limit), 1), 100)
    persisted_runs = get_state_store().list_agent_runs(
        user_id=current_user.id,
        limit=bounded_limit,
    )
    results: List[AgentRun] = []
    for payload in persisted_runs:
        run = agent_runs.get(payload["id"]) or load_agent_run_from_store(payload["id"])
        if run:
            results.append(agent_run_with_queue_info(run))
    return results


@app.get("/agent/runs/{run_id}", response_model=AgentRun)
def get_agent_run(run_id: str, current_user: UserRecord = Depends(get_current_user)):
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if current_user.role != "admin" and run.userId != current_user.id:
        raise HTTPException(status_code=403, detail="You cannot view this Agent run")
    return agent_run_with_queue_info(run)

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
    pool_status = jimeng_account_pool.snapshot(scheduler_status)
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
        or int(pool_status["summary"]["available"]) > 0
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
            "jimengAvailableAccounts": pool_status["summary"]["available"],
            "storyboardMode": "deepseek" if settings.deepseekApiKey else "local",
        },
    }
    return payload if ready else JSONResponse(status_code=503, content=payload)


@app.get("/outputs/{file_path:path}", response_class=FileResponse)
def download_output(file_path: str, expires: int, signature: str, download: bool = False):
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
        filename=target.name if download else None,
        content_disposition_type="attachment",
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

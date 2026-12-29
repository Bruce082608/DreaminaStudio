"""Environment-driven configuration, paths and the StateStore singleton."""
import logging
import os
from pathlib import Path
from typing import List, Optional

try:
    from .security_utils import derive_subkey, parse_bool
    from .state_store import StateStore
except ImportError:  # pragma: no cover - flat layout fallback
    from security_utils import derive_subkey, parse_bool
    from state_store import StateStore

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

DATA_DIR = Path(os.getenv("DREAMINA_DATA_DIR", Path(__file__).resolve().parent / "data")).expanduser()
USERS_FILE = DATA_DIR / "users.json"
SETTINGS_FILE = DATA_DIR / "agent_settings.json"
NOTIFICATION_SETTINGS_FILE = DATA_DIR / "notification_settings.json"
TRANSACTIONS_FILE = DATA_DIR / "credit_transactions.json"
UPLOADS_DIR = DATA_DIR / "uploads"
AVATARS_DIR = DATA_DIR / "avatars"
APP_RELEASES_DIR = Path(os.getenv("DREAMINA_APP_RELEASES_DIR", DATA_DIR / "app_releases")).expanduser()
APP_OTA_DIR = Path(os.getenv("DREAMINA_APP_OTA_DIR", DATA_DIR / "app_ota")).expanduser()
WEB_DIST_DIR = Path(os.getenv("DREAMINA_WEB_DIST_DIR", Path(__file__).resolve().parent.parent / "dist")).expanduser()
MAX_APK_UPLOAD_BYTES = max(10 * 1024 * 1024, int(os.getenv("DREAMINA_MAX_APK_UPLOAD_BYTES", str(150 * 1024 * 1024))))
MAX_DESKTOP_UPLOAD_BYTES = max(10 * 1024 * 1024, int(os.getenv("DREAMINA_MAX_DESKTOP_UPLOAD_BYTES", str(250 * 1024 * 1024))))
MAX_OTA_BUNDLE_BYTES = max(5 * 1024 * 1024, int(os.getenv("DREAMINA_MAX_OTA_BUNDLE_BYTES", str(50 * 1024 * 1024))))
APP_RELEASE_UPLOAD_TOKEN = os.getenv("DREAMINA_RELEASE_UPLOAD_TOKEN", "").strip()
GITHUB_RELEASE_REPO = os.getenv("DREAMINA_GITHUB_REPO", "Bruce082608/DreaminaStudio").strip()
GITHUB_RELEASE_TOKEN = os.getenv("DREAMINA_GITHUB_TOKEN", "").strip()
GITHUB_RELEASE_WORKFLOW = os.getenv("DREAMINA_GITHUB_ANDROID_WORKFLOW", "android-release.yml").strip()
GITHUB_DESKTOP_WORKFLOW = os.getenv("DREAMINA_GITHUB_DESKTOP_WORKFLOW", "desktop-release.yml").strip()
GITHUB_DESKTOP_MACOS_WORKFLOW = os.getenv(
    "DREAMINA_GITHUB_DESKTOP_MACOS_WORKFLOW", "desktop-macos-release.yml"
).strip()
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
EMAIL_VERIFICATION_SECRET = (
    os.getenv("DREAMINA_EMAIL_VERIFICATION_SECRET")
    or derive_subkey(AUTH_SECRET, "email-verification").hex()
)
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
LOGIN_IP_RATE_LIMIT_MAX_ATTEMPTS = max(1, int(os.getenv("DREAMINA_LOGIN_IP_RATE_LIMIT_MAX_ATTEMPTS", "20")))
LOGIN_EMAIL_RATE_LIMIT_MAX_ATTEMPTS = max(1, int(os.getenv("DREAMINA_LOGIN_EMAIL_RATE_LIMIT_MAX_ATTEMPTS", "8")))
LOGIN_RATE_LIMIT_MAX_KEYS = max(100, int(os.getenv("DREAMINA_LOGIN_RATE_LIMIT_MAX_KEYS", "10000")))
REGISTER_RATE_LIMIT_WINDOW_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_REGISTER_RATE_LIMIT_WINDOW_SECONDS", "3600")),
)
REGISTER_RATE_LIMIT_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("DREAMINA_REGISTER_RATE_LIMIT_MAX_ATTEMPTS", "5")),
)
REDEEM_RATE_LIMIT_WINDOW_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_REDEEM_RATE_LIMIT_WINDOW_SECONDS", "900")),
)
REDEEM_RATE_LIMIT_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("DREAMINA_REDEEM_RATE_LIMIT_MAX_ATTEMPTS", "10")),
)
TRUST_PROXY_HEADERS = parse_bool(os.getenv("DREAMINA_TRUST_PROXY_HEADERS"), default=False)
ALLOW_PUBLIC_REGISTRATION = parse_bool(
    os.getenv("DREAMINA_ALLOW_PUBLIC_REGISTRATION"),
    default=not IS_PRODUCTION,
)
ENABLE_REDEEM_RECHARGE = parse_bool(os.getenv("DREAMINA_ENABLE_REDEEM_RECHARGE"), default=False)
LDXP_PRODUCTS = os.getenv("DREAMINA_LDXP_PRODUCTS", "{}")
PRICING_FILE = os.getenv("DREAMINA_PRICING_FILE", "").strip()
REQUIRE_STORED_PRICING = parse_bool(
    os.getenv("DREAMINA_REQUIRE_STORED_PRICING"),
    default=False,
)
ALLOW_DEGRADED_GENERATION_READINESS = parse_bool(
    os.getenv("DREAMINA_ALLOW_DEGRADED_GENERATION_READINESS"),
    default=False,
)
REQUIRE_ADMIN_2FA = parse_bool(os.getenv("DREAMINA_REQUIRE_ADMIN_2FA"), default=False)
OUTPUT_URL_TTL_SECONDS = max(300, int(os.getenv("DREAMINA_OUTPUT_URL_TTL_SECONDS", "900")))
# History cover links keep the same URL for a whole bucket (a day by default)
# so the browser serves them from its cache on later visits. A link stays
# valid for one to two buckets; it only opens the small cover, not the output.
THUMB_URL_BUCKET_SECONDS = max(3600, int(os.getenv("DREAMINA_THUMB_URL_BUCKET_SECONDS", "86400")))
AVATAR_URL_BUCKET_SECONDS = max(3600, int(os.getenv("DREAMINA_AVATAR_URL_BUCKET_SECONDS", "86400")))
MAX_UPLOAD_BYTES = max(1024, int(os.getenv("DREAMINA_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))))
MAX_AVATAR_BYTES = max(
    1024,
    min(int(os.getenv("DREAMINA_MAX_AVATAR_BYTES", str(5 * 1024 * 1024))), 20 * 1024 * 1024),
)
MAX_VIDEO_UPLOAD_BYTES = max(
    1024,
    int(os.getenv("DREAMINA_MAX_VIDEO_UPLOAD_BYTES", str(200 * 1024 * 1024))),
)
MAX_AUDIO_UPLOAD_BYTES = max(
    1024,
    int(os.getenv("DREAMINA_MAX_AUDIO_UPLOAD_BYTES", str(30 * 1024 * 1024))),
)
# multiframe2video accepts up to 20 images and seedance2.5 multimodal up to 50
# reference assets, so the per-user upload cap must stay above those numbers.
# It counts unused drafts only: uploads already used by a task or an unfinished
# AI 导演 plan, and generated plan references, are bounded by the byte cap.
MAX_UPLOADS_PER_USER = max(1, int(os.getenv("DREAMINA_MAX_UPLOADS_PER_USER", "80")))
MAX_UPLOAD_TOTAL_BYTES_PER_USER = max(
    1,
    int(os.getenv("DREAMINA_MAX_UPLOAD_TOTAL_BYTES_PER_USER", str(500 * 1024 * 1024))),
)
# Asset library images are kept until the user removes them. They have their own
# count cap and do not use up MAX_UPLOADS_PER_USER; bytes share the total cap.
MAX_LIBRARY_ASSETS_PER_USER = max(1, int(os.getenv("DREAMINA_MAX_LIBRARY_ASSETS_PER_USER", "200")))
# Asset library storage per user (the library also counts toward the total cap above).
MAX_LIBRARY_BYTES_PER_USER = max(
    1,
    int(os.getenv("DREAMINA_MAX_LIBRARY_BYTES_PER_USER", str(200 * 1024 * 1024))),
)
# Orphaned reference sweep: uploads younger than the grace period are kept so
# in-progress composer drafts are never deleted out from under a user.
REFERENCE_CLEANUP_GRACE_SECONDS = max(
    0, int(os.getenv("DREAMINA_REFERENCE_CLEANUP_GRACE_SECONDS", str(24 * 3600)))
)
REFERENCE_CLEANUP_INTERVAL_SECONDS = max(
    300, int(os.getenv("DREAMINA_REFERENCE_CLEANUP_INTERVAL_SECONDS", str(12 * 3600)))
)
MAX_ACTIVE_RUNS_PER_USER = max(1, int(os.getenv("DREAMINA_MAX_ACTIVE_RUNS_PER_USER", "3")))
# Studio agent (the AI assistant sidebar). It talks to DeepSeek's OpenAI-compatible
# API; the key is only read from the environment and never stored or returned.
STUDIO_AGENT_ENABLED = parse_bool(
    os.getenv("DREAMINA_ENABLE_STUDIO_AGENT"),
    default=not IS_PRODUCTION,
)
# Send images the user attaches in the chat to the model (DeepSeek Flash reads images).
STUDIO_AGENT_IMAGE_INPUT = parse_bool(os.getenv("DREAMINA_STUDIO_AGENT_IMAGE_INPUT"), default=True)
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_BASE_URL = (
    os.getenv("DREAMINA_DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip().rstrip("/")
    or "https://api.deepseek.com"
)
DEEPSEEK_MODEL = os.getenv("DREAMINA_DEEPSEEK_MODEL", "deepseek-v4-flash").strip() or "deepseek-v4-flash"
# Hosts an admin may point the assistant at from the dashboard, so a saved key
# can only ever be sent to DeepSeek (or a host the operator explicitly allows).
DEEPSEEK_ALLOWED_HOSTS = {
    host.lower()
    for host in parse_env_list(os.getenv("DREAMINA_DEEPSEEK_ALLOWED_HOSTS", "api.deepseek.com"))
}
if IS_PRODUCTION and not DEEPSEEK_BASE_URL.startswith("https://"):
    raise RuntimeError("DREAMINA_DEEPSEEK_BASE_URL must use https in production")
# DeepSeek thinking: off, or a reasoning_effort level (low / high / max).
DEEPSEEK_REASONING_EFFORTS = ("off", "low", "high", "max")
DEEPSEEK_REASONING_EFFORT = os.getenv("DREAMINA_DEEPSEEK_REASONING_EFFORT", "off").strip().lower()
if DEEPSEEK_REASONING_EFFORT not in DEEPSEEK_REASONING_EFFORTS:
    raise RuntimeError(
        "DREAMINA_DEEPSEEK_REASONING_EFFORT must be one of: " + ", ".join(DEEPSEEK_REASONING_EFFORTS)
    )
STUDIO_AGENT_MAX_MESSAGES_PER_HOUR = max(
    1, int(os.getenv("DREAMINA_STUDIO_AGENT_MAX_MESSAGES_PER_HOUR", "60"))
)
STUDIO_AGENT_MAX_STORED_MESSAGES = max(
    20, int(os.getenv("DREAMINA_STUDIO_AGENT_MAX_STORED_MESSAGES", "10000"))
)
# Each user keeps this many unpinned AI 导演 conversations (newest first); older
# ones are deleted when a new conversation starts and once at startup.
STUDIO_AGENT_MAX_CONVERSATIONS = max(
    1, int(os.getenv("DREAMINA_STUDIO_AGENT_MAX_CONVERSATIONS", "20"))
)
# Public https origin of this site (for example https://example.com). Used to
# build short-lived signed URLs that external providers fetch reference
# videos / audio from. Falls back to the first https CORS origin.
def _public_base_url() -> str:
    configured = os.getenv("DREAMINA_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    return next((origin.rstrip("/") for origin in CORS_ALLOWED_ORIGINS if origin.startswith("https://")), "")


PUBLIC_BASE_URL = _public_base_url()
# Volcengine Ark (Seedance 2.0 per-video lane). The API key may also be set by
# an administrator in the dashboard; the dashboard value takes precedence.
ARK_API_KEY = os.getenv("ARK_API_KEY", "").strip()
ARK_BASE_URL = (
    os.getenv("DREAMINA_ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").strip().rstrip("/")
    or "https://ark.cn-beijing.volces.com/api/v3"
)
if IS_PRODUCTION and not ARK_BASE_URL.startswith("https://"):
    raise RuntimeError("DREAMINA_ARK_BASE_URL must use https in production")
# Concurrent Ark tasks per lane: 3 for personal accounts, 10 after enterprise verification.
ARK_MAX_CONCURRENCY = max(1, min(int(os.getenv("DREAMINA_ARK_MAX_CONCURRENCY", "3")), 50))
# Optional JSON object overriding the Ark model ids, for example
# {"ark_seedance2.0": "doubao-seedance-2-0-260128"}.
ARK_MODEL_IDS_OVERRIDE = os.getenv("DREAMINA_ARK_MODEL_IDS", "").strip()
# 「我的 agent」: users connect agents installed on their own computer (Claude
# Code, Codex, dsh) through a bridge program. The site only relays messages.
LOCAL_AGENT_ENABLED = parse_bool(os.getenv("DREAMINA_LOCAL_AGENT_ENABLED"), default=True)
LOCAL_AGENT_ADMIN_ONLY = parse_bool(os.getenv("DREAMINA_LOCAL_AGENT_ADMIN_ONLY"), default=False)

# jimeng-novel (即梦短剧 CLI) lane. It runs on the Jimeng account pool; every
# account takes this many concurrent jimeng-novel tasks on top of its dreamina
# work. The executable is found on PATH unless JIMENG_NOVEL_CLI points to it.
NOVEL_ACCOUNT_CONCURRENCY = max(1, min(int(os.getenv("DREAMINA_NOVEL_ACCOUNT_CONCURRENCY", "3")), 20))
NOVEL_NATIVE_WINDOWS = os.name == "nt"
NOVEL_LOGIN_TIMEOUT_SECONDS = max(120, min(int(os.getenv("DREAMINA_NOVEL_LOGIN_TIMEOUT_SECONDS", "600")), 1800))
# MiniMax H3 per-video lane (China site api.minimax.cn by default; use
# https://api.minimax.io for international keys). The dashboard key wins.
MINIMAX_API_KEY = os.getenv("MINIMAX_API_KEY", "").strip()
MINIMAX_BASE_URL = (
    os.getenv("DREAMINA_MINIMAX_BASE_URL", "https://api.minimax.cn").strip().rstrip("/")
    or "https://api.minimax.cn"
)
if IS_PRODUCTION and not MINIMAX_BASE_URL.startswith("https://"):
    raise RuntimeError("DREAMINA_MINIMAX_BASE_URL must use https in production")
MINIMAX_MAX_CONCURRENCY = max(1, min(int(os.getenv("DREAMINA_MINIMAX_MAX_CONCURRENCY", "5")), 50))

ZEXI_MAX_CONCURRENCY = max(1, min(int(os.getenv("DREAMINA_ZEXI_MAX_CONCURRENCY", "3")), 50))
# Shared secret of the home-PC ComfyUI worker (Authorization: Bearer ...).
COMFY_WORKER_TOKEN = os.getenv("DREAMINA_COMFY_WORKER_TOKEN", "").strip()
COMFY_WORKER_HEARTBEAT_TTL_SECONDS = max(
    15, int(os.getenv("DREAMINA_COMFY_WORKER_HEARTBEAT_TTL_SECONDS", "45"))
)
COMFY_JOB_STALL_SECONDS = max(
    120, int(os.getenv("DREAMINA_COMFY_JOB_STALL_SECONDS", "600"))
)
COMFY_RESULT_MAX_BYTES = max(
    1_048_576, int(os.getenv("DREAMINA_COMFY_RESULT_MAX_BYTES", str(100 * 1024 * 1024)))
)
QQ_BOT_TOKEN_URL = "https://bots.qq.com/app/getAppAccessToken"
QQ_BOT_API_BASE = "https://api.sgroup.qq.com"
QQ_NOTIFICATION_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("DREAMINA_QQ_NOTIFICATION_MAX_ATTEMPTS", "10")),
)

_state_store_cache: Optional[tuple[Path, StateStore]] = None
_migrated_store_paths: set[Path] = set()


def get_state_database_path() -> Path:
    if DATABASE_URL:
        if not DATABASE_URL.startswith("sqlite:///"):
            raise RuntimeError("DREAMINA_DATABASE_URL currently supports sqlite:/// paths only")
        return Path(DATABASE_URL.removeprefix("sqlite:///")).expanduser().resolve()
    return (DATA_DIR / "dreamina_state.sqlite3").resolve()


def get_pricing_file_path() -> Path:
    if PRICING_FILE:
        return Path(PRICING_FILE).expanduser().resolve()
    return (DATA_DIR / "pricing.json").resolve()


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
    "seedance2.5",
    "seedance2.0",
    "seedance2.0_vip",
    "seedance2.0fast",
    "seedance2.0fast_vip",
    "seedance2.0mini",
}

JIMENG_MODEL_ALIASES = {
    "jimeng-video-seedance-2.5": "seedance2.5",
    "jimeng-video-seedance-2.0": "seedance2.0",
    "jimeng-video-seedance-2.0-vip": "seedance2.0_vip",
    "jimeng-video-seedance-2.0-fast": "seedance2.0fast",
    "jimeng-video-seedance-2.0-fast-vip": "seedance2.0fast_vip",
    "jimeng-video-seedance-2.0-mini": "seedance2.0mini",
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
GENERATION_MAX_PENDING = max(1, int(os.getenv("DREAMINA_MAX_PENDING_SCENES", "1000")))
GENERATION_MAX_ATTEMPTS = max(1, int(os.getenv("DREAMINA_GENERATION_MAX_ATTEMPTS", "3")))
GENERATION_RETRY_BASE_SECONDS = max(0.01, float(os.getenv("DREAMINA_RETRY_BASE_SECONDS", "2")))
GENERATION_ESTIMATED_TASK_SECONDS = max(
    1.0,
    float(os.getenv("DREAMINA_GENERATION_ESTIMATED_TASK_SECONDS", "300")),
)
GENERATION_RUN_TIMEOUT_SECONDS = max(
    60,
    int(os.getenv("DREAMINA_GENERATION_RUN_TIMEOUT_SECONDS", "21600")),
)
# An executing task renews its account lease every heartbeat; a lease left by
# a killed process therefore expires within one TTL instead of blocking its
# scene until the whole delivery deadline has passed.
GENERATION_LEASE_TTL_SECONDS = max(
    30.0,
    float(os.getenv("DREAMINA_GENERATION_LEASE_TTL_SECONDS", "180")),
)
GENERATION_LEASE_HEARTBEAT_SECONDS = max(
    5.0,
    min(
        float(os.getenv("DREAMINA_GENERATION_LEASE_HEARTBEAT_SECONDS", "60")),
        GENERATION_LEASE_TTL_SECONDS / 3,
    ),
)
# Unfinished VIP-video (and, separately, image) tasks one Jimeng account may
# hold upstream at once. An upstream 1310 lowers it per account until the
# account has been quiet for a while; 0 removes the limit.
JIMENG_PARALLEL_ACCOUNT_LIMIT = max(0, int(os.getenv("DREAMINA_VIP_ACCOUNT_CONCURRENCY", "10")))
# Periodic official-login check for every enabled Jimeng account (0 disables).
JIMENG_ACCOUNT_HEALTH_INTERVAL_SECONDS = max(
    0,
    int(os.getenv("DREAMINA_ACCOUNT_HEALTH_INTERVAL_SECONDS", "1800")),
)
# How often the balance of locked generation accounts is read again.
PROVIDER_RECOVERY_INTERVAL_SECONDS = max(
    30,
    int(os.getenv("DREAMINA_PROVIDER_RECOVERY_INTERVAL_SECONDS", "180")),
)
LATE_RECONCILIATION_INTERVAL_SECONDS = max(
    10,
    int(os.getenv("DREAMINA_LATE_RECONCILIATION_INTERVAL_SECONDS", "60")),
)
LATE_RECONCILIATION_RETENTION_SECONDS = max(
    3600,
    int(os.getenv("DREAMINA_LATE_RECONCILIATION_RETENTION_SECONDS", "86400")),
)
LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS = max(
    10,
    min(int(os.getenv("DREAMINA_LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS", "20")), 120),
)
LATE_RECONCILIATION_BATCH_SIZE = max(
    1,
    min(int(os.getenv("DREAMINA_LATE_RECONCILIATION_BATCH_SIZE", "20")), 100),
)

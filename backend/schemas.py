"""Pydantic models and request/response schemas for the Dreamina Studio API."""
import re
from typing import Annotated, Any, List, Literal, Optional
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

try:
    from .billing import BillingOverview, CreditTransaction, FIRST_REGISTER_BONUS_CREDITS
    from .dreamina_capabilities import task_models
except ImportError:  # pragma: no cover - flat layout fallback
    from billing import BillingOverview, CreditTransaction, FIRST_REGISTER_BONUS_CREDITS
    from dreamina_capabilities import task_models

# ==========================================
# Models & Schemas
# ==========================================

AgentStyle = Literal["电影感", "写实", "动漫", "商业广告", "MV", "纪录片"]
# Union of the official image ratios and video ratios; the per-task subset is
# enforced by dreamina_capabilities.validate_generation_request_params.
AgentRatio = Literal["", "21:9", "16:9", "3:2", "4:3", "1:1", "3:4", "2:3", "9:16"]
AgentTaskType = Literal[
    "",
    "text2image",
    "image2image",
    "image_upscale",
    "text2video",
    "image2video",
    "frames2video",
    "multimodal2video",
    "multiframe2video",
]
ReferenceName = Annotated[str, Field(min_length=1, max_length=255)]
ReferenceRole = Annotated[str, Field(max_length=80)]
ReferenceId = Annotated[str, Field(min_length=1, max_length=80)]


def strip_text(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    return value


def strip_text_list(value: Any) -> Any:
    if isinstance(value, list):
        return [strip_text(item) for item in value]
    return value


class Character(BaseModel):
    id: str
    name: str
    basePrompt: str
    avatar: Optional[str] = None
    gender: str


class NovelImagePart(BaseModel):
    file: str
    submitId: str
    estimatedCredits: Optional[int] = None
    deductedCredits: Optional[int] = None


class NovelNodeReceipt(BaseModel):
    # A canvas key can outlive an individual paid generation on that node.
    taskRef: str
    threadId: Optional[str] = None
    runId: Optional[str] = None
    ambiguous: bool = False


class Shot(BaseModel):
    id: str
    characterIds: List[str] = Field(default_factory=list)
    prompt: str
    duration: int = 8
    engine: str = "jimeng"
    status: str = "idle"  # idle, waiting, generating, completed, failed
    progress: int = 0
    videoUrl: Optional[str] = None
    mediaType: str = "video"
    mediaUrls: List[str] = Field(default_factory=list)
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
    # Internal SQLite state. Never include credential bindings in public models.
    providerCredentialId: Optional[str] = Field(default=None, exclude=True, repr=False)
    providerPausedAt: Optional[float] = Field(default=None, exclude=True, repr=False)
    providerPausedSeconds: float = Field(default=0.0, exclude=True, repr=False)
    # A paid sample conversion is tied to the canvas accepted at checkout.
    sourceTaskRef: Optional[str] = Field(default=None, exclude=True, repr=False)
    sourceAccountId: Optional[str] = Field(default=None, exclude=True, repr=False)
    sourceMediaDigest: Optional[str] = Field(default=None, exclude=True, repr=False)
    # Ordered local files accepted before the final transaction. A recovered
    # path alone cannot identify the bytes that belonged to this generation.
    receivedMediaDigests: List[str] = Field(default_factory=list, exclude=True, repr=False)
    # A failed first read must never take the pre-fingerprint legacy path.
    receivedMediaUnverified: bool = Field(default=False, exclude=True, repr=False)
    # External providers: billed upstream usage, for margin reconciliation.
    providerTokens: Optional[int] = None
    providerCostYuan: Optional[float] = None
    providerUsage: Optional[dict[str, Any]] = None
    # jimeng-novel: official quote before submission and Jimeng credits
    # actually deducted, to calibrate the site's price tables.
    providerEstimatedCredits: Optional[int] = None
    providerCredits: Optional[int] = None
    # Only the free node-creation step grants permission for the first paid run.
    novelPreparedNode: Optional[str] = Field(default=None, exclude=True, repr=False)
    novelNodeReceipt: Optional[NovelNodeReceipt] = Field(default=None, exclude=True, repr=False)
    novelFollowSourceVideo: bool = Field(default=False, exclude=True, repr=False)
    novelImageParts: List[NovelImagePart] = Field(default_factory=list)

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
    lastActiveAt: Optional[float] = None
    loginCount: int = 0
    tokenVersion: int = 0
    avatarUrl: Optional[str] = None
    avatarUpdatedAt: Optional[float] = None

    @property
    def latest_activity_at(self) -> Optional[float]:
        return max(self.lastActiveAt or 0, self.lastLoginAt or 0) or None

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
    lastActiveAt: Optional[float] = None
    loginCount: int = 0
    avatarUrl: Optional[str] = None
    avatarUpdatedAt: Optional[float] = None
    totpEnabled: bool = False

class AuthPayload(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)
    totpCode: Optional[str] = Field(default=None, max_length=32)

    @field_validator("email", mode="before")
    @classmethod
    def strip_email(cls, value: Any) -> Any:
        return strip_text(value)

    @field_validator("totpCode", mode="before")
    @classmethod
    def strip_totp_code(cls, value: Any) -> Any:
        return strip_text(value)


class TotpConfirmPayload(BaseModel):
    code: str = Field(min_length=6, max_length=32)

    @field_validator("code", mode="before")
    @classmethod
    def strip_code(cls, value: Any) -> Any:
        return strip_text(value)


class TotpDisablePayload(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=32)

    @field_validator("code", mode="before")
    @classmethod
    def strip_code(cls, value: Any) -> Any:
        return strip_text(value)


class ProfileUpdatePayload(BaseModel):
    """Editable fields exposed by the personal center."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    currentPassword: Optional[str] = Field(default=None, max_length=128)
    newPassword: Optional[str] = Field(default=None, min_length=8, max_length=128)

    # Passwords must match registration and login byte-for-byte, including spaces.
    @field_validator("name", mode="before")
    @classmethod
    def strip_profile_text(cls, value: Any) -> Any:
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


class PasswordResetPayload(EmailVerificationRequest):
    challengeId: str = Field(min_length=16, max_length=128)
    verificationCode: str = Field(pattern=r"^[0-9]{6}$")
    newPassword: str = Field(min_length=8, max_length=128)


class EmailVerificationResponse(BaseModel):
    challengeId: str
    expiresIn: int
    retryAfter: int
    message: str

class AuthResponse(BaseModel):
    token: str
    user: PublicUser


ADMIN_BANNER_TYPE = "admin_banner"
ADMIN_BANNER_MESSAGE_LIMIT = 160
BANNER_INTERNAL_PATHS = {"#/create", "#/credits", "#/profile"}


class NotificationRecord(BaseModel):
    id: str
    eventKey: str
    recipientUserId: str
    type: str
    severity: str = "info"
    title: str
    message: str
    actionPath: Optional[str] = None
    actionLabel: Optional[str] = None
    entityId: Optional[str] = None
    createdAt: float
    readAt: Optional[float] = None


class SiteBannerRecord(NotificationRecord):
    bannerColor: Optional[str] = None


class AdminSentBanner(BaseModel):
    batchId: str
    title: str
    message: str
    actionPath: Optional[str] = None
    actionLabel: Optional[str] = None
    bannerColor: Optional[str] = None
    recipientUserId: Optional[str] = None
    sentAt: float
    notifiedUsers: int
    pendingUsers: int


class AdminSentBannerPage(BaseModel):
    items: List[AdminSentBanner]
    hasMore: bool


class AdminNotificationSendPayload(BaseModel):
    presentation: Literal["message", "banner"] = "message"
    audience: Literal["user", "all"] = "user"
    recipientUserId: Optional[str] = Field(default=None, max_length=128)
    expectedRecipientCount: Optional[int] = Field(default=None, ge=1)
    title: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=2000)
    actionLabel: Optional[str] = Field(default=None, min_length=1, max_length=24)
    actionPath: Optional[str] = Field(default=None, min_length=1, max_length=2048)
    bannerColor: Optional[str] = Field(default=None, max_length=7, pattern=r"^#[0-9a-fA-F]{6}$")
    idempotencyKey: str = Field(
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )

    @field_validator("recipientUserId", "title", "message", "idempotencyKey", "actionLabel", "actionPath", mode="before")
    @classmethod
    def strip_admin_notification_text(cls, value: Any) -> Any:
        return strip_text(value)

    @model_validator(mode="after")
    def validate_delivery_options(self) -> "AdminNotificationSendPayload":
        if self.audience == "user" and not self.recipientUserId:
            raise ValueError("指定用户通知必须选择接收用户")
        if self.presentation == "banner" and len(self.message) > ADMIN_BANNER_MESSAGE_LIMIT:
            raise ValueError(f"横幅正文最多 {ADMIN_BANNER_MESSAGE_LIMIT} 个字")
        if self.bannerColor and self.presentation != "banner":
            raise ValueError("仅顶部横幅支持配置颜色")
        if self.actionLabel or self.actionPath:
            if self.presentation != "banner" or not self.actionLabel or not self.actionPath:
                raise ValueError("横幅按钮需要同时填写按钮文字和链接")
            if self.actionPath not in BANNER_INTERNAL_PATHS:
                try:
                    parts = urlsplit(self.actionPath)
                    valid_https = parts.scheme == "https" and parts.hostname and parts.username is None
                except ValueError:
                    valid_https = False
                if not valid_https or re.search(r"[\\\s\x00-\x1f\x7f]", self.actionPath):
                    raise ValueError("横幅链接须使用 HTTPS 地址或站内路径")
        return self


class AdminNotificationSendResult(BaseModel):
    audience: Literal["user", "all"]
    recipientUserId: Optional[str] = None
    batchId: str
    notifiedUsers: int
    sentAt: float


SUBMISSION_PAUSED_MESSAGE = "开发者正在进行网站测试，暂停任务提交功能，请耐心等待或联系客服。"
SUBMISSION_CONTROL_METADATA_KEY = "submission_control_v1"
REGISTRATION_CLOSED_MESSAGE = "新用户注册暂时关闭，请稍后再试或联系客服。"
RECHARGE_CLOSED_MESSAGE = "充值功能暂时关闭，请稍后再试或联系客服。"


class SubmissionControlPublic(BaseModel):
    paused: bool = False
    message: str = SUBMISSION_PAUSED_MESSAGE
    updatedAt: Optional[float] = None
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


class ConfirmUndeliveredPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    confirmedUndelivered: bool
    expectedUpdatedAt: float = Field(gt=0, allow_inf_nan=False)
    expectedCreditCost: int = Field(gt=0)
    expectedAccountId: str = Field(min_length=1, max_length=256)
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("confirmedUndelivered")
    @classmethod
    def require_confirmation(cls, confirmed: bool) -> bool:
        if not confirmed:
            raise ValueError("请先核实上游未交付原任务")
        return confirmed


class AdminSelfGrantResult(BaseModel):
    billing: BillingOverview
    transaction: CreditTransaction


class AdminUserGrantResult(BaseModel):
    user: PublicUser
    transaction: CreditTransaction


class AdminUserRoleUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "admin"]


class AdminUserRoleUpdateResult(BaseModel):
    user: PublicUser


class AgentSettings(BaseModel):
    jimengMode: str = Field(default="cli", max_length=16)
    jimengApiUrl: Optional[str] = Field(default=None, max_length=500)
    jimengModel: str = Field(default="seedance2.0fast", max_length=80)
    jimengRegion: str = Field(default="cn", max_length=16)
    updatedAt: Optional[float] = None

    @field_validator(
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
    jimengMode: str = Field(default="cli", max_length=16)
    jimengApiUrl: Optional[str] = Field(default=None, max_length=500)
    jimengModel: str = Field(default="seedance2.0fast", max_length=80)
    jimengRegion: str = Field(default="cn", max_length=16)

    @field_validator(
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
    jimengMode: str
    jimengApiUrl: Optional[str] = None
    jimengModel: str
    jimengRegion: str
    jimengCliAvailable: bool = False
    jimengTokenPoolConfigured: bool = False
    updatedAt: Optional[float] = None

ReasoningEffortLevel = Literal["off", "low", "high", "max"]
DirectorModelChoice = Literal["normal", "uncensored"]


class StudioAgentSettings(BaseModel):
    """Admin-saved settings for the AI assistant; None means "use the environment default"."""

    enabled: Optional[bool] = None
    deepseekApiKey: Optional[str] = Field(default=None, max_length=512)
    deepseekBaseUrl: Optional[str] = Field(default=None, max_length=300)
    deepseekModel: Optional[str] = Field(default=None, max_length=80)
    reasoningEffort: Optional[ReasoningEffortLevel] = None
    updatedAt: Optional[float] = None


class StudioAgentSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    # Empty keeps the stored key; the key is write-only and never returned.
    deepseekApiKey: Optional[str] = Field(default=None, max_length=512)
    clearApiKey: bool = False
    deepseekBaseUrl: str = Field(default="https://api.deepseek.com", max_length=300)
    deepseekModel: str = Field(default="deepseek-v4-flash", min_length=1, max_length=80)
    # None keeps the current level, so older admin clients do not reset it.
    reasoningEffort: Optional[ReasoningEffortLevel] = None

    @field_validator("deepseekApiKey", "deepseekBaseUrl", "deepseekModel", mode="before")
    @classmethod
    def strip_studio_agent_text(cls, value: Any) -> Any:
        return strip_text(value)


class StudioAgentSettingsPublic(BaseModel):
    enabled: bool
    apiKeySet: bool
    apiKeyHint: Optional[str] = None
    apiKeySource: Literal["admin", "environment", "none"]
    deepseekBaseUrl: str
    deepseekModel: str
    reasoningEffort: ReasoningEffortLevel
    updatedAt: Optional[float] = None


STUDIO_AGENT_INSTRUCTIONS_MIN_LENGTH = 20
STUDIO_AGENT_INSTRUCTIONS_MAX_LENGTH = 40000


class StudioAgentInstructionsStored(BaseModel):
    """The admin's own system prompt for the AI 导演 (absent means the built-in default)."""

    instructions: str = Field(max_length=STUDIO_AGENT_INSTRUCTIONS_MAX_LENGTH)
    # Hash of the built-in default when this was saved, to tell the admin the default moved on.
    defaultSha256: Optional[str] = Field(default=None, max_length=64)
    updatedAt: Optional[float] = None


class StudioAgentInstructionsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: str = Field(
        min_length=STUDIO_AGENT_INSTRUCTIONS_MIN_LENGTH,
        max_length=STUDIO_AGENT_INSTRUCTIONS_MAX_LENGTH,
    )

    @field_validator("instructions", mode="before")
    @classmethod
    def strip_instructions(cls, value: Any) -> Any:
        return strip_text(value)


class StudioAgentInstructionsPublic(BaseModel):
    instructions: str
    defaultInstructions: str
    isCustom: bool
    # True when the built-in default changed after the admin saved their own version.
    defaultChangedSinceSave: bool = False
    updatedAt: Optional[float] = None


class AgentCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A ceiling on the charge the caller has seen, never a client-set price.
    # Older clients may omit it. Zero requests a quote without a paid run.
    maxCreditCost: Optional[int] = Field(default=None, ge=0, strict=True)

    creationMode: Literal["single"] = "single"
    # Empty taskType keeps legacy clients working: it is inferred as
    # multimodal2video when imageIds is non-empty and text2video otherwise.
    taskType: AgentTaskType = ""
    idea: str = Field(default="", max_length=5000)
    directorStyle: str = Field(default="", max_length=500)
    duration: int = Field(default=5, ge=1, le=60)
    style: AgentStyle = "电影感"
    ratio: AgentRatio = "16:9"
    jimengModel: str = Field(default="", max_length=80)
    # resolution_type for image tasks / video_resolution for video tasks.
    resolution: str = Field(default="", max_length=16)
    generateNum: int = Field(default=1, ge=1, le=10)
    width: Optional[int] = Field(default=None, ge=1, le=8192)
    height: Optional[int] = Field(default=None, ge=1, le=8192)
    imageNames: List[ReferenceName] = Field(default_factory=list, max_length=50)
    imageRoles: List[ReferenceRole] = Field(default_factory=list, max_length=50)
    imageIds: List[ReferenceId] = Field(default_factory=list, max_length=50)
    videoNames: List[ReferenceName] = Field(default_factory=list, max_length=10)
    videoIds: List[ReferenceId] = Field(default_factory=list, max_length=10)
    audioNames: List[ReferenceName] = Field(default_factory=list, max_length=10)
    audioIds: List[ReferenceId] = Field(default_factory=list, max_length=10)
    transitionPrompts: List[str] = Field(default_factory=list, max_length=19)
    transitionDurations: List[float] = Field(default_factory=list, max_length=19)
    # Output folder (``folder:<id>``) the result is filed under in the history.
    folderKey: str = Field(default="", max_length=80)

    @field_validator("idea", "style", "ratio", "jimengModel", "resolution", "taskType", "folderKey", mode="before")
    @classmethod
    def strip_payload_text(cls, value: Any) -> Any:
        return strip_text(value)

    @field_validator(
        "imageNames",
        "imageRoles",
        "imageIds",
        "videoNames",
        "videoIds",
        "audioNames",
        "audioIds",
        "transitionPrompts",
        mode="before",
    )
    @classmethod
    def strip_payload_lists(cls, value: Any) -> Any:
        return strip_text_list(value)

    @model_validator(mode="after")
    def validate_model_envelope(self) -> "AgentCreatePayload":
        # Keep the original request limits for existing clients. The exact
        # task and model limits are enforced by dreamina_capabilities.
        if self.jimengModel not in {"zexi_happywan", "zexi_happywan-prime"}:
            if self.duration > 30:
                raise ValueError("该模型的视频时长不能超过 30 秒")
            if max(len(self.imageNames), len(self.imageRoles), len(self.imageIds)) > 30:
                raise ValueError("该模型最多支持 30 张参考图片")
        return self

    @model_validator(mode="after")
    def validate_transition_prompt_lengths(self) -> "AgentCreatePayload":
        for prompt in self.transitionPrompts:
            if len(prompt) > 2000:
                raise ValueError("单条转场提示词不能超过 2000 字")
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
    mediaType: str = "video"
    mediaUrls: List[str] = Field(default_factory=list)
    error: Optional[str] = None
    attempts: int = 0
    accountId: Optional[str] = None
    officialQueue: Optional[AgentOfficialQueueInfo] = None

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
    mediaType: str = "image"
    durationSeconds: Optional[float] = None


# Asset library categories. Assets saved before categories existed have none
# and are read as the default, characters.
LibraryCategory = Literal["character", "scene"]
LIBRARY_CATEGORIES = ("character", "scene")
DEFAULT_LIBRARY_CATEGORY = "character"


def normalize_library_category(value: Any) -> str:
    return value if value in LIBRARY_CATEGORIES else DEFAULT_LIBRARY_CATEGORY


class LibraryAsset(BaseModel):
    id: str
    name: str
    mediaType: str = "image"
    size: int = 0
    createdAt: float = 0.0
    category: LibraryCategory = DEFAULT_LIBRARY_CATEGORY
    thumbUrl: Optional[str] = None


class LibraryAssetRenamePayload(BaseModel):
    """Rename an asset and/or move it to another category."""
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    category: Optional[LibraryCategory] = None

    @model_validator(mode="after")
    def _require_change(self):
        if self.name is None and self.category is None:
            raise ValueError("name or category is required")
        return self


class LibraryAssetOrderPayload(BaseModel):
    """The new order of one category; listed assets are moved into it."""
    model_config = ConfigDict(extra="forbid")

    category: LibraryCategory
    ids: List[Annotated[str, Field(min_length=1, max_length=64)]] = Field(max_length=1000)

class AgentRunAutoRetry(BaseModel):
    enabled: bool = False
    revision: Optional[int] = Field(default=None, exclude_if=lambda value: value is None)
    stopped: bool = Field(default=False, exclude_if=lambda stopped: not stopped)
    canStart: bool = False
    attempts: int = 0
    error: Optional[str] = None


class AgentRunAutoRetryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    expectedRevision: Optional[int] = Field(None, strict=True, ge=0)


class AgentRun(BaseModel):
    id: str
    userId: str
    userEmail: str
    status: str = "queued"
    stage: str = "queued"
    progress: int = 0
    # Keep this permissive only so historical records remain readable after
    creationMode: str = "single"
    # Empty taskType means a legacy record: multimodal2video when imageIds is
    # non-empty, text2video otherwise.
    taskType: str = ""
    idea: str
    duration: int
    style: str
    ratio: str
    jimengModel: str = "seedance2.0fast"
    resolution: str = ""
    generateNum: int = 1
    width: Optional[int] = None
    height: Optional[int] = None
    mediaType: str = "video"
    estimatedCreditCost: int = 0
    creditCost: int = 0
    creditChargedAt: Optional[float] = None
    creditRefundedAt: Optional[float] = None
    creditRefund: int = 0
    generationStartedAt: Optional[float] = None
    # Typical seconds from generation start to result; drives the simulated progress bar.
    expectedGenerationSeconds: Optional[int] = None
    imageNames: List[str] = Field(default_factory=list)
    imageRoles: List[str] = Field(default_factory=list)
    imageIds: List[str] = Field(default_factory=list)
    videoNames: List[str] = Field(default_factory=list)
    videoIds: List[str] = Field(default_factory=list)
    audioNames: List[str] = Field(default_factory=list)
    audioIds: List[str] = Field(default_factory=list)
    transitionPrompts: List[str] = Field(default_factory=list)
    transitionDurations: List[float] = Field(default_factory=list)
    scenes: List[AgentRunScene] = Field(default_factory=list)
    finalVideoUrl: Optional[str] = None
    previewUrl: Optional[str] = None
    error: Optional[str] = None
    idempotencyKey: Optional[str] = None
    folderKey: Optional[str] = None
    autoRetryRootId: Optional[str] = None
    autoRetry: Optional[AgentRunAutoRetry] = None
    # Follow-up services (样片转正片 / 视频超分): the finished run they were
    # created from, and the upscale version (fast / standard / cinema).
    sourceRunId: Optional[str] = None
    upscaleMode: str = ""
    queue: Optional[AgentQueueInfo] = None
    officialQueue: Optional[AgentQueueInfo] = None
    upstreamOfficialQueue: Optional[AgentQueueInfo] = None
    createdAt: float
    updatedAt: float

class FollowUpCreatePayload(BaseModel):
    """样片转正片 (finalize) or 视频超分 (upscale) on a finished video run."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["finalize", "upscale"]
    maxCreditCost: Optional[int] = Field(default=None, ge=0, strict=True)
    # Upscale only: target resolution and version (fast / standard / cinema).
    resolution: str = Field(default="", max_length=16)
    mode: str = Field(default="", max_length=16)


class UploadedReference(BaseModel):
    id: str
    userId: str
    name: str
    path: str
    sizeBytes: int = 0
    contentSha256: Optional[str] = None
    uploadKey: Optional[str] = None
    uploadScope: Optional[str] = None
    # image / video / audio; historical records default to image.
    mediaType: str = "image"
    # Saved in the user's asset library: kept until the user removes it.
    inLibrary: bool = False
    # Asset library category ("character" / "scene"); None on assets saved
    # before categories existed, which read as "character".
    libraryCategory: Optional[str] = None
    # Position within the category once the user has reordered it. None sorts
    # first (newest first), so fresh uploads appear at the top.
    libraryOrder: Optional[int] = None
    # Probed duration in seconds for MP4 / MOV videos (None when unknown).
    durationSeconds: Optional[float] = None


class HistoryFolderCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)


class HistoryGroupRenamePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=160)
    name: str = Field(min_length=1, max_length=60)


class HistoryMovePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runIds: List[str] = Field(min_length=1, max_length=100)
    folderKey: str = Field(min_length=1, max_length=80)


# ---------- personal centre ----------

CREATION_DEFAULT_TASK_TYPES = (
    "text2video", "image2video", "multimodal2video", "frames2video", "multiframe2video",
    "text2image", "image2image", "image_upscale",
)
_MODEL_ID = re.compile(r"^(?:[A-Za-z0-9_.:-]{1,64}|zexi_sd2\.5-速抛)$")
_RATIO = re.compile(r"^(?:\d{1,2}:\d{1,2})?$")
_RESOLUTION = re.compile(r"^[0-9A-Za-z]{0,8}$")
_FOLDER_KEY = re.compile(r"^folder:[A-Za-z0-9_-]{1,64}$")


class CreationDefaults(BaseModel):
    """What a new creation starts with: on a new device, and after 清空."""
    model_config = ConfigDict(extra="ignore")

    taskType: str = "text2video"
    model: Optional[str] = None
    ratio: str = "16:9"
    resolution: str = "720p"
    duration: int = Field(default=5, ge=1, le=60)
    folderKey: str = "folder:unfiled"

    @field_validator("taskType")
    @classmethod
    def known_task_type(cls, value: str) -> str:
        if value not in CREATION_DEFAULT_TASK_TYPES:
            raise ValueError("不支持的创作方式")
        return value

    @field_validator("model")
    @classmethod
    def model_id(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        if not _MODEL_ID.fullmatch(value):
            raise ValueError("模型标识无效")
        return value

    @field_validator("ratio")
    @classmethod
    def ratio_format(cls, value: str) -> str:
        if not _RATIO.fullmatch(value):
            raise ValueError("画幅格式无效")
        return value

    @field_validator("resolution")
    @classmethod
    def resolution_format(cls, value: str) -> str:
        if not _RESOLUTION.fullmatch(value):
            raise ValueError("分辨率格式无效")
        return value

    @field_validator("folderKey")
    @classmethod
    def folder_key(cls, value: str) -> str:
        if not _FOLDER_KEY.fullmatch(value):
            raise ValueError("输出文件夹无效")
        return value


DEFAULT_FRAME_IMAGE_MODEL = "5.5"


class DirectorDefaults(BaseModel):
    """Optional defaults for the director's video shots and visual style."""
    taskType: Optional[str] = None
    model: Optional[str] = Field(default=None, pattern=_MODEL_ID.pattern)
    ratio: Optional[str] = Field(default=None, pattern=_RATIO.pattern)
    resolution: Optional[str] = Field(default=None, pattern=_RESOLUTION.pattern)
    duration: Optional[int] = Field(default=None, ge=1, le=60)
    frameImageModel: str = DEFAULT_FRAME_IMAGE_MODEL
    style: str = Field(default="", max_length=500)

    @field_validator("taskType")
    @classmethod
    def video_task_type(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and (value not in CREATION_DEFAULT_TASK_TYPES or not value.endswith("video")):
            raise ValueError("不支持的分镜生成方式")
        return value

    @field_validator("frameImageModel")
    @classmethod
    def frame_image_model(cls, value: str) -> str:
        if value not in task_models("text2image") or value not in task_models("image2image"):
            raise ValueError("不支持的首尾帧生图模型")
        return value


class NotificationPreferences(BaseModel):
    """Which optional notices the user receives. Announcements always arrive."""
    model_config = ConfigDict(extra="ignore")

    taskCompleted: bool = True
    taskFailed: bool = True
    lowBalance: bool = True


LOW_BALANCE_DEFAULT_THRESHOLD = 100


class AccountSettings(BaseModel):
    creationDefaults: CreationDefaults = Field(default_factory=CreationDefaults)
    directorDefaults: DirectorDefaults = Field(default_factory=DirectorDefaults)
    notifications: NotificationPreferences = Field(default_factory=NotificationPreferences)
    lowBalanceThreshold: int = Field(default=LOW_BALANCE_DEFAULT_THRESHOLD, ge=0, le=1_000_000)


class AccountSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    creationDefaults: Optional[CreationDefaults] = None
    directorDefaults: Optional[DirectorDefaults] = None
    notifications: Optional[NotificationPreferences] = None
    lowBalanceThreshold: Optional[int] = Field(default=None, ge=0, le=1_000_000)


class LoginEvent(BaseModel):
    id: str
    method: str
    ip: str
    userAgent: str
    createdAt: float


class UsageCounts(BaseModel):
    videos: int = 0
    images: int = 0
    creditsSpent: int = 0


class StorageUsage(BaseModel):
    libraryBytes: int = 0
    libraryCount: int = 0
    libraryLimitBytes: int
    libraryLimitCount: int


class AccountUsage(BaseModel):
    monthStart: float
    month: UsageCounts
    total: UsageCounts
    storage: StorageUsage


class HistoryDeletePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runIds: List[Annotated[str, Field(min_length=1, max_length=160)]] = Field(min_length=1)
    groupKey: str = Field(min_length=1, max_length=160)

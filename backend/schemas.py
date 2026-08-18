"""Pydantic models and request/response schemas for the Dreamina Studio API."""
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

try:
    from .billing import BillingOverview, CreditTransaction, FIRST_REGISTER_BONUS_CREDITS, RechargePackage
except ImportError:  # pragma: no cover - flat layout fallback
    from billing import BillingOverview, CreditTransaction, FIRST_REGISTER_BONUS_CREDITS, RechargePackage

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
    tokenVersion: int = 0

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


class AdminNotificationSendPayload(BaseModel):
    audience: Literal["user", "all"] = "user"
    recipientUserId: Optional[str] = Field(default=None, max_length=128)
    title: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=2000)
    idempotencyKey: str = Field(
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )

    @field_validator("recipientUserId", "title", "message", "idempotencyKey", mode="before")
    @classmethod
    def strip_admin_notification_text(cls, value: Any) -> Any:
        return strip_text(value)

    @model_validator(mode="after")
    def require_recipient_for_user_audience(self) -> "AdminNotificationSendPayload":
        if self.audience == "user" and not self.recipientUserId:
            raise ValueError("指定用户通知必须选择接收用户")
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


class AdminSelfGrantResult(BaseModel):
    billing: BillingOverview
    transaction: CreditTransaction


class AdminUserGrantResult(BaseModel):
    user: PublicUser
    transaction: CreditTransaction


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

class AgentCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    creationMode: Literal["single"] = "single"
    idea: str = Field(min_length=1, max_length=5000)
    duration: int = Field(default=5, ge=5, le=15)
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
        if not 5 <= self.duration <= 15:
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
    # Keep this permissive only so historical records remain readable after
    creationMode: str = "single"
    idea: str
    duration: int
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
    scenes: List[AgentRunScene] = Field(default_factory=list)
    finalVideoUrl: Optional[str] = None
    error: Optional[str] = None
    idempotencyKey: Optional[str] = None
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


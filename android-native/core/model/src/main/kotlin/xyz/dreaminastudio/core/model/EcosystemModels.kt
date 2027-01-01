package xyz.dreaminastudio.core.model

import java.net.URI
import java.util.Locale
import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

// ==========================================
// Asset Library
// ==========================================

@Serializable
enum class LibraryCategory(val raw: String, val label: String) {
    @SerialName("character")
    CHARACTER("character", "角色"),

    @SerialName("scene")
    SCENE("scene", "场景");

    companion object {
        fun fromRaw(raw: String?): LibraryCategory =
            if (raw == SCENE.raw) SCENE else CHARACTER
    }
}

@Serializable
data class LibraryAsset(
    val id: String,
    val name: String,
    val mediaType: String = "image",
    val size: Long = 0L,
    val createdAt: Double = 0.0,
    val category: LibraryCategory = LibraryCategory.CHARACTER,
    val thumbUrl: String? = null,
)

@Serializable
data class LibraryAssetRenamePayload(
    val name: String? = null,
    val category: LibraryCategory? = null,
)

@Serializable
data class LibraryAssetOrderPayload(
    val category: LibraryCategory,
    val ids: List<String>,
)

// ==========================================
// Studio Inspiration
// ==========================================

@Serializable
data class InspirationConfig(
    val searchAvailable: Boolean = false,
    val searchProvider: String = "",
    val analysisAvailable: Boolean = false,
    val analysisProvider: String = "",
    val linkAvailable: Boolean = false,
    val bilibiliDownloadAvailable: Boolean = false,
    val videoAvailable: Boolean = false,
    val maxVideoSeconds: Int = 120,
    val maxVideoBytes: Long = 104_857_600L,
)

@Serializable
data class InspirationCandidate(
    val url: String = "",
    val title: String = "",
    val publishedAt: String? = null,
)

/**
 * Mirrors backend `studio_inspiration.AnalysisInput` (extra="forbid", exact 8 fields).
 */
@Serializable
data class InspirationAnalysisInput(
    val referenceId: String = "",
    val sourceUrl: String = "",
    val characters: String = "",
    val creativeDirection: String = "",
    val transcript: String = "",
    val audienceNotes: String = "",
    val allowAnalysis: Boolean = false,
    val analysisProvider: String = "",
)

@Serializable
data class InspirationSegment(
    val start: Double = 0.0,
    val end: Double = 0.0,
    val beat: String = "",
    val dialogue: String = "",
    val screenText: String = "",
    val uncertainty: String = "",
)

@Serializable
data class InspirationInsight(
    val at: Double? = null,
    val observation: String = "",
    val hypothesis: String = "",
    val audienceEvidence: String = "",
)

@Serializable
data class InspirationIdea(
    val title: String = "",
    val premise: String = "",
    val opening: String = "",
    val interaction: String = "",
    val ending: String = "",
    val borrow: String = "",
)

@Serializable
data class InspirationReportContent(
    val title: String = "",
    val summary: String = "",
    val timeline: List<InspirationSegment> = emptyList(),
    val insights: List<InspirationInsight> = emptyList(),
    val ideas: List<InspirationIdea> = emptyList(),
    val duration: Double? = null,
    val coverage: String? = null,
    val hasAudio: Boolean = false,
    val speechSource: String? = null,
    val sourceDownloaded: Boolean = false,
    val audienceBasis: String? = null,
    val analysisProvider: String? = null,
    val warnings: List<String> = emptyList(),
)

@Serializable
data class InspirationReportRecord(
    val id: String,
    val status: String = "queued",
    val title: String = "",
    val createdAt: Double = 0.0,
    val sourceUrl: String = "",
    val error: String? = null,
    val stage: String? = null,
    val referenceId: String = "",
    val characters: String = "",
    val creativeDirection: String = "",
    val audienceNotes: String = "",
    val report: InspirationReportContent? = null,
)

@Serializable
data class InspirationBriefDraft(
    val ideaIndex: Int? = null,
    val characters: String = "",
    val direction: String = "",
    val notes: String = "",
    val referenceIds: List<String> = emptyList(),
)

/**
 * Extracts and normalizes supported Bilibili / Douyin single-video links from raw URLs
 * or pasted share copy, mirroring `backend/studio_inspiration.py`.
 */
object ShareLinkExtractor {
    private val SUPPORTED_HOSTS = setOf(
        "www.bilibili.com",
        "bilibili.com",
        "m.bilibili.com",
        "b23.tv",
        "www.douyin.com",
        "douyin.com",
        "v.douyin.com",
    )
    private val SHORT_HOSTS = setOf("b23.tv", "v.douyin.com")
    private val SHORT_PATH_REGEX = Regex("^/[A-Za-z0-9]+/?$")
    private val BILIBILI_VIDEO_PATH_REGEX = Regex("^/video/(?:BV[A-Za-z0-9]+|av\\d+)/?$")
    private val DOUYIN_VIDEO_PATH_REGEX = Regex("^/video/\\d+/?$")
    private val WHITESPACE_REGEX = Regex("\\s")
    private val SHARE_URL_REGEX = Regex(
        """https?://[^\s<>"'`()\[\]{}（）【】《》〈〉「」『』“”‘’，。！？；：、]+""",
        RegexOption.IGNORE_CASE,
    )
    private val SHARE_URL_SUFFIX_REGEX = Regex(
        """^(https?://[^/?#]+/[a-z0-9/_-]+)[\u3400-\u9fff\x{1F000}-\x{1FAFF}].*$""",
        RegexOption.IGNORE_CASE,
    )

    fun extractSupportedVideoUrl(raw: String): String? {
        if (raw.isEmpty()) return null
        if (!WHITESPACE_REGEX.containsMatchIn(raw)) {
            normalizeSupportedUrl(raw)?.let { return it }
        }
        for (match in SHARE_URL_REGEX.findAll(raw)) {
            var candidate = match.value.trimEnd('.', ',', ';', '!')
            // Strip app share instructions glued directly after the video path.
            candidate = SHARE_URL_SUFFIX_REGEX.replace(candidate, "$1")
            normalizeSupportedUrl(candidate)?.let { return it }
        }
        return null
    }

    private fun normalizeSupportedUrl(value: String): String? {
        if (value.isEmpty()) return null
        val uri = runCatching { URI(value) }.getOrNull() ?: return null
        val scheme = uri.scheme?.lowercase(Locale.US) ?: return null
        if (scheme != "http" && scheme != "https") return null
        val host = uri.rawAuthority?.lowercase(Locale.US) ?: return null
        if (host !in SUPPORTED_HOSTS) return null
        val path = uri.rawPath ?: return null

        return when {
            host in SHORT_HOSTS -> {
                if (SHORT_PATH_REGEX.matches(path)) {
                    "https://$host${path.trimEnd('/')}/"
                } else {
                    null
                }
            }

            host.endsWith("bilibili.com") && BILIBILI_VIDEO_PATH_REGEX.matches(path) -> {
                val part = extractQueryParam(uri.rawQuery, "p")
                val suffix = if (!part.isNullOrEmpty() && part.all { it in '0'..'9' }) {
                    "?p=$part"
                } else {
                    ""
                }
                "https://www.bilibili.com${path.trimEnd('/')}/$suffix"
            }

            host.endsWith("douyin.com") && DOUYIN_VIDEO_PATH_REGEX.matches(path) -> {
                "https://www.douyin.com${path.trimEnd('/')}"
            }

            else -> null
        }
    }

    private fun extractQueryParam(rawQuery: String?, key: String): String? {
        if (rawQuery.isNullOrEmpty()) return null
        for (pair in rawQuery.split('&')) {
            val eqIdx = pair.indexOf('=')
            val paramName = if (eqIdx >= 0) pair.substring(0, eqIdx) else pair
            if (paramName == key) {
                return if (eqIdx >= 0) pair.substring(eqIdx + 1) else ""
            }
        }
        return null
    }
}

// ==========================================
// Billing & Recharge
// ==========================================

@Serializable
data class RechargePackage(
    val id: String,
    val label: String,
    val credits: Int,
    val priceCny: Double,
    val originalPriceCny: Double? = null,
    val firstPurchaseOnly: Boolean = false,
    val enabled: Boolean = true,
    val purchaseUrl: String? = null,
    val badge: String? = null,
)

@Serializable
data class CreditTransaction(
    val id: String,
    val userId: String,
    val userEmail: String = "",
    val type: String,
    val amount: Int,
    val balanceAfter: Int,
    val description: String = "",
    val createdAt: Double = 0.0,
    val packageId: String? = null,
    val runId: String? = null,
    val priceCny: Double? = null,
    val originalPriceCny: Double? = null,
)

@Serializable
data class BillingOverview(
    val balance: Int = 0,
    val workspacePetAwake: Boolean = false,
    val firstRechargeAvailable: Boolean = false,
    val firstTrialCheckoutAvailable: Boolean = false,
    val pricing: GenerationPricingResponse = GenerationPricingResponse(),
    val packages: List<RechargePackage> = emptyList(),
    val redeemRechargeEnabled: Boolean = false,
    val rechargeProductUrls: Map<String, String> = emptyMap(),
    val transactions: List<CreditTransaction> = emptyList(),
)

@Serializable
data class RechargeCodeInput(
    val code: String,
)

@Serializable
data class RechargeCodeResult(
    val billing: BillingOverview,
    val transaction: CreditTransaction,
    val alreadyRedeemed: Boolean = false,
)

@Serializable
data class FirstTrialCheckout(
    val productUrl: String,
    val purchasePass: String,
    val credits: Int,
    val priceFen: Int,
)

// ==========================================
// Notifications & Site Banner
// ==========================================

@Serializable
data class NotificationRecord(
    val id: String,
    val eventKey: String = "",
    val recipientUserId: String = "",
    val type: String = "",
    val severity: String = "info",
    val title: String = "",
    val message: String = "",
    val actionPath: String? = null,
    val actionLabel: String? = null,
    val entityId: String? = null,
    val createdAt: Double = 0.0,
    val readAt: Double? = null,
)

@Serializable
data class SiteBannerRecord(
    val id: String,
    val eventKey: String = "",
    val recipientUserId: String = "",
    val type: String = "",
    val severity: String = "info",
    val title: String = "",
    val message: String = "",
    val actionPath: String? = null,
    val actionLabel: String? = null,
    val entityId: String? = null,
    val createdAt: Double = 0.0,
    val readAt: Double? = null,
    val bannerColor: String? = null,
)

@Serializable
data class ReadAllNotificationsResponse(
    val updated: Int = 0,
)

// ==========================================
// Account, Usage, Profile & MFA
// ==========================================

@Serializable
data class CreationDefaults(
    val taskType: String = "text2video",
    val model: String? = null,
    val ratio: String = "16:9",
    val resolution: String = "720p",
    val duration: Int = 5,
    val folderKey: String = "folder:unfiled",
)

@Serializable
data class DirectorDefaults(
    val taskType: String? = null,
    val model: String? = null,
    val ratio: String? = null,
    val resolution: String? = null,
    val duration: Int? = null,
    val frameImageModel: String = "5.5",
    val style: String = "",
)

@Serializable
data class NotificationPreferences(
    val taskCompleted: Boolean = true,
    val taskFailed: Boolean = true,
    val lowBalance: Boolean = true,
)

@Serializable
data class AccountSettings(
    val creationDefaults: CreationDefaults = CreationDefaults(),
    val directorDefaults: DirectorDefaults = DirectorDefaults(),
    val notifications: NotificationPreferences = NotificationPreferences(),
    val lowBalanceThreshold: Int = 100,
    val supportsNotificationPatch: Boolean = false,
) {
    fun profileUpdate(
        creationDefaults: CreationDefaults? = null,
        notifications: NotificationPreferences = this.notifications,
        lowBalanceThreshold: Int = this.lowBalanceThreshold,
    ) = AccountSettingsUpdate(
        creationDefaults = creationDefaults?.takeIf { it != this.creationDefaults },
        notifications = notifications.takeIf { it != this.notifications }?.let { edited ->
            // Older servers replace the whole group and default missing switches to true.
            NotificationPreferencesUpdate(
                taskCompleted = edited.taskCompleted.takeIf { !supportsNotificationPatch || it != this.notifications.taskCompleted },
                taskFailed = edited.taskFailed.takeIf { !supportsNotificationPatch || it != this.notifications.taskFailed },
                lowBalance = edited.lowBalance.takeIf { !supportsNotificationPatch || it != this.notifications.lowBalance },
            )
        },
        lowBalanceThreshold = lowBalanceThreshold.takeIf { it != this.lowBalanceThreshold },
    )
}

// DreaminaJson encodes defaults globally. PATCH must omit untouched groups.
@OptIn(ExperimentalSerializationApi::class)
@Serializable
data class NotificationPreferencesUpdate(
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val taskCompleted: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val taskFailed: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val lowBalance: Boolean? = null,
)

@OptIn(ExperimentalSerializationApi::class)
@Serializable
data class AccountSettingsUpdate(
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val creationDefaults: CreationDefaults? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val directorDefaults: DirectorDefaults? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val notifications: NotificationPreferencesUpdate? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val lowBalanceThreshold: Int? = null,
)

@Serializable
data class LoginEvent(
    val id: String,
    val method: String = "",
    val ip: String = "",
    val userAgent: String = "",
    val createdAt: Double = 0.0,
)

@Serializable
data class UsageCounts(
    val videos: Int = 0,
    val images: Int = 0,
    val creditsSpent: Int = 0,
)

@Serializable
data class StorageUsage(
    val libraryBytes: Long = 0L,
    val libraryCount: Int = 0,
    val libraryLimitBytes: Long = 0L,
    val libraryLimitCount: Int = 0,
)

@Serializable
data class AccountUsage(
    val monthStart: Double = 0.0,
    val month: UsageCounts = UsageCounts(),
    val total: UsageCounts = UsageCounts(),
    val storage: StorageUsage = StorageUsage(),
)

@Serializable
data class ProfileUpdatePayload(
    val name: String? = null,
    val currentPassword: String? = null,
    val newPassword: String? = null,
)

@Serializable
data class MfaStatusResponse(
    val enabled: Boolean = false,
    val recoveryRemaining: Int = 0,
    val requiredForRole: Boolean = false,
)

@Serializable
data class MfaSetupResponse(
    val secret: String = "",
    val otpauthUri: String = "",
    val recoveryCodes: List<String> = emptyList(),
)

@Serializable
data class TotpConfirmPayload(
    val code: String,
)

@Serializable
data class TotpDisablePayload(
    val password: String,
    val code: String,
)

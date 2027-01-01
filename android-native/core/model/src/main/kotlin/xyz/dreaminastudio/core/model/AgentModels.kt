package xyz.dreaminastudio.core.model

import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
enum class MediaKind(val raw: String, val label: String) {
    @SerialName("video")
    VIDEO("video", "视频"),

    @SerialName("image")
    IMAGE("image", "图片");

    companion object {
        fun fromRaw(raw: String?): MediaKind =
            if (raw.equals("image", ignoreCase = true)) IMAGE else VIDEO
    }
}

@Serializable
enum class AgentTaskType(
    val raw: String,
    val label: String,
    val kind: MediaKind,
) {
    @SerialName("text2video")
    TEXT2VIDEO("text2video", "文生视频", MediaKind.VIDEO),

    @SerialName("image2video")
    IMAGE2VIDEO("image2video", "图生视频", MediaKind.VIDEO),

    @SerialName("multimodal2video")
    MULTIMODAL2VIDEO("multimodal2video", "全能参考", MediaKind.VIDEO),

    @SerialName("frames2video")
    FRAMES2VIDEO("frames2video", "首尾帧", MediaKind.VIDEO),

    @SerialName("multiframe2video")
    MULTIFRAME2VIDEO("multiframe2video", "智能多帧", MediaKind.VIDEO),

    @SerialName("text2image")
    TEXT2IMAGE("text2image", "文生图", MediaKind.IMAGE),

    @SerialName("image2image")
    IMAGE2IMAGE("image2image", "图生图", MediaKind.IMAGE),

    @SerialName("image_upscale")
    IMAGE_UPSCALE("image_upscale", "图片放大", MediaKind.IMAGE);

    companion object {
        fun fromRaw(raw: String?): AgentTaskType? =
            entries.firstOrNull { it.raw == raw }

        fun isFollowUpTaskType(raw: String?): Boolean =
            raw in CreationEngine.followUpTaskLabels
    }
}

@Serializable
data class AgentCreatePayload(
    val maxCreditCost: Int = 0,
    val creationMode: String = "single",
    val taskType: String = "",
    val idea: String = "",
    val directorStyle: String = "",
    val duration: Int = 5,
    val style: String = "电影感",
    val ratio: String = "16:9",
    val jimengModel: String = "",
    val resolution: String = "",
    val generateNum: Int = 1,
    val width: Int? = null,
    val height: Int? = null,
    val imageNames: List<String> = emptyList(),
    val imageRoles: List<String> = emptyList(),
    val imageIds: List<String> = emptyList(),
    val videoNames: List<String> = emptyList(),
    val videoIds: List<String> = emptyList(),
    val audioNames: List<String> = emptyList(),
    val audioIds: List<String> = emptyList(),
    val transitionPrompts: List<String> = emptyList(),
    val transitionDurations: List<Double> = emptyList(),
    val folderKey: String = "",
)

@Serializable
data class AgentOfficialQueueInfo(
    val submitId: String = "",
    val status: String = "",
    val tasksAhead: Int? = null,
    val position: Int? = null,
    val total: Int? = null,
    val estimatedWaitSeconds: Int? = null,
    val updatedAt: Double? = null,
)

@Serializable
data class AgentRunScene(
    val id: String = "",
    val number: String = "",
    val time: String = "",
    val title: String = "",
    val prompt: String = "",
    val duration: Int = 0,
    val status: String = "queued",
    val progress: Int = 0,
    val videoUrl: String? = null,
    val mediaType: String = "video",
    val mediaUrls: List<String> = emptyList(),
    val error: String? = null,
    val attempts: Int = 0,
    val accountId: String? = null,
    val officialQueue: AgentOfficialQueueInfo? = null,
)

@Serializable
data class AgentQueueInfo(
    val phase: String = "",
    val status: String = "",
    val source: String = "studio",
    val position: Int? = null,
    val total: Int? = null,
    val tasksAhead: Int? = null,
    val usersAhead: Int? = null,
    val usersTotal: Int? = null,
    val furthestTasksAhead: Int? = null,
    val runQueued: Int = 0,
    val runActive: Int = 0,
    val runRetrying: Int = 0,
    val concurrency: Int? = null,
    val estimatedWaitSeconds: Int? = null,
    val estimatedTaskSeconds: Int? = null,
    val updatedAt: Double = 0.0,
)

@Serializable
data class AgentRunAutoRetry(
    val enabled: Boolean = false,
    val stopped: Boolean = false,
    val canStart: Boolean = false,
    val attempts: Int = 0,
    val error: String? = null,
    val revision: Long? = null,
)

@OptIn(ExperimentalSerializationApi::class)
@Serializable
data class AgentRunAutoRetryUpdate(
    val enabled: Boolean,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    val expectedRevision: Long? = null,
)

@Serializable
data class AgentRun(
    val id: String = "",
    val userId: String = "",
    val userEmail: String = "",
    val status: String = "queued",
    val stage: String = "queued",
    val progress: Int = 0,
    val creationMode: String = "single",
    val taskType: String = "",
    val idea: String = "",
    val duration: Int = 0,
    val style: String = "",
    val ratio: String = "",
    val jimengModel: String = "seedance2.0fast",
    val resolution: String = "",
    val generateNum: Int = 1,
    val width: Int? = null,
    val height: Int? = null,
    val mediaType: String = "video",
    val estimatedCreditCost: Int = 0,
    val creditCost: Int = 0,
    val creditChargedAt: Double? = null,
    val creditRefundedAt: Double? = null,
    val creditRefund: Int = 0,
    val generationStartedAt: Double? = null,
    val expectedGenerationSeconds: Int? = null,
    val imageNames: List<String> = emptyList(),
    val imageRoles: List<String> = emptyList(),
    val imageIds: List<String> = emptyList(),
    val videoNames: List<String> = emptyList(),
    val videoIds: List<String> = emptyList(),
    val audioNames: List<String> = emptyList(),
    val audioIds: List<String> = emptyList(),
    val transitionPrompts: List<String> = emptyList(),
    val transitionDurations: List<Double> = emptyList(),
    val scenes: List<AgentRunScene> = emptyList(),
    val finalVideoUrl: String? = null,
    val error: String? = null,
    val idempotencyKey: String? = null,
    val folderKey: String? = null,
    val autoRetryRootId: String? = null,
    val autoRetry: AgentRunAutoRetry? = null,
    val sourceRunId: String? = null,
    val upscaleMode: String = "",
    val queue: AgentQueueInfo? = null,
    val officialQueue: AgentQueueInfo? = null,
    val upstreamOfficialQueue: AgentQueueInfo? = null,
    val createdAt: Double = 0.0,
    val updatedAt: Double = 0.0,
    val previewUrl: String? = null,
    val summaryOnly: Boolean = false,
    val retryPending: Boolean = false,
) {
    val displayError: String?
        get() = generationErrorForDisplay(error, creditRefund)
}

private val generationDiagnostics = Regex(
    """\{\s*(?:"|$)|\[\s*[{"]|\b(?:log_?id|request_?id|submit_?id|invocation_?id)\s*[:=]|api error:|traceback\b""",
    RegexOption.IGNORE_CASE,
)

fun generationErrorForDisplay(error: String?, creditRefund: Int = 0): String? {
    val raw = error?.trim()?.takeIf { it.isNotEmpty() } ?: return null
    val summary = generationDiagnostics.split(raw, limit = 2).first().trim().trimEnd('(', '（', ',', '，')
    val text = when {
        raw.contains("AigcComplianceConfirmationRequired", ignoreCase = true) ||
            summary.contains("尚未完成 AIGC 合规确认") -> "生成服务暂时不可用，请稍后重试。"
        summary.contains("视频编辑任务") && summary.contains("adaptive", ignoreCase = true) ->
            "视频编辑需要沿用原视频的比例和时长，请确认待编辑的视频后重试。"
        summary.isBlank() -> "任务生成失败，请稍后重试。"
        summary.length > 240 -> summary.take(239).trimEnd() + "…"
        else -> summary
    }
    return if (creditRefund > 0 && !text.contains("退回")) {
        val separator = if (text.last() in "。！？") "" else "。"
        "$text${separator}已退回 $creditRefund 积分。"
    } else text
}

@Serializable
data class AgentUploadResponse(
    val id: String,
    val name: String,
    val mediaType: String = "image",
    val durationSeconds: Double? = null,
)

@Serializable
data class MaxFileBytes(
    val image: Long = 10L * 1024L * 1024L,
    val video: Long = 100L * 1024L * 1024L,
    val audio: Long = 20L * 1024L * 1024L,
)

@Serializable
data class UploadPolicyResponse(
    val maxFileBytes: MaxFileBytes = MaxFileBytes(),
    val maxTotalBytes: Long = 0L,
    val maxReferences: Int = 0,
    val maxLibraryAssets: Int = 0,
    val maxLibraryBytes: Long = 0L,
)

@Serializable
data class HistoryCounts(
    val completed: Int = 0,
    val active: Int = 0,
    val failed: Int = 0,
    val all: Int = 0,
    val single: Int = 0,
    val director: Int = 0,
)

@Serializable
data class HistoryPlanShotSummary(
    val index: Int = 0,
    val title: String? = null,
)

@Serializable
data class HistoryPlanSummary(
    val actionId: String = "",
    val conversationId: String? = null,
    val conversationTitle: String? = null,
    val title: String? = null,
    val createdAt: Double = 0.0,
    val shots: List<HistoryPlanShotSummary> = emptyList(),
)

@Serializable
data class HistoryGroup(
    val id: String = "",
    val kind: String = "folder",
    val title: String = "",
    val time: Double = 0.0,
    val summaryOnly: Boolean = true,
    val shotCount: Int = 0,
    val counts: HistoryCounts = HistoryCounts(),
    val covers: List<AgentRun> = emptyList(),
    val runs: List<AgentRun> = emptyList(),
    val plans: List<HistoryPlanSummary> = emptyList(),
    val downloadCount: Int = 0,
    val renamed: Boolean = false,
    val system: Boolean = false,
    val conversationId: String? = null,
)

@Serializable
data class HistoryPageResponse(
    val items: List<HistoryGroup> = emptyList(),
    val nextCursor: String? = null,
    val counts: HistoryCounts = HistoryCounts(),
    val total: Int = 0,
)

@Serializable
data class HistoryGroupDetailResponse(
    val kind: String = "folder",
    val title: String? = null,
    val system: Boolean = false,
    val total: Int = 0,
    val counts: HistoryCounts? = null,
    val time: Double? = null,
    val runs: List<AgentRun> = emptyList(),
    val plans: List<HistoryPlanSummary> = emptyList(),
)

@Serializable
data class HistoryFolderCreatePayload(
    val name: String,
)

@Serializable
data class HistoryGroupRenamePayload(
    val key: String,
    val name: String,
)

@Serializable
data class HistoryMovePayload(
    val runIds: List<String>,
    val folderKey: String,
)

@Serializable
data class HistoryDeletePayload(
    val runIds: List<String>,
    val groupKey: String,
)

@Serializable
data class OutputFolder(
    val key: String = "",
    val name: String = "",
    val runCount: Int = 0,
    val lastUsedAt: Double? = null,
    val createdAt: Double? = null,
    val system: Boolean = false,
)

@Serializable
data class OutputFoldersResponse(
    val folders: List<OutputFolder> = emptyList(),
    val unfiledKey: String = "folder:unfiled",
)

@Serializable
data class RenameGroupResponse(
    val key: String = "",
    val name: String = "",
)

@Serializable
data class MoveRunsResponse(
    val moved: Int = 0,
    val folderKey: String = "",
)

@Serializable
data class DeleteHistoryRunsResponse(
    val deleted: Int = 0,
    val runIds: List<String> = emptyList(),
)

@Serializable
data class DeleteFolderResponse(
    val moved: Int = 0,
)

@Serializable
data class FollowUpQuoteResponse(
    val resolution: String = "",
    val mode: String = "",
    val credits: Int = 0,
)

@Serializable
data class FollowUpCreatePayload(
    val kind: String,
    val resolution: String = "",
    val mode: String = "",
    val maxCreditCost: Int = 0,
)

data class UploadedReferenceItem(
    val localKey: String,
    val id: String? = null,
    val name: String,
    val mediaType: String = "image",
    val localUriString: String? = null,
    val durationSeconds: Double? = null,
    val uploadProgress: Float = 0f,
    val isUploading: Boolean = false,
    val error: String? = null,
    val imageRole: String = "",
)

data class CreationDraft(
    val taskType: String = AgentTaskType.TEXT2VIDEO.raw,
    val prompt: String = "",
    val model: String = "",
    val ratio: String = "16:9",
    val resolution: String = "720p",
    val duration: Int? = 5,
    val generateNum: Int = 1,
    val width: Int? = null,
    val height: Int? = null,
    val imageCount: Int = 0,
    val videoCount: Int = 0,
    val audioCount: Int = 0,
    val referenceVideoDurations: List<Double> = emptyList(),
    val transitionPrompts: List<String> = emptyList(),
    val transitionDurations: List<Double> = emptyList(),
    val folderKey: String = "",
    val style: String = "电影感",
    val directorStyle: String = "",
)

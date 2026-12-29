package xyz.dreaminastudio.core.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

@Serializable
enum class DirectorReasoningEffort(
    val raw: String,
    val label: String,
    val description: String,
) {
    @SerialName("low")
    LOW("low", "快速", "尽快回复，思考较少"),

    @SerialName("high")
    HIGH("high", "标准", "速度与质量均衡"),

    @SerialName("max")
    MAX("max", "深入", "思考更充分，等待更久");

    companion object {
        fun fromRaw(raw: String?): DirectorReasoningEffort =
            entries.firstOrNull { it.raw == raw } ?: HIGH
    }
}

@Serializable
enum class DirectorVideoMode(
    val raw: String,
    val label: String,
    val description: String,
) {
    @SerialName("preset")
    PRESET("preset", "跟随预设", "按创作预设生成分镜"),

    @SerialName("frames2video")
    FRAMES2VIDEO("frames2video", "首尾帧", "用首帧和尾帧控制镜头");

    companion object {
        fun fromRaw(raw: String?): DirectorVideoMode =
            entries.firstOrNull { it.raw == raw } ?: PRESET
    }
}

@Serializable
enum class DirectorExecutionMode {
    @SerialName("confirm") CONFIRM,
    @SerialName("auto") AUTO,
}

@Serializable
enum class DirectorModelChoice(
    val raw: String,
    val label: String,
) {
    @SerialName("normal")
    NORMAL("normal", "正常"),

    @SerialName("uncensored")
    UNCENSORED("uncensored", "无审查");

    companion object {
        fun fromRaw(raw: String?): DirectorModelChoice =
            entries.firstOrNull { it.raw == raw } ?: NORMAL
    }
}

@Serializable
data class DirectorModelAvailability(
    val uncensoredEnabled: Boolean = false,
    val uncensoredEligible: Boolean = false,
    val uncensoredSetupRequired: Boolean = false,
)

@Serializable
data class DirectorContextUsage(
    val usedTokens: Int = 0,
    val maxTokens: Int = 0,
    val windowTokens: Int = 0,
    val reservedTokens: Int = 0,
    val scale: Double = 1.0,
    val calibrated: Boolean = false,
    val calibrationSamples: Int = 0,
    val omittedTurns: Int = 0,
)

@Serializable
data class DirectorConversationSummary(
    val id: String = "",
    val title: String = "新对话",
    val pinned: Boolean = false,
    val pinnedAt: Double? = null,
    val messageCount: Int = 0,
    val reasoningEffort: String = "high",
    val videoMode: String = "preset",
    val modelChoice: String = "normal",
    val createdAt: Double = 0.0,
    val updatedAt: Double = 0.0,
) {
    val isPinned: Boolean
        get() = pinned || pinnedAt != null
}

@Serializable
data class DirectorConversationUpdateResponse(
    val id: String = "",
    val title: String = "",
    val pinnedAt: Double? = null,
)

@Serializable
data class DirectorLatestPlanSummary(
    val actionId: String = "",
    val kind: String = "generation_plan",
    val title: String = "",
    val status: String = "pending",
    val createdAt: Double = 0.0,
    val updatedAt: Double = 0.0,
)

@Serializable
data class DirectorWireMessage(
    val id: String = "",
    val role: String = "",
    val parts: List<JsonObject> = emptyList(),
    val metadata: JsonObject? = null,
)

@Serializable
data class DirectorConversationDetail(
    val id: String = "",
    val title: String = "新对话",
    val updatedAt: Double = 0.0,
    val messages: List<DirectorWireMessage> = emptyList(),
    val reasoningEffort: String = "high",
    val videoMode: String = "preset",
    val modelChoice: String = "normal",
    val contextUsage: DirectorContextUsage? = null,
    val latestPlan: DirectorLatestPlanSummary? = null,
    val totalMessages: Int? = null,
    val before: Int? = null,
    val version: Double? = null,
)

@Serializable
data class DirectorConversationActivity(
    val exists: Boolean = false,
    val uiMessageCount: Int? = null,
    val messageCount: Int = 0,
    val updatedAt: Double? = null,
    val videoMode: String = "preset",
    val modelChoice: String = "normal",
    val directorWorking: Boolean = false,
    val following: Boolean = false,
    val contextUsage: DirectorContextUsage? = null,
)

@Serializable
data class DirectorStopRetriesResponse(
    val stoppedPlans: Int = 0,
    val message: String = "",
)

@Serializable
data class DirectorDeleteResponse(
    val deleted: Boolean = false,
)

data class DirectorUiMessage(
    val id: String,
    val role: String,
    val parts: List<DirectorMessagePart> = emptyList(),
    val referenceIds: List<String> = emptyList(),
)

sealed interface DirectorMessagePart {
    data class Text(
        val id: String,
        val text: String,
        val isStreaming: Boolean = false,
    ) : DirectorMessagePart

    data class Reasoning(
        val id: String,
        val text: String,
        val isStreaming: Boolean = false,
    ) : DirectorMessagePart

    data class ToolCall(
        val toolCallId: String,
        val toolName: String,
        val state: String,
        val input: JsonElement? = null,
        val output: JsonElement? = null,
        val errorText: String? = null,
    ) : DirectorMessagePart
}

@Serializable
data class DirectorAttachmentRef(
    val id: String = "",
    val mediaType: String = "image",
    val name: String = "",
)

data class ParsedUserMessage(
    val text: String,
    val references: List<DirectorAttachmentRef>,
)

data class ParsedProgressNotice(
    val title: String,
    val lines: List<String>,
)

/**
 * Parses stored user messages for embedded reference attachments and system progress notices.
 * Mirrors `src/utils/studioAgentAttachments.js` and `backend/routes/studio_agent_routes.py`.
 */
object DirectorMessageTextParser {
    const val ATTACHMENT_MARKER = "〔参考素材〕"
    const val NOTICE_MARKER = "〔生成进度〕"
    const val NOTICE_DETAILS_MARKER = "〔处理要求〕"

    fun splitAttachments(raw: String): ParsedUserMessage {
        val references = mutableListOf<DirectorAttachmentRef>()
        val lines = mutableListOf<String>()
        val normalized = raw.replace("\r\n", "\n")
        for (line in normalized.split('\n')) {
            val trimmed = line.trim()
            if (trimmed.startsWith(ATTACHMENT_MARKER)) {
                val segments = trimmed
                    .removePrefix(ATTACHMENT_MARKER)
                    .split('|')
                    .map { it.trim() }
                val id = segments.getOrNull(0).orEmpty()
                if (id.isNotEmpty()) {
                    val mediaType = segments.getOrNull(1)?.takeIf { it.isNotEmpty() } ?: "image"
                    val name = segments.drop(2).joinToString(" ").trim().ifEmpty { id }
                    references.add(
                        DirectorAttachmentRef(
                            id = id,
                            mediaType = mediaType,
                            name = name,
                        ),
                    )
                }
            } else {
                lines.add(line)
            }
        }
        return ParsedUserMessage(
            text = lines.joinToString("\n").trim(),
            references = references,
        )
    }

    fun parseNotice(raw: String): ParsedProgressNotice? {
        val trimmed = raw.replace("\r\n", "\n").trimStart()
        if (!trimmed.startsWith(NOTICE_MARKER)) return null
        val summary = trimmed
            .removePrefix(NOTICE_MARKER)
            .substringBefore(NOTICE_DETAILS_MARKER)
        val lines = summary
            .split('\n')
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        return ParsedProgressNotice(
            title = lines.firstOrNull() ?: "生成进度",
            lines = if (lines.size > 1) lines.drop(1) else emptyList(),
        )
    }
}

@Serializable
data class DirectorClarificationOption(
    val label: String = "",
    val detail: String = "",
)

data class DirectorClarificationQuestion(
    val toolCallId: String,
    val question: String,
    val options: List<String>,
    val detailedOptions: List<DirectorClarificationOption> = options.map { DirectorClarificationOption(label = it) },
) {
    companion object {
        fun fromToolCall(part: DirectorMessagePart.ToolCall): DirectorClarificationQuestion? {
            if (part.toolName != "ask_clarification" || part.state != "output-available") {
                return null
            }
            val obj = part.output as? JsonObject ?: return null
            val errorVal = obj["error"]
            if (errorVal != null && errorVal !is kotlinx.serialization.json.JsonNull) {
                val errStr = (errorVal as? JsonPrimitive)?.contentOrNull
                if (!errStr.isNullOrBlank()) return null
            }
            val question = (obj["question"] as? JsonPrimitive)?.contentOrNull?.trim().orEmpty()
            if (question.isEmpty()) return null
            val optionsArray = obj["options"] as? JsonArray ?: return null
            val detailed = optionsArray.mapNotNull { item ->
                when (item) {
                    is JsonPrimitive -> item.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }?.let {
                        DirectorClarificationOption(label = it)
                    }
                    is JsonObject -> {
                        val label = item["label"]?.jsonPrimitive?.contentOrNull?.trim().orEmpty()
                        if (label.isEmpty()) {
                            null
                        } else {
                            val detail = (item["detail"] as? JsonPrimitive)?.contentOrNull?.trim().orEmpty()
                            DirectorClarificationOption(label = label, detail = detail)
                        }
                    }
                    else -> null
                }
            }
            if (detailed.isEmpty()) return null
            return DirectorClarificationQuestion(
                toolCallId = part.toolCallId,
                question = question,
                options = detailed.map { it.label },
                detailedOptions = detailed,
            )
        }
    }
}

fun DirectorMessagePart.ToolCall.toClarificationQuestion(): DirectorClarificationQuestion? =
    DirectorClarificationQuestion.fromToolCall(this)

@Serializable
data class StudioShotRunSummary(
    val id: String = "",
    val status: String = "queued",
    val progress: Int = 0,
    val mediaType: String = "video",
    val hasResult: Boolean = false,
    val error: String? = null,
)

@Serializable
data class StudioShotReference(
    val id: String = "",
    val mediaType: String = "image",
    val name: String = "",
    val role: String? = null,
    val pending: Boolean = false,
)

@Serializable
data class StudioShotHistoryEntry(
    val attempt: Int? = null,
    val prompt: String = "",
    val outcome: String? = null,
    val error: String? = null,
    val reason: String? = null,
)

@Serializable
data class StudioShotTake(
    val id: String = "",
    val kind: String = "video",
    val status: String = "queued",
    val url: String? = null,
    val error: String? = null,
)

@Serializable
data class StudioShotQuality(
    val status: String = "unavailable",
    val reason: String = "",
)

@Serializable
data class StudioShotDraft(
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
) {
    fun toAgentCreatePayload(): AgentCreatePayload = AgentCreatePayload(
        creationMode = creationMode,
        taskType = taskType,
        idea = idea,
        directorStyle = directorStyle,
        duration = duration,
        style = style,
        ratio = ratio,
        jimengModel = jimengModel,
        resolution = resolution,
        generateNum = generateNum,
        width = width,
        height = height,
        imageNames = imageNames,
        imageRoles = imageRoles,
        imageIds = imageIds,
        videoNames = videoNames,
        videoIds = videoIds,
        audioNames = audioNames,
        audioIds = audioIds,
        transitionPrompts = transitionPrompts,
        transitionDurations = transitionDurations,
        folderKey = folderKey,
    )
}

@Serializable
data class StudioPlanShot(
    val index: Int = 0,
    val title: String = "",
    val taskType: String = "",
    val taskLabel: String = "",
    val mediaType: String = "video",
    val prompt: String = "",
    val composition: String = "",
    val cut: String = "",
    val model: String = "",
    val resolution: String = "",
    val duration: Int? = null,
    val ratio: String = "",
    val generateNum: Int = 1,
    val generatedReferenceId: String? = null,
    val preferredFrameImageModel: String? = null,
    val references: List<StudioShotReference> = emptyList(),
    val draft: StudioShotDraft? = null,
    val credits: Int = 0,
    val quality: StudioShotQuality? = null,
    val qualityRetakes: Int = 0,
    val approvalRequired: Boolean = false,
    val preferredRunId: String? = null,
    val reselectTake: Boolean = false,
    val refundPending: Boolean = false,
    val manualSettlement: String? = null,
    val takes: List<StudioShotTake> = emptyList(),
    val status: String = "waiting",
    val state: String = "waiting",
    val error: String? = null,
    val run: StudioShotRunSummary? = null,
    val attempt: Int = 1,
    val autoRetriesLeft: Int = 0,
    val retryPrepared: Boolean = false,
    val retryReason: String? = null,
    val needsSubmission: Boolean = true,
    val history: List<StudioShotHistoryEntry> = emptyList(),
)

@Serializable
data class StudioChangeRunItem(
    val runId: String = "",
    val result: String? = null,
    val error: String? = null,
    val idea: String = "",
    val taskLabel: String = "",
    val status: String? = null,
)

@Serializable
data class StudioActionView(
    val actionId: String = "",
    val kind: String = "generation_plan",
    val status: String = "pending",
    val title: String = "",
    val summary: String = "",
    val phase: String? = null,
    val referenceCount: Int? = null,
    val totalCredits: Int = 0,
    val shots: List<StudioPlanShot> = emptyList(),
    val videoShots: List<StudioPlanShot> = emptyList(),
    val referenceShots: List<StudioPlanShot> = emptyList(),
    val videoShotCount: Int? = null,
    val videoDuration: Double = 0.0,
    val videoCredits: Int? = null,
    val projectCredits: Int? = null,
    val remainingCredits: Int? = null,
    val creditBalance: Int? = null,
    val autoFollow: Boolean = false,
    val autoExecute: Boolean = false,
    val retryNotice: String? = null,
    val maxAutoRetries: Int = 30,
    val pauseReason: String? = null,
    val awaitingRetryFollowup: Boolean = false,
    val awaitingDelivery: Boolean = false,
    val replacedBy: String? = null,
    val directorBusy: Boolean = false,
    val delivered: Boolean = false,
    val siteDailyQuotaEnabled: Boolean = false,
    val reviewDisabled: Boolean = false,
    val reviewRetries: Int? = null,
    val runs: List<StudioChangeRunItem> = emptyList(),
    val createdAt: Double = 0.0,
    val updatedAt: Double = 0.0,
    val error: String? = null,
)

@Serializable
data class ConversationUpdatePayload(
    val title: String? = null,
    val pinned: Boolean? = null,
)

@Serializable
data class ActionApprovalPayload(
    val phase: String? = null,
    val expectedCredits: Int? = null,
    val reviewRetries: Int? = null,
    val expectedUpdatedAt: Double? = null,
)

@Serializable
data class ShotEditPayload(
    val expectedUpdatedAt: Double? = null,
    val title: String? = null,
    val prompt: String? = null,
    val composition: String? = null,
    val cut: String? = null,
    val duration: Int? = null,
)

@Serializable
data class TakeQuoteResponse(
    val credits: Int,
    val updatedAt: Double? = null,
)

@Serializable
data class TakeGeneratePayload(
    val kind: String,
    val expectedCredits: Int,
    val nonce: String,
    val expectedUpdatedAt: Double,
)

@Serializable
data class TakeSelectPayload(
    val runId: String,
    val expectedUpdatedAt: Double,
)

@Serializable
data class AutopilotUpdatePayload(
    val enabled: Boolean,
    val expectedUpdatedAt: Double? = null,
)

@Serializable
data class DirectorWireTextPart(
    val type: String = "text",
    val text: String,
)

@Serializable
data class DirectorWireUserMetadata(
    val referenceIds: List<String> = emptyList(),
)

@Serializable
data class DirectorWireUserMessage(
    val id: String,
    val role: String = "user",
    val parts: List<DirectorWireTextPart>,
    val metadata: DirectorWireUserMetadata? = null,
)

@Serializable
data class DirectorChatRequest(
    val id: String,
    val trigger: String = "submit-message",
    val messageId: String,
    val messages: List<DirectorWireUserMessage>,
    val reasoningEffort: String = DirectorReasoningEffort.HIGH.raw,
    val videoMode: String = DirectorVideoMode.PRESET.raw,
    val modelChoice: String = DirectorModelChoice.NORMAL.raw,
    // Omitting this field can inherit another client's automatic spending mode.
    val executionMode: DirectorExecutionMode = DirectorExecutionMode.CONFIRM,
)

object DirectorToolLabels {
    val TOOL_LABELS: Map<String, String> = mapOf(
        "get_studio_options" to "查询任务类型与定价",
        "get_my_balance" to "查询积分余额",
        "estimate_cost" to "估算积分",
        "list_my_references" to "读取参考素材",
        "list_my_runs" to "读取历史任务",
        "get_run_status" to "查询任务进度",
        "get_billing_records" to "查询积分流水",
        "propose_production_plan" to "制作方案",
        "revise_plan_shot" to "修改分镜",
        "ask_clarification" to "确认创作方向",
        "get_action_status" to "查询方案进度",
        "list_conversation_plans" to "查询本对话的方案",
        "retry_shot" to "重新提交镜头",
        "propose_cancel_runs" to "准备取消任务",
        "propose_delete_runs" to "准备删除记录",
    )

    val ACTION_TOOLS: Set<String> = setOf(
        "propose_production_plan",
        "revise_plan_shot",
        "propose_cancel_runs",
        "propose_delete_runs",
    )

    fun labelFor(toolName: String): String = TOOL_LABELS[toolName] ?: "调用工具"

    fun isActionTool(toolName: String): Boolean = toolName in ACTION_TOOLS
}

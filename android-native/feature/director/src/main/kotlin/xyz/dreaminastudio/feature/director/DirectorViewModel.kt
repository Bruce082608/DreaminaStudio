package xyz.dreaminastudio.feature.director

import android.content.Context
import android.content.SharedPreferences
import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import xyz.dreaminastudio.core.model.ActionApprovalPayload
import xyz.dreaminastudio.core.model.AgentUploadResponse
import xyz.dreaminastudio.core.model.DirectorClarificationQuestion
import xyz.dreaminastudio.core.model.DirectorContextUsage
import xyz.dreaminastudio.core.model.DirectorConversationDetail
import xyz.dreaminastudio.core.model.DirectorConversationSummary
import xyz.dreaminastudio.core.model.DirectorExecutionMode
import xyz.dreaminastudio.core.model.DirectorMessagePart
import xyz.dreaminastudio.core.model.DirectorModelAvailability
import xyz.dreaminastudio.core.model.DirectorModelChoice
import xyz.dreaminastudio.core.model.DirectorReasoningEffort
import xyz.dreaminastudio.core.model.DirectorToolLabels
import xyz.dreaminastudio.core.model.DirectorUiMessage
import xyz.dreaminastudio.core.model.DirectorVideoMode
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ShotEditPayload
import xyz.dreaminastudio.core.model.StudioActionView
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.TakeGeneratePayload
import xyz.dreaminastudio.core.model.TakeQuoteResponse
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import xyz.dreaminastudio.core.network.ApiErrorParser
import xyz.dreaminastudio.core.network.AuthRepository
import xyz.dreaminastudio.core.network.DirectorChatStreamEvent
import xyz.dreaminastudio.core.network.DirectorRepository
import xyz.dreaminastudio.core.network.DreaminaJson
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.network.UploadRepository
import xyz.dreaminastudio.core.network.UploadState
import xyz.dreaminastudio.core.network.VercelAiStreamParser
import java.security.MessageDigest
import java.util.Base64
import java.util.UUID

data class ShotEditorTarget(
    val actionId: String,
    val shot: StudioPlanShot,
    val updatedAt: Double,
)

data class ShotTakesTarget(
    val actionId: String,
    val shot: StudioPlanShot,
    val updatedAt: Double,
    val sheetId: String = UUID.randomUUID().toString(),
)

private const val STALE_TRIAL = "方案已更新，请核对最新分镜后重新获取试拍报价。"

internal val StudioPlanShot.awaitingSettlement: Boolean
    get() = refundPending || manualSettlement == "manual_reconciliation"

internal val StudioActionView.canApprovePlan: Boolean
    get() = (status == "pending" || status == "partial") && !awaitingRetryFollowup &&
        shots.none { it.reselectTake || it.awaitingSettlement }

internal class TrialAttempts {
    private data class Key(val actionId: String, val index: Int, val updatedAt: Double, val kind: String)
    private val attempts = mutableMapOf<Key, String>()

    fun bind(target: ShotTakesTarget, kind: String, quote: TakeQuoteResponse): TakeGeneratePayload? {
        if (quote.updatedAt != null && quote.updatedAt != target.updatedAt) return null
        val key = Key(target.actionId, target.shot.index, target.updatedAt, kind)
        val nonce = attempts.getOrPut(key) { UUID.randomUUID().toString() }
        return TakeGeneratePayload(kind, quote.credits, nonce, target.updatedAt)
    }

    fun acknowledge(payload: TakeGeneratePayload) {
        attempts.values.remove(payload.nonce)
    }
}

internal fun UploadedReferenceItem.withDirectorUpload(response: AgentUploadResponse): UploadedReferenceItem {
    if (response.id.isBlank()) {
        return copy(id = null, isUploading = false, error = "未收到有效的素材编号，请重试上传")
    }
    return copy(
        id = response.id.trim(),
        name = response.name.ifBlank { name },
        mediaType = response.mediaType.ifBlank { mediaType },
        durationSeconds = response.durationSeconds,
        isUploading = false,
        uploadProgress = 1f,
        error = null,
    )
}

data class ConversationSwitch(
    val detail: DirectorConversationDetail? = null,
    val brief: String? = null,
    val briefAttachments: List<UploadedReferenceItem> = emptyList(),
)

/** Text and uploads of one message, kept together so a resend is identical. */
data class DirectorDraft(val text: String, val attachments: List<UploadedReferenceItem>) {
    val isEmpty: Boolean get() = text.isEmpty() && attachments.isEmpty()
}

data class DirectorUiState(
    val foreground: Boolean = false,
    val pendingSwitch: ConversationSwitch? = null,
    val conversationId: String = "",
    val conversationTitle: String = "新对话",
    val conversations: List<DirectorConversationSummary> = emptyList(),
    val isLoadingConversations: Boolean = false,
    val isLoadingConversation: Boolean = false,
    val isStreaming: Boolean = false,
    val directorWorking: Boolean = false,
    val isFollowing: Boolean = false,
    val reasoningEffort: DirectorReasoningEffort = DirectorReasoningEffort.HIGH,
    val videoMode: DirectorVideoMode = DirectorVideoMode.PRESET,
    val modelChoice: DirectorModelChoice = DirectorModelChoice.NORMAL,
    // Consent belongs to the currently open conversation in this login. Do
    // not copy it in switchedTo or derive it from another client's history.
    val executionMode: DirectorExecutionMode = DirectorExecutionMode.CONFIRM,
    val modelAvailability: DirectorModelAvailability = DirectorModelAvailability(),
    val contextUsage: DirectorContextUsage? = null,
    val draftInput: String = "",
    val attachments: List<UploadedReferenceItem> = emptyList(),
    // The composer empties on send. The message waits here for its reply, and
    // moves to heldDraft when it failed while a newer draft was being written.
    val inFlightDraft: DirectorDraft? = null,
    val heldDraft: DirectorDraft? = null,
    val actionViews: Map<String, StudioActionView> = emptyMap(),
    val busyActionIds: Set<String> = emptySet(),
    val actionErrors: Map<String, String> = emptyMap(),
    val activeClarification: DirectorClarificationQuestion? = null,
    val pinnedPlanActionId: String? = null,
    val editingShot: ShotEditorTarget? = null,
    val isSavingShot: Boolean = false,
    val shotEditorError: String? = null,
    val takesSheet: ShotTakesTarget? = null,
    val takesQuote: TakeGeneratePayload? = null,
    val isLoadingTakesQuote: Boolean = false,
    val takesError: String? = null,
    val isStoppingRetries: Boolean = false,
    val messages: List<DirectorUiMessage> = emptyList(),
    val errorMessage: String? = null,
    val bannerMessage: String? = null,
) {
    internal fun openingConversation(): DirectorUiState =
        copy(isLoadingConversation = true, errorMessage = null, pendingSwitch = null)

    val canChangeExecutionMode: Boolean
        get() = conversationId.isNotBlank() && !isStreaming && !isLoadingConversation && pendingSwitch == null

    internal fun chooseExecutionMode(expectedId: String, mode: DirectorExecutionMode): DirectorUiState =
        if (canChangeExecutionMode && conversationId == expectedId) copy(executionMode = mode) else this

    internal fun needsDraftConfirmation(destination: String?): Boolean =
        destination != conversationId &&
            (draftInput.isNotEmpty() || attachments.isNotEmpty() || inFlightDraft != null || heldDraft != null)

    internal fun switchedTo(id: String, destination: ConversationSwitch = ConversationSwitch()): DirectorUiState = DirectorUiState(
        conversationId = id,
        foreground = foreground,
        conversations = conversations,
        isLoadingConversations = isLoadingConversations,
        reasoningEffort = reasoningEffort,
        videoMode = videoMode,
        modelChoice = modelChoice,
        modelAvailability = modelAvailability,
        draftInput = destination.brief.orEmpty(),
        attachments = destination.briefAttachments,
        bannerMessage = if (destination.brief != null) "已载入制作简报，确认后即可发送" else bannerMessage,
    )

    /** Empties the composer. [text] is null when a quick action was sent beside an unrelated draft. */
    internal fun beginTurn(text: String?, refs: List<UploadedReferenceItem>): DirectorUiState = copy(
        isStreaming = true,
        inFlightDraft = DirectorDraft(text.orEmpty(), refs).takeUnless { it.isEmpty },
        draftInput = if (text == null) draftInput else "",
        attachments = attachments.filterNot { it in refs },
    )

    // A late acknowledgement must not erase a newer draft or upload.
    internal fun acknowledgeTurn(conversation: String): DirectorUiState {
        if (conversationId != conversation || !isStreaming) return this
        return copy(isStreaming = false, inFlightDraft = null)
    }

    /** Puts an unanswered message back unchanged, so sending it again is the same message. */
    internal fun returnTurn(): DirectorUiState {
        val sent = inFlightDraft
        val settled = copy(isStreaming = false, inFlightDraft = null)
        return when {
            sent == null -> settled
            draftInput.isEmpty() && attachments.isEmpty() -> settled.copy(draftInput = sent.text, attachments = sent.attachments)
            else -> settled.copy(heldDraft = sent)
        }
    }

    internal fun swapHeldDraft(): DirectorUiState {
        val held = heldDraft ?: return this
        return copy(
            draftInput = held.text,
            attachments = held.attachments,
            heldDraft = DirectorDraft(draftInput, attachments).takeUnless { it.isEmpty },
        )
    }

    internal fun visiblePlanIds(): Set<String> {
        if (!foreground || isLoadingConversation) return emptySet()
        return setOfNotNull(pinnedPlanActionId, editingShot?.actionId, takesSheet?.actionId)
            .filterTo(mutableSetOf()) { it.isNotBlank() && it !in busyActionIds }
    }

    internal fun containsAction(id: String): Boolean =
        id in actionViews || id == pinnedPlanActionId || id == editingShot?.actionId || id == takesSheet?.actionId

    internal fun withUpdatedAction(latest: StudioActionView): DirectorUiState {
        if (!containsAction(latest.actionId)) return this
        val merged = DirectorMessageReducer.mergeActionView(actionViews[latest.actionId], latest)
        return copy(actionViews = actionViews + (latest.actionId to merged)).withLatestShot()
    }

    fun withLatestShot(): DirectorUiState {
        val target = takesSheet ?: return this
        val latest = actionViews[target.actionId] ?: return this
        val shot = (latest.referenceShots + latest.shots + latest.videoShots)
            .firstOrNull { it.index == target.shot.index && it.mediaType == target.shot.mediaType }
        val stale = latest.updatedAt != target.updatedAt || shot == null || shot.awaitingSettlement ||
            shot.reselectTake != target.shot.reselectTake ||
            latest.status in setOf("dismissed", "superseded", "failed")
        val updated = shot?.let { target.copy(shot = it, updatedAt = latest.updatedAt) }
        if (!stale) return copy(takesSheet = updated)
        return copy(
            takesSheet = updated,
            takesQuote = null,
            isLoadingTakesQuote = false,
            takesError = if (takesQuote != null || isLoadingTakesQuote) STALE_TRIAL else takesError,
        )
    }

    val hasUploadingAttachments: Boolean
        get() = attachments.any { it.isUploading }

    val canSend: Boolean
        get() {
            val hasText = draftInput.trim().isNotEmpty()
            val hasReadyAttachment = attachments.any { !it.id.isNullOrBlank() && !it.isUploading && it.error == null }
            return !isStreaming &&
                !hasUploadingAttachments &&
                !isLoadingConversation &&
                pendingSwitch == null &&
                attachments.none { it.error != null || it.id.isNullOrBlank() } &&
                draftInput.length <= DirectorViewModel.MAX_MESSAGE_CHARS &&
                (hasText || hasReadyAttachment)
        }
}

object DirectorMessageReducer {
    private val ACTIVE_RUN_STATUSES = setOf("queued", "generating", "reconciling")

    fun extractActionViews(messages: List<DirectorUiMessage>): Map<String, StudioActionView> {
        val result = linkedMapOf<String, StudioActionView>()
        for (message in messages) {
            if (message.role != "assistant") continue
            for (part in message.parts) {
                if (part !is DirectorMessagePart.ToolCall) continue
                if (part.state != "output-available") continue
                if (!DirectorToolLabels.isActionTool(part.toolName)) continue
                val obj = part.output as? JsonObject ?: continue
                val errStr = (obj["error"] as? JsonPrimitive)?.contentOrNull
                if (!errStr.isNullOrBlank()) continue
                val decoded = runCatching {
                    DreaminaJson.instance.decodeFromJsonElement(StudioActionView.serializer(), obj)
                }.getOrNull() ?: continue
                if (decoded.actionId.isBlank()) continue
                result[decoded.actionId] = mergeActionView(result[decoded.actionId], decoded)
            }
        }
        return result
    }

    fun mergeActionView(existing: StudioActionView?, incoming: StudioActionView): StudioActionView {
        if (existing == null) return incoming
        if (incoming.updatedAt < existing.updatedAt) return existing
        if (incoming.updatedAt == existing.updatedAt && existing.shots.isNotEmpty() && incoming.shots.isEmpty()) {
            return existing
        }
        return incoming
    }

    fun findLatestClarification(messages: List<DirectorUiMessage>): DirectorClarificationQuestion? {
        val last = messages.lastOrNull() ?: return null
        if (last.role != "assistant") return null
        for (i in last.parts.indices.reversed()) {
            val part = last.parts[i] as? DirectorMessagePart.ToolCall ?: continue
            val parsed = DirectorClarificationQuestion.fromToolCall(part)
            if (parsed != null) return parsed
        }
        return null
    }

    fun findLatestPlanActionId(
        messages: List<DirectorUiMessage>,
        actionViews: Map<String, StudioActionView>,
        fallbackActionId: String? = null,
    ): String? {
        var best: StudioActionView? = null
        val extracted = extractActionViews(messages)
        for ((id, extractedView) in extracted) {
            val current = actionViews[id] ?: extractedView
            if (current.kind != "generation_plan") continue
            if (best == null || current.createdAt > best.createdAt) {
                best = current
            }
        }
        if (best != null) return best.actionId
        val fallback = fallbackActionId?.takeIf { it.isNotBlank() }
        if (fallback != null && (actionViews[fallback]?.kind == null || actionViews[fallback]?.kind == "generation_plan")) {
            return fallback
        }
        return null
    }

    fun needsActionPolling(view: StudioActionView): Boolean {
        if (view.status == "running" || view.awaitingRetryFollowup) return true
        if (view.status == "partial" && view.shots.any { it.awaitingSettlement }) return true
        val allShots = view.referenceShots + view.shots + view.videoShots
        return allShots.any { shot ->
            (shot.run?.status in ACTIVE_RUN_STATUSES) ||
                shot.takes.any { it.status in ACTIVE_RUN_STATUSES }
        }
    }

    fun actionChargeSignature(view: StudioActionView): String {
        val allShots = view.referenceShots + view.shots + view.videoShots
        val submittedOrRetried = allShots.sumOf { (it.attempt - 1).coerceAtLeast(0) + if (it.run != null) 1 else 0 }
        val failedCount = allShots.count { it.state == "failed" }
        val takesSig = allShots.flatMap { it.takes }.joinToString(",") { "${it.id}:${it.status}" }
        val pendingCount = allShots.count { it.awaitingSettlement }
        return "$submittedOrRetried|$failedCount|$pendingCount|$takesSig"
    }

    fun sortConversations(list: List<DirectorConversationSummary>): List<DirectorConversationSummary> =
        list.sortedWith(
            compareByDescending<DirectorConversationSummary> { it.pinnedAt ?: if (it.isPinned) Double.MAX_VALUE else 0.0 }
                .thenByDescending { it.updatedAt },
        )
}

internal fun conversationStorageKey(userId: String, apiBaseUrl: String): String {
    val scope = "${apiBaseUrl.length}:$apiBaseUrl$userId"
    val digest = MessageDigest.getInstance("SHA-256").digest(scope.toByteArray())
    return "active_conversation:" + Base64.getUrlEncoder().withoutPadding().encodeToString(digest)
}

class DirectorViewModel(
    context: Context,
    userId: String,
    private val directorRepository: DirectorRepository,
    private val uploadRepository: UploadRepository,
    private val authRepository: AuthRepository,
    private val serverConfigStore: ServerConfigStore,
) : ViewModel() {
    private val trialAttempts = TrialAttempts()
    private var quoteJob: Job? = null

    private val prefs: SharedPreferences = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    // Pin to this login. Legacy user-only pointers have no trustworthy deployment.
    private val ownerLogin = authRepository.loginIdentity
    private val ownerServer = serverConfigStore.currentConfig.apiBaseUrl
    private val storedConversationKey = conversationStorageKey(userId, ownerServer)

    private fun ownsLogin(): Boolean =
        ownerLogin === authRepository.loginIdentity && ownerServer == serverConfigStore.currentConfig.apiBaseUrl

    private val _uiState = MutableStateFlow(DirectorUiState())
    val uiState: StateFlow<DirectorUiState> = _uiState.asStateFlow()

    val serverConfig: StateFlow<ServerConfig> = serverConfigStore.config

    private var streamJob: Job? = null
    private val uploadJobs = mutableMapOf<String, Job>()
    private val lastChargeSignatures = mutableMapOf<String, String>()
    private var lastServerUpdatedAt: Double = 0.0
    private var selectionVersion: Long = 0L

    init {
        val storedId = loadStoredConversationId()
        val initialId = storedId ?: UUID.randomUUID().toString().also(::saveStoredConversationId)
        _uiState.update { it.copy(conversationId = initialId) }

        viewModelScope.launch {
            loadModelAvailability()
        }
        viewModelScope.launch {
            refreshConversations()
        }
        if (storedId != null) {
            openConversation(storedId, silentNotFound = true)
        }

        startActivityPollingLoop()
        startActionPollingLoop()
    }

    private fun startActivityPollingLoop() {
        viewModelScope.launch {
            _uiState
                .map { state -> state.conversationId to (state.foreground && (state.isFollowing || state.directorWorking)) }
                .distinctUntilChanged()
                .collect { (convId, shouldPoll) ->
                    if (!shouldPoll || convId.isBlank()) return@collect
                    while (true) {
                        delay(POLL_INTERVAL_MS)
                        val current = _uiState.value
                        if (!current.foreground || current.conversationId != convId || (!current.isFollowing && !current.directorWorking)) {
                            break
                        }
                        directorRepository.getConversationActivity(convId).onSuccess { activity ->
                            if (_uiState.value.conversationId != convId) return@onSuccess
                            _uiState.update { state ->
                                state.copy(
                                    directorWorking = activity.directorWorking && !state.isStreaming,
                                    isFollowing = activity.following,
                                    contextUsage = activity.contextUsage ?: state.contextUsage,
                                )
                            }
                            val remoteStamp = activity.updatedAt ?: 0.0
                            if (activity.exists && remoteStamp > lastServerUpdatedAt && !_uiState.value.isStreaming) {
                                reloadConversationQuietly(convId)
                            }
                        }
                    }
                }
        }
    }

    private fun startActionPollingLoop() {
        viewModelScope.launch {
            _uiState
                .map { state ->
                    if (!state.foreground || state.isLoadingConversation) return@map emptyList<String>()
                    state.actionViews.values
                        .filter { DirectorMessageReducer.needsActionPolling(it) }
                        .map { it.actionId }
                        .sorted()
                }
                .distinctUntilChanged()
                .collectLatest { activeIds ->
                    if (activeIds.isEmpty()) return@collectLatest
                    while (true) {
                        delay(POLL_INTERVAL_MS)
                        activeIds.forEach(::refreshAction)
                    }
                }
        }
    }

    private suspend fun loadModelAvailability() {
        directorRepository.getModels().onSuccess { availability ->
            _uiState.update { state ->
                val adjustedChoice = if (state.modelChoice == DirectorModelChoice.UNCENSORED && !availability.uncensoredEligible) {
                    DirectorModelChoice.NORMAL
                } else {
                    state.modelChoice
                }
                state.copy(
                    modelAvailability = availability,
                    modelChoice = adjustedChoice,
                )
            }
        }
    }

    fun updateDraftInput(text: String) {
        _uiState.update { it.copy(draftInput = text) }
    }

    fun swapHeldDraft() {
        _uiState.update { if (it.isStreaming || it.hasUploadingAttachments) it else it.swapHeldDraft() }
    }

    fun discardHeldDraft() {
        _uiState.update { it.copy(heldDraft = null) }
    }

    fun clearError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    fun clearBanner() {
        _uiState.update { it.copy(bannerMessage = null) }
    }

    fun applyStarter(text: String, videoMode: DirectorVideoMode? = null) {
        _uiState.update { state ->
            val nextDraft = if (state.draftInput.trim().isNotEmpty()) {
                state.draftInput.trimEnd() + "\n" + text
            } else {
                text
            }
            state.copy(
                draftInput = nextDraft,
                videoMode = videoMode ?: state.videoMode,
            )
        }
    }

    fun sendMessage(overrideText: String? = null) {
        if (!ownsLogin()) return
        val snapshot = _uiState.value
        val text = (overrideText ?: snapshot.draftInput).trim()
        if (snapshot.isStreaming || snapshot.isLoadingConversation || snapshot.pendingSwitch != null) return
        if (snapshot.hasUploadingAttachments) {
            _uiState.update { it.copy(bannerMessage = "素材仍在上传中，请稍候") }
            return
        }
        if (snapshot.attachments.any { it.error != null || it.id.isNullOrBlank() }) {
            _uiState.update { it.copy(errorMessage = "请先重试或移除上传失败的素材，再发送消息") }
            return
        }
        val readyRefs = snapshot.attachments.filter { !it.id.isNullOrBlank() && !it.isUploading && it.error == null }
        val refIds = readyRefs.mapNotNull { it.id }
        if (text.isEmpty() && refIds.isEmpty()) return
        if (text.length > MAX_MESSAGE_CHARS) {
            _uiState.update { it.copy(errorMessage = "消息内容不能超过 $MAX_MESSAGE_CHARS 字") }
            return
        }

        val conversationId = snapshot.conversationId.ifBlank {
            UUID.randomUUID().toString().also(::saveStoredConversationId)
        }
        val userMessageId = UUID.randomUUID().toString()
        val assistantMessageId = "assistant-${UUID.randomUUID()}"
        val submittedText = when {
            overrideText == null -> snapshot.draftInput
            snapshot.draftInput.isBlank() -> text
            else -> null // A quick action must not replace an unrelated draft.
        }

        val userMessage = DirectorUiMessage(
            id = userMessageId,
            role = "user",
            parts = if (text.isNotEmpty()) {
                listOf(DirectorMessagePart.Text(id = "$userMessageId-text", text = text))
            } else {
                emptyList()
            },
            referenceIds = refIds,
        )
        val assistantPlaceholder = DirectorUiMessage(
            id = assistantMessageId,
            role = "assistant",
            parts = emptyList(),
        )

        _uiState.update { state ->
            state.copy(
                conversationId = conversationId,
                messages = state.messages + userMessage + assistantPlaceholder,
                activeClarification = null,
                errorMessage = null,
            ).beginTurn(submittedText, readyRefs)
        }

        streamJob?.cancel()
        streamJob = viewModelScope.launch {
            val discoveredActions = mutableSetOf<String>()
            directorRepository.streamChat(
                conversationId = conversationId,
                userText = text,
                userMessageId = userMessageId,
                referenceIds = refIds,
                reasoningEffort = snapshot.reasoningEffort,
                videoMode = snapshot.videoMode,
                modelChoice = snapshot.modelChoice,
                assistantMessageId = assistantMessageId,
                submissionScope = storedConversationKey,
                executionMode = snapshot.executionMode,
            ).collect { event ->
                if (_uiState.value.conversationId != conversationId || !_uiState.value.isStreaming) return@collect
                when (event) {
                    is DirectorChatStreamEvent.MessageUpdated -> {
                        applyStreamingAssistantMessage(assistantMessageId, event.message, stillStreaming = true)
                        val newlyExtracted = DirectorMessageReducer.extractActionViews(listOf(event.message))
                        newlyExtracted.keys.filter { it !in discoveredActions }.forEach { actionId ->
                            discoveredActions.add(actionId)
                            viewModelScope.launch { refreshAction(actionId) }
                        }
                    }

                    is DirectorChatStreamEvent.Completed -> {
                        applyStreamingAssistantMessage(assistantMessageId, event.message, stillStreaming = false)
                        _uiState.update { it.acknowledgeTurn(conversationId) }
                        reloadConversationQuietly(conversationId)
                        refreshConversations()
                        checkActivityOnce(conversationId)
                    }

                    is DirectorChatStreamEvent.Failed -> {
                        val partial = event.partialMessage
                        _uiState.update { state ->
                            val updatedMessages = if (partial != null && partial.parts.isNotEmpty()) {
                                state.messages.map { if (it.id == assistantMessageId) partial.copy(id = assistantMessageId) else it }
                            } else {
                                state.messages.filterNot { it.id == assistantMessageId || it.id == userMessageId }
                            }
                            state.returnTurn().copy(
                                messages = updatedMessages,
                                errorMessage = event.error.message,
                                activeClarification = DirectorMessageReducer.findLatestClarification(updatedMessages),
                            )
                        }
                    }
                }
            }
        }
    }

    private fun applyStreamingAssistantMessage(
        placeholderId: String,
        updated: DirectorUiMessage,
        stillStreaming: Boolean,
    ) {
        _uiState.update { state ->
            // A replay may refer to an assistant ID already present in history.
            // Only this local placeholder belongs to the active stream.
            val normalized = updated.copy(id = placeholderId)
            val replaced = state.messages.map { msg ->
                if (msg.id == placeholderId) normalized else msg
            }
            val extracted = DirectorMessageReducer.extractActionViews(replaced)
            val mergedActions = state.actionViews.toMutableMap()
            extracted.forEach { (id, view) ->
                mergedActions[id] = DirectorMessageReducer.mergeActionView(mergedActions[id], view)
            }
            val latestPlanId = DirectorMessageReducer.findLatestPlanActionId(
                messages = replaced,
                actionViews = mergedActions,
                fallbackActionId = state.pinnedPlanActionId,
            )
            val clarification = if (stillStreaming) {
                state.activeClarification
            } else {
                DirectorMessageReducer.findLatestClarification(replaced)
            }
            state.copy(
                messages = replaced,
                actionViews = mergedActions,
                pinnedPlanActionId = latestPlanId,
                activeClarification = clarification,
            ).withLatestShot()
        }
    }

    fun stopStreaming() {
        streamJob?.cancel()
        streamJob = null
        _uiState.update { state ->
            val updatedMessages = state.messages.map { msg ->
                if (msg.role != "assistant") {
                    msg
                } else {
                    val closedParts = msg.parts.map { part ->
                        when (part) {
                            is DirectorMessagePart.Text -> part.copy(isStreaming = false)
                            is DirectorMessagePart.Reasoning -> part.copy(isStreaming = false)
                            is DirectorMessagePart.ToolCall -> part
                        }
                    }
                    msg.copy(parts = closedParts)
                }
            }.filterNot { it.role == "assistant" && it.parts.isEmpty() }

            state.returnTurn().copy(
                messages = updatedMessages,
                bannerMessage = if (state.isStreaming) "已停止接收回复，任务可能已执行，请先核对历史记录。" else state.bannerMessage,
                activeClarification = DirectorMessageReducer.findLatestClarification(updatedMessages),
            )
        }
    }

    fun selectClarificationOption(option: String) {
        if (_uiState.value.isLoadingConversation || _uiState.value.pendingSwitch != null) return
        val question = _uiState.value.activeClarification ?: return
        val extra = _uiState.value.draftInput.trim()
        val reply = listOf("「${question.question}」我选择：$option", extra)
            .filter { it.isNotEmpty() }
            .joinToString("\n\n")
        _uiState.update { it.copy(draftInput = reply) }
        sendMessage()
    }

    fun requestNewConversation() = requestSwitch(ConversationSwitch())

    private fun requestSwitch(destination: ConversationSwitch) {
        if (_uiState.value.needsDraftConfirmation(destination.detail?.id)) {
            selectionVersion++
            _uiState.update { it.copy(isLoadingConversation = false, pendingSwitch = destination) }
        } else {
            enterConversation(destination)
        }
    }

    fun finishSwitch(discardDraft: Boolean) {
        val pending = _uiState.value.pendingSwitch ?: return
        if (!discardDraft) {
            _uiState.update { it.copy(pendingSwitch = null) }
        } else {
            enterConversation(pending)
        }
    }

    private fun enterConversation(destination: ConversationSwitch) {
        val detail = destination.detail
        val id = detail?.id ?: UUID.randomUUID().toString()
        if (id != _uiState.value.conversationId) {
            selectionVersion++
            streamJob?.cancel()
            streamJob = null
            quoteJob?.cancel()
            cancelAllUploads()
            saveStoredConversationId(id)
            lastServerUpdatedAt = 0.0
            lastChargeSignatures.clear()
            _uiState.update { it.switchedTo(id, destination) }
        }
        if (detail != null) {
            applyConversationDetail(detail)
            viewModelScope.launch { checkActivityOnce(id) }
        }
    }

    fun openConversation(id: String) {
        openConversation(id = id, silentNotFound = false)
    }

    private fun openConversation(id: String, silentNotFound: Boolean) {
        if (id.isBlank()) return
        val version = ++selectionVersion
        // Keep the current send target, uploads and stored ID intact until the new
        // conversation is available and switching will not silently discard a draft.
        viewModelScope.launch {
            _uiState.update { it.openingConversation() }
            directorRepository.getConversation(id, limit = 50).fold(
                onSuccess = { detail ->
                    if (version != selectionVersion) return@fold
                    if (detail.id != id) {
                        _uiState.update { it.copy(isLoadingConversation = false, errorMessage = "对话编号不匹配，请刷新重试") }
                    } else {
                        requestSwitch(ConversationSwitch(detail))
                    }
                },
                onFailure = { throwable ->
                    if (version != selectionVersion) return@fold
                    val parsed = ApiErrorParser.parseThrowable(throwable)
                    if (silentNotFound && parsed.statusCode == 404) {
                        val freshId = UUID.randomUUID().toString()
                        saveStoredConversationId(freshId)
                        _uiState.update {
                            it.copy(
                                conversationId = freshId,
                                executionMode = DirectorExecutionMode.CONFIRM,
                                conversationTitle = "新对话",
                                isLoadingConversation = false,
                                messages = emptyList(),
                            )
                        }
                    } else {
                        _uiState.update {
                            it.copy(
                                isLoadingConversation = false,
                                errorMessage = parsed.message,
                            )
                        }
                    }
                },
            )
        }
    }

    private suspend fun reloadConversationQuietly(conversationId: String) {
        val version = selectionVersion
        directorRepository.getConversation(conversationId, limit = 50).onSuccess { detail ->
            val current = _uiState.value
            if (version == selectionVersion && detail.id == conversationId && current.conversationId == conversationId &&
                !current.isLoadingConversation && !current.isStreaming) {
                applyConversationDetail(detail)
            }
        }
    }

    private fun applyConversationDetail(detail: DirectorConversationDetail) {
        val uiMessages = detail.messages.map { VercelAiStreamParser.parseWireMessage(it) }
        val extracted = DirectorMessageReducer.extractActionViews(uiMessages)
        lastServerUpdatedAt = detail.updatedAt

        _uiState.update { state ->
            val mergedActions = state.actionViews.toMutableMap()
            extracted.forEach { (id, view) ->
                mergedActions[id] = DirectorMessageReducer.mergeActionView(mergedActions[id], view)
            }
            val latestPlanId = DirectorMessageReducer.findLatestPlanActionId(
                messages = uiMessages,
                actionViews = mergedActions,
                fallbackActionId = detail.latestPlan?.actionId,
            )
            state.copy(
                conversationId = detail.id,
                conversationTitle = detail.title.ifBlank { "新对话" },
                messages = uiMessages,
                isLoadingConversation = false,
                reasoningEffort = DirectorReasoningEffort.fromRaw(detail.reasoningEffort),
                videoMode = DirectorVideoMode.fromRaw(detail.videoMode),
                modelChoice = DirectorModelChoice.fromRaw(detail.modelChoice),
                contextUsage = detail.contextUsage,
                actionViews = mergedActions,
                pinnedPlanActionId = latestPlanId,
                activeClarification = DirectorMessageReducer.findLatestClarification(uiMessages),
            ).withLatestShot()
        }

        val actionIdsToRefresh = buildSet {
            addAll(extracted.keys)
            detail.latestPlan?.actionId?.takeIf { it.isNotBlank() }?.let(::add)
        }
        actionIdsToRefresh.forEach { actionId ->
            viewModelScope.launch { refreshAction(actionId) }
        }
    }

    private suspend fun checkActivityOnce(conversationId: String) {
        directorRepository.getConversationActivity(conversationId).onSuccess { activity ->
            if (_uiState.value.conversationId != conversationId) return@onSuccess
            _uiState.update { state ->
                state.copy(
                    directorWorking = activity.directorWorking && !state.isStreaming,
                    isFollowing = activity.following,
                    contextUsage = activity.contextUsage ?: state.contextUsage,
                )
            }
        }
    }

    fun refreshConversations() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoadingConversations = true) }
            directorRepository.listConversations().fold(
                onSuccess = { list ->
                    val sorted = DirectorMessageReducer.sortConversations(list)
                    _uiState.update { state ->
                        val activeTitle = sorted.firstOrNull { it.id == state.conversationId }?.title
                        state.copy(
                            conversations = sorted,
                            isLoadingConversations = false,
                            conversationTitle = activeTitle?.takeIf { it.isNotBlank() } ?: state.conversationTitle,
                        )
                    }
                },
                onFailure = { throwable ->
                    _uiState.update {
                        it.copy(
                            isLoadingConversations = false,
                            bannerMessage = ApiErrorParser.parseThrowable(throwable).message,
                        )
                    }
                },
            )
        }
    }

    fun renameConversation(id: String, title: String) {
        val clean = title.trim()
        if (clean.isEmpty()) return
        viewModelScope.launch {
            directorRepository.updateConversation(conversationId = id, title = clean).fold(
                onSuccess = { updated ->
                    _uiState.update { state ->
                        val nextList = state.conversations.map { item ->
                            if (item.id == id) {
                                item.copy(
                                    title = updated.title.ifBlank { clean },
                                    pinnedAt = updated.pinnedAt ?: item.pinnedAt,
                                )
                            } else {
                                item
                            }
                        }
                        state.copy(
                            conversations = DirectorMessageReducer.sortConversations(nextList),
                            conversationTitle = if (state.conversationId == id) {
                                updated.title.ifBlank { clean }
                            } else {
                                state.conversationTitle
                            },
                            bannerMessage = "已重命名对话",
                        )
                    }
                },
                onFailure = { throwable ->
                    _uiState.update { it.copy(bannerMessage = ApiErrorParser.parseThrowable(throwable).message) }
                },
            )
        }
    }

    fun togglePinConversation(id: String, pinned: Boolean) {
        viewModelScope.launch {
            directorRepository.updateConversation(conversationId = id, pinned = pinned).fold(
                onSuccess = { updated ->
                    _uiState.update { state ->
                        val nextList = state.conversations.map { item ->
                            if (item.id == id) {
                                item.copy(
                                    pinned = pinned,
                                    pinnedAt = if (pinned) (updated.pinnedAt ?: (System.currentTimeMillis() / 1000.0)) else null,
                                )
                            } else {
                                item
                            }
                        }
                        state.copy(
                            conversations = DirectorMessageReducer.sortConversations(nextList),
                            bannerMessage = if (pinned) "已置顶对话" else "已取消置顶",
                        )
                    }
                },
                onFailure = { throwable ->
                    _uiState.update { it.copy(bannerMessage = ApiErrorParser.parseThrowable(throwable).message) }
                },
            )
        }
    }

    fun deleteConversation(id: String) {
        viewModelScope.launch {
            directorRepository.deleteConversation(id).fold(
                onSuccess = {
                    val wasCurrent = _uiState.value.conversationId == id
                    _uiState.update { state ->
                        state.copy(
                            conversations = state.conversations.filterNot { it.id == id },
                            bannerMessage = "对话已删除",
                        )
                    }
                    if (wasCurrent) {
                        enterConversation(ConversationSwitch())
                    }
                },
                onFailure = { throwable ->
                    _uiState.update { it.copy(bannerMessage = ApiErrorParser.parseThrowable(throwable).message) }
                },
            )
        }
    }

    fun stopConversationRetries() {
        val convId = _uiState.value.conversationId
        if (convId.isBlank() || _uiState.value.isStoppingRetries) return
        viewModelScope.launch {
            _uiState.update { it.copy(isStoppingRetries = true) }
            directorRepository.stopConversationRetries(convId).fold(
                onSuccess = { result ->
                    _uiState.update {
                        it.copy(
                            isStoppingRetries = false,
                            bannerMessage = result.message.ifBlank { "已停止本对话重试" },
                        )
                    }
                    checkActivityOnce(convId)
                    _uiState.value.actionViews.keys.forEach { actionId ->
                        launch { refreshAction(actionId) }
                    }
                },
                onFailure = { throwable ->
                    _uiState.update {
                        it.copy(
                            isStoppingRetries = false,
                            bannerMessage = ApiErrorParser.parseThrowable(throwable).message,
                        )
                    }
                },
            )
        }
    }

    fun uploadAttachments(uris: List<Uri>, expectedKind: String? = null) {
        if (uris.isEmpty()) return
        val current = _uiState.value.attachments
        val remainingRoom = (MAX_ATTACHMENTS - current.size).coerceAtLeast(0)
        if (remainingRoom <= 0) {
            _uiState.update { it.copy(bannerMessage = "每条消息最多附带 $MAX_ATTACHMENTS 个参考素材") }
            return
        }

        val accepted = uris.take(remainingRoom)
        if (uris.size > remainingRoom) {
            _uiState.update { it.copy(bannerMessage = "每条消息最多附带 $MAX_ATTACHMENTS 个参考素材，超出部分已忽略") }
        }

        accepted.forEach { uri ->
            val metadata = uploadRepository.readMetadata(uri)
            val mime = metadata.mimeType?.lowercase().orEmpty()
            val mediaType = when {
                mime.startsWith("video/") -> "video"
                mime.startsWith("audio/") -> "audio"
                mime.startsWith("image/") -> "image"
                !expectedKind.isNullOrBlank() -> expectedKind
                else -> "image"
            }
            val localKey = "att-${UUID.randomUUID()}"
            val pendingItem = UploadedReferenceItem(
                localKey = localKey,
                name = metadata.fileName,
                mediaType = mediaType,
                localUriString = uri.toString(),
                isUploading = true,
                uploadProgress = 0f,
            )
            _uiState.update { state ->
                state.copy(attachments = state.attachments + pendingItem)
            }
            startUploadJob(localKey, uri)
        }
    }

    private fun startUploadJob(localKey: String, uri: Uri) {
        uploadJobs[localKey]?.cancel()
        uploadJobs[localKey] = viewModelScope.launch {
            uploadRepository.uploadReferenceFlow(uri, idempotencyKey = localKey).collect { uploadState ->
                when (uploadState) {
                    is UploadState.Progress -> {
                        updateAttachment(localKey) { item ->
                            item.copy(isUploading = true, uploadProgress = uploadState.fraction, error = null)
                        }
                    }

                    is UploadState.Success -> {
                        updateAttachment(localKey) { it.withDirectorUpload(uploadState.response) }
                    }

                    is UploadState.Error -> {
                        updateAttachment(localKey) { item ->
                            item.copy(isUploading = false, error = uploadState.message)
                        }
                    }
                }
            }
        }
    }

    fun retryAttachmentUpload(localKey: String) {
        val item = _uiState.value.attachments.firstOrNull { it.localKey == localKey } ?: return
        val uriString = item.localUriString ?: return
        val uri = runCatching { Uri.parse(uriString) }.getOrNull() ?: return
        updateAttachment(localKey) { it.copy(isUploading = true, uploadProgress = 0f, error = null) }
        startUploadJob(localKey, uri)
    }

    fun removeAttachment(localKey: String) {
        uploadJobs.remove(localKey)?.cancel()
        _uiState.update { state ->
            state.copy(attachments = state.attachments.filterNot { it.localKey == localKey })
        }
    }

    fun attachLibraryAsset(asset: LibraryAsset) {
        val current = _uiState.value.attachments
        if (current.any { it.id == asset.id }) {
            _uiState.update { it.copy(bannerMessage = "已附加资产「${asset.name}」") }
            return
        }
        if (current.size >= MAX_ATTACHMENTS) {
            _uiState.update { it.copy(bannerMessage = "每条消息最多附带 $MAX_ATTACHMENTS 个参考素材") }
            return
        }
        val item = libraryAssetToReferenceItem(asset)
        _uiState.update { state ->
            state.copy(
                attachments = state.attachments + item,
                bannerMessage = "已附加资产「${asset.name}」",
            )
        }
    }

    fun startNewConversationWithBrief(briefText: String, assets: List<LibraryAsset>) {
        val readyAttachments = assets
            .distinctBy { it.id }
            .take(MAX_ATTACHMENTS)
            .map(::libraryAssetToReferenceItem)
        requestSwitch(ConversationSwitch(brief = briefText, briefAttachments = readyAttachments))
    }

    private fun libraryAssetToReferenceItem(asset: LibraryAsset): UploadedReferenceItem {
        val resolvedUrl = serverConfigStore.currentConfig.resolveUrl(
            asset.thumbUrl?.takeIf { it.isNotBlank() } ?: "/agent/uploads/${asset.id}",
        )
        return UploadedReferenceItem(
            localKey = "lib-${asset.id}",
            id = asset.id,
            name = asset.name.ifBlank { "资产" },
            mediaType = asset.mediaType.ifBlank { "image" },
            localUriString = resolvedUrl,
            uploadProgress = 1f,
            isUploading = false,
        )
    }

    private fun updateAttachment(localKey: String, transform: (UploadedReferenceItem) -> UploadedReferenceItem) {
        _uiState.update { state ->
            state.copy(
                attachments = state.attachments.map { if (it.localKey == localKey) transform(it) else it },
            )
        }
    }

    private fun cancelAllUploads() {
        uploadJobs.values.forEach { it.cancel() }
        uploadJobs.clear()
    }

    fun setReasoningEffort(effort: DirectorReasoningEffort) {
        _uiState.update { it.copy(reasoningEffort = effort) }
    }

    fun setExecutionMode(conversationId: String, mode: DirectorExecutionMode) {
        if (ownsLogin()) _uiState.update { it.chooseExecutionMode(conversationId, mode) }
    }

    fun setVideoMode(mode: DirectorVideoMode) {
        _uiState.update { it.copy(videoMode = mode) }
    }

    fun setModelChoice(choice: DirectorModelChoice) {
        val availability = _uiState.value.modelAvailability
        if (choice == DirectorModelChoice.UNCENSORED && !availability.uncensoredEligible) {
            val msg = when {
                availability.uncensoredSetupRequired -> "无审查模型尚未完成配置，暂不可用"
                else -> "无审查模型仅对 Plus 及以上充值档位用户开放"
            }
            _uiState.update { it.copy(bannerMessage = msg) }
            return
        }
        _uiState.update { it.copy(modelChoice = choice) }
    }

    fun setForeground(visible: Boolean) {
        _uiState.update { it.copy(foreground = visible) }
        // Do not reload the conversation over an unsent draft or an open shot editor.
        _uiState.value.visiblePlanIds().forEach(::refreshAction)
    }

    fun refreshAction(actionId: String) {
        if (actionId.isBlank() || !_uiState.value.containsAction(actionId)) return
        val selection = selectionVersion
        val before = _uiState.value.actionViews[actionId]
        viewModelScope.launch {
            directorRepository.getAction(actionId).onSuccess { latest ->
                if (selection != selectionVersion || latest.actionId != actionId) return@onSuccess
                val current = _uiState.value.actionViews[actionId]
                if (current != null && current !== before && latest.updatedAt <= current.updatedAt) return@onSuccess
                applyUpdatedActionView(latest)
            }
        }
    }

    private fun applyUpdatedActionView(latest: StudioActionView) {
        val previous = _uiState.value
        val next = previous.withUpdatedAction(latest)
        if (next === previous) return
        val prevSignature = lastChargeSignatures[latest.actionId]
        val nextSignature = DirectorMessageReducer.actionChargeSignature(next.actionViews.getValue(latest.actionId))
        lastChargeSignatures[latest.actionId] = nextSignature
        _uiState.value = next

        if (prevSignature != null && prevSignature != nextSignature) {
            viewModelScope.launch { authRepository.refreshSession() }
        }
    }

    fun approveAction(actionId: String, payload: ActionApprovalPayload) {
        if (!_uiState.value.containsAction(actionId) || actionId in _uiState.value.busyActionIds) return
        val plan = _uiState.value.actionViews[actionId]
        if (plan?.kind == "generation_plan" && (!plan.canApprovePlan || plan.updatedAt != payload.expectedUpdatedAt)) {
            refreshAction(actionId)
            return
        }
        viewModelScope.launch {
            setActionBusy(actionId, busy = true, clearError = true)
            directorRepository.approveAction(
                actionId = actionId,
                payload = payload,
            ).fold(
                onSuccess = { updated ->
                    applyUpdatedActionView(updated)
                    setActionBusy(actionId, busy = false)
                    authRepository.refreshSession()
                    if (updated.kind == "generation_plan" && _uiState.value.containsAction(actionId)) {
                        _uiState.update { it.copy(isFollowing = true) }
                        checkActivityOnce(_uiState.value.conversationId)
                    }
                },
                onFailure = { throwable ->
                    val parsed = ApiErrorParser.parseThrowable(throwable)
                    setActionBusy(actionId, busy = false, error = parsed.message)
                    refreshAction(actionId)
                },
            )
        }
    }

    fun dismissAction(actionId: String) {
        viewModelScope.launch {
            setActionBusy(actionId, busy = true, clearError = true)
            directorRepository.dismissAction(actionId).fold(
                onSuccess = { updated ->
                    applyUpdatedActionView(updated)
                    setActionBusy(actionId, busy = false)
                },
                onFailure = { throwable ->
                    setActionBusy(actionId, busy = false, error = ApiErrorParser.parseThrowable(throwable).message)
                    refreshAction(actionId)
                },
            )
        }
    }

    fun toggleAutopilot(actionId: String, enabled: Boolean, expectedUpdatedAt: Double) {
        val state = _uiState.value
        if (!state.containsAction(actionId) || actionId in state.busyActionIds) return
        val current = state.actionViews[actionId]
        if (enabled && current != null && current.updatedAt != expectedUpdatedAt) {
            refreshAction(actionId)
            return
        }
        viewModelScope.launch {
            setActionBusy(actionId, busy = true, clearError = true)
            directorRepository.updateAutopilot(actionId, enabled, expectedUpdatedAt).fold(
                onSuccess = { updated ->
                    if (!_uiState.value.containsAction(actionId)) return@fold
                    applyUpdatedActionView(updated)
                    setActionBusy(actionId, busy = false)
                    checkActivityOnce(_uiState.value.conversationId)
                },
                onFailure = { throwable ->
                    setActionBusy(actionId, busy = false, error = ApiErrorParser.parseThrowable(throwable).message)
                    refreshAction(actionId)
                },
            )
        }
    }

    fun openShotEditor(actionId: String, shot: StudioPlanShot, updatedAt: Double) {
        _uiState.update {
            it.copy(
                editingShot = ShotEditorTarget(actionId = actionId, shot = shot, updatedAt = updatedAt),
                shotEditorError = null,
            )
        }
    }

    fun closeShotEditor() {
        _uiState.update {
            it.copy(
                editingShot = null,
                isSavingShot = false,
                shotEditorError = null,
            )
        }
    }

    fun saveShotEdit(actionId: String, index: Int, payload: ShotEditPayload) {
        val editor = _uiState.value.editingShot ?: return
        if (editor.actionId != actionId || editor.shot.index != index || _uiState.value.isSavingShot) return
        viewModelScope.launch {
            _uiState.update { it.copy(isSavingShot = true, shotEditorError = null) }
            setActionBusy(actionId, busy = true, clearError = true)
            directorRepository.editShot(actionId, index, payload.copy(expectedUpdatedAt = editor.updatedAt)).fold(
                onSuccess = { updated ->
                    applyUpdatedActionView(updated)
                    setActionBusy(actionId, busy = false)
                    if (_uiState.value.editingShot !== editor) return@fold
                    _uiState.update {
                        it.copy(
                            editingShot = null,
                            isSavingShot = false,
                            shotEditorError = null,
                            bannerMessage = "分镜修改已保存",
                        )
                    }
                },
                onFailure = { throwable ->
                    val message = ApiErrorParser.parseThrowable(throwable).message
                    setActionBusy(actionId, busy = false, error = message)
                    refreshAction(actionId)
                    if (_uiState.value.editingShot !== editor) return@fold
                    _uiState.update {
                        it.copy(
                            isSavingShot = false,
                            shotEditorError = message,
                        )
                    }
                },
            )
        }
    }

    fun openShotTakes(actionId: String, shot: StudioPlanShot, updatedAt: Double) {
        quoteJob?.cancel()
        _uiState.update {
            it.copy(
                takesSheet = ShotTakesTarget(actionId, shot, updatedAt),
                takesQuote = null,
                isLoadingTakesQuote = false,
                takesError = null,
            ).withLatestShot()
        }
    }

    fun closeShotTakes() {
        quoteJob?.cancel()
        _uiState.update {
            it.copy(takesSheet = null, takesQuote = null, isLoadingTakesQuote = false, takesError = null)
        }
    }

    fun dismissTakesQuote() {
        quoteJob?.cancel()
        _uiState.update { it.copy(takesQuote = null, isLoadingTakesQuote = false) }
    }

    private fun canUseTrial(target: ShotTakesTarget): Boolean {
        val state = _uiState.value
        return state.takesSheet == target && !target.shot.awaitingSettlement && target.actionId !in state.busyActionIds &&
            state.actionViews[target.actionId]?.status !in setOf("dismissed", "superseded", "failed")
    }

    fun quoteTake(target: ShotTakesTarget, kind: String) {
        if (!canUseTrial(target)) return
        quoteJob?.cancel()
        _uiState.update { it.copy(isLoadingTakesQuote = true, takesQuote = null, takesError = null) }
        quoteJob = viewModelScope.launch {
            val result = directorRepository.quoteTake(target.actionId, target.shot.index, kind)
            val current = _uiState.value.takesSheet
            if (current?.sheetId != target.sheetId || current.updatedAt != target.updatedAt ||
                !_uiState.value.isLoadingTakesQuote) return@launch
            result.fold(
                onSuccess = { quote ->
                    val payload = trialAttempts.bind(target, kind, quote)
                    _uiState.update {
                        it.copy(
                            isLoadingTakesQuote = false,
                            takesQuote = payload,
                            takesError = if (payload == null) STALE_TRIAL else null,
                        )
                    }
                    if (payload == null) refreshAction(target.actionId)
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(isLoadingTakesQuote = false, takesError = ApiErrorParser.parseThrowable(error).message)
                    }
                },
            )
        }
    }

    fun generateTake(target: ShotTakesTarget, payload: TakeGeneratePayload) {
        if (payload != _uiState.value.takesQuote || payload.expectedUpdatedAt != target.updatedAt) return
        val message = if (payload.kind == "frame") "已提交构图预览" else "已提交视频试拍"
        performTrial(target, message) {
            directorRepository.generateTake(target.actionId, target.shot.index, payload)
                .onSuccess { trialAttempts.acknowledge(payload) }
        }
    }

    fun selectTake(target: ShotTakesTarget, runId: String) {
        performTrial(target, "已采用此版本") {
            directorRepository.selectTake(target.actionId, target.shot.index, runId, target.updatedAt)
        }
    }

    private fun performTrial(
        target: ShotTakesTarget,
        success: String,
        submit: suspend () -> Result<StudioActionView>,
    ) {
        if (!canUseTrial(target)) return
        val actionId = target.actionId
        quoteJob?.cancel()
        setActionBusy(actionId, busy = true, clearError = true)
        _uiState.update { it.copy(takesError = null, isLoadingTakesQuote = false) }
        viewModelScope.launch {
            submit().fold(
                onSuccess = { updated ->
                    _uiState.update {
                        if (it.takesSheet?.sheetId != target.sheetId) it
                        else it.copy(takesQuote = null, takesError = null, bannerMessage = success)
                    }
                    applyUpdatedActionView(updated)
                    setActionBusy(actionId, busy = false)
                    authRepository.refreshSession()
                },
                onFailure = { throwable ->
                    val error = ApiErrorParser.parseThrowable(throwable)
                    setActionBusy(actionId, busy = false, error = error.message)
                    _uiState.update {
                        if (it.takesSheet?.sheetId != target.sheetId) it else it.copy(
                            takesQuote = if (error.statusCode == 409) null else it.takesQuote,
                            takesError = error.message,
                        )
                    }
                    refreshAction(actionId)
                },
            )
        }
    }

    private fun setActionBusy(actionId: String, busy: Boolean, clearError: Boolean = false, error: String? = null) {
        _uiState.update { state ->
            if (!state.containsAction(actionId) && actionId !in state.busyActionIds) return@update state
            val nextBusy = if (busy) state.busyActionIds + actionId else state.busyActionIds - actionId
            val nextErrors = state.actionErrors.toMutableMap().apply {
                if (clearError) remove(actionId)
                if (error != null) put(actionId, error)
            }
            state.copy(
                busyActionIds = nextBusy,
                actionErrors = nextErrors,
            )
        }
    }

    private fun loadStoredConversationId(): String? =
        prefs.getString(storedConversationKey, null)?.trim()?.takeIf { it.isNotEmpty() }

    private fun saveStoredConversationId(id: String) {
        prefs.edit().putString(storedConversationKey, id).apply()
    }

    override fun onCleared() {
        streamJob?.cancel()
        cancelAllUploads()
        super.onCleared()
    }

    companion object {
        private const val PREFS_NAME = "dreamina_director_prefs"
        private const val POLL_INTERVAL_MS = 4000L
        const val MAX_ATTACHMENTS = 9
        const val MAX_MESSAGE_CHARS = 4000

        fun factory(
            context: Context,
            userId: String,
            directorRepository: DirectorRepository,
            uploadRepository: UploadRepository,
            authRepository: AuthRepository,
            serverConfigStore: ServerConfigStore,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                return DirectorViewModel(
                    context = context.applicationContext,
                    userId = userId,
                    directorRepository = directorRepository,
                    uploadRepository = uploadRepository,
                    authRepository = authRepository,
                    serverConfigStore = serverConfigStore,
                ) as T
            }
        }
    }
}

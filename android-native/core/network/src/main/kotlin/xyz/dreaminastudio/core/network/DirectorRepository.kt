package xyz.dreaminastudio.core.network

import java.io.File
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.withContext
import xyz.dreaminastudio.core.model.ActionApprovalPayload
import xyz.dreaminastudio.core.model.AutopilotUpdatePayload
import xyz.dreaminastudio.core.model.ConversationUpdatePayload
import xyz.dreaminastudio.core.model.DirectorChatRequest
import xyz.dreaminastudio.core.model.DirectorConversationActivity
import xyz.dreaminastudio.core.model.DirectorConversationDetail
import xyz.dreaminastudio.core.model.DirectorConversationSummary
import xyz.dreaminastudio.core.model.DirectorConversationUpdateResponse
import xyz.dreaminastudio.core.model.DirectorDeleteResponse
import xyz.dreaminastudio.core.model.DirectorExecutionMode
import xyz.dreaminastudio.core.model.DirectorModelAvailability
import xyz.dreaminastudio.core.model.DirectorModelChoice
import xyz.dreaminastudio.core.model.DirectorReasoningEffort
import xyz.dreaminastudio.core.model.DirectorStopRetriesResponse
import xyz.dreaminastudio.core.model.DirectorUiMessage
import xyz.dreaminastudio.core.model.DirectorVideoMode
import xyz.dreaminastudio.core.model.DirectorWireTextPart
import xyz.dreaminastudio.core.model.DirectorWireUserMessage
import xyz.dreaminastudio.core.model.DirectorWireUserMetadata
import xyz.dreaminastudio.core.model.ShotEditPayload
import xyz.dreaminastudio.core.model.StudioActionView
import xyz.dreaminastudio.core.model.TakeGeneratePayload
import xyz.dreaminastudio.core.model.TakeQuoteResponse
import xyz.dreaminastudio.core.model.TakeSelectPayload

sealed interface DirectorChatStreamEvent {
    data class MessageUpdated(val message: DirectorUiMessage) : DirectorChatStreamEvent
    data class Completed(
        val message: DirectorUiMessage,
        val finishReason: String? = null,
    ) : DirectorChatStreamEvent
    data class Failed(
        val error: ParsedApiError,
        val partialMessage: DirectorUiMessage? = null,
    ) : DirectorChatStreamEvent
}

class DirectorRepository(
    private val api: DreaminaApi,
    private val chatStreamClient: DirectorChatStreamClient,
    pendingDirectory: (() -> File)? = null,
) {
    private val pending = pendingDirectory?.let(::PendingSubmissions)

    suspend fun getModels(): Result<DirectorModelAvailability> = apiCall {
        api.getDirectorModels()
    }

    suspend fun listConversations(): Result<List<DirectorConversationSummary>> = apiCall {
        api.getDirectorConversations()
    }

    suspend fun updateConversation(
        conversationId: String,
        title: String? = null,
        pinned: Boolean? = null,
    ): Result<DirectorConversationUpdateResponse> = apiCall {
        api.updateDirectorConversation(
            conversationId = conversationId,
            payload = ConversationUpdatePayload(title = title, pinned = pinned),
        )
    }

    suspend fun getConversation(
        conversationId: String,
        limit: Int? = null,
        before: Int? = null,
        version: Double? = null,
    ): Result<DirectorConversationDetail> = apiCall {
        api.getDirectorConversation(
            conversationId = conversationId,
            limit = limit,
            before = before,
            version = version,
        )
    }

    suspend fun getConversationActivity(
        conversationId: String,
    ): Result<DirectorConversationActivity> = apiCall {
        api.getDirectorConversationActivity(conversationId = conversationId)
    }

    suspend fun stopConversationRetries(
        conversationId: String,
    ): Result<DirectorStopRetriesResponse> = apiCall {
        api.stopDirectorConversationRetries(conversationId = conversationId)
    }

    suspend fun deleteConversation(
        conversationId: String,
    ): Result<DirectorDeleteResponse> = apiCall {
        api.deleteDirectorConversation(conversationId = conversationId)
    }

    suspend fun getAction(actionId: String): Result<StudioActionView> = apiCall {
        api.getDirectorAction(actionId = actionId)
    }

    suspend fun approveAction(
        actionId: String,
        payload: ActionApprovalPayload,
    ): Result<StudioActionView> = apiCall {
        api.approveDirectorAction(actionId = actionId, payload = payload)
    }

    suspend fun editShot(
        actionId: String,
        index: Int,
        payload: ShotEditPayload,
    ): Result<StudioActionView> = apiCall {
        api.editDirectorShot(actionId = actionId, index = index, payload = payload)
    }

    suspend fun quoteTake(
        actionId: String,
        index: Int,
        kind: String,
    ): Result<TakeQuoteResponse> = apiCall {
        api.quoteDirectorTake(actionId = actionId, index = index, kind = kind)
    }

    suspend fun generateTake(
        actionId: String,
        index: Int,
        payload: TakeGeneratePayload,
    ): Result<StudioActionView> = apiCall {
        api.generateDirectorTake(actionId = actionId, index = index, payload = payload)
    }

    suspend fun selectTake(
        actionId: String,
        index: Int,
        runId: String,
        expectedUpdatedAt: Double,
    ): Result<StudioActionView> = apiCall {
        api.selectDirectorTake(
            actionId = actionId,
            index = index,
            payload = TakeSelectPayload(runId = runId, expectedUpdatedAt = expectedUpdatedAt),
        )
    }

    suspend fun updateAutopilot(
        actionId: String,
        enabled: Boolean,
        expectedUpdatedAt: Double,
    ): Result<StudioActionView> = apiCall {
        api.updateDirectorAutopilot(
            actionId = actionId,
            payload = AutopilotUpdatePayload(enabled = enabled, expectedUpdatedAt = expectedUpdatedAt.takeIf { enabled }),
        )
    }

    suspend fun dismissAction(actionId: String): Result<StudioActionView> = apiCall {
        api.dismissDirectorAction(actionId = actionId)
    }

    fun streamRawChat(request: DirectorChatRequest): Flow<VercelAiStreamChunk> =
        chatStreamClient.streamChat(request)

    fun streamChat(
        conversationId: String,
        userText: String,
        userMessageId: String = UUID.randomUUID().toString(),
        referenceIds: List<String> = emptyList(),
        reasoningEffort: DirectorReasoningEffort = DirectorReasoningEffort.HIGH,
        videoMode: DirectorVideoMode = DirectorVideoMode.PRESET,
        modelChoice: DirectorModelChoice = DirectorModelChoice.NORMAL,
        assistantMessageId: String = "assistant-${UUID.randomUUID()}",
        submissionScope: String? = null,
        executionMode: DirectorExecutionMode = DirectorExecutionMode.CONFIRM,
    ): Flow<DirectorChatStreamEvent> = flow {
        val request = DirectorChatRequest(
            id = conversationId,
            trigger = "submit-message",
            messageId = userMessageId,
            messages = listOf(
                DirectorWireUserMessage(
                    id = userMessageId,
                    role = "user",
                    parts = listOf(DirectorWireTextPart(text = userText)),
                    metadata = referenceIds
                        .map { it.trim() }
                        .filter { it.isNotEmpty() }
                        .distinct()
                        .takeIf { it.isNotEmpty() }
                        ?.let { DirectorWireUserMetadata(referenceIds = it) },
                ),
            ),
            reasoningEffort = reasoningEffort.raw,
            videoMode = videoMode.raw,
            modelChoice = modelChoice.raw,
            executionMode = executionMode,
        )

        val accumulator = AssistantMessageStreamAccumulator(initialMessageId = assistantMessageId)
        var finishReason: String? = null
        var terminalEmitted = false

        try {
            // Capture the login before journal I/O. UI message/placeholder IDs
            // are local to an echo and must not affect the retry identity.
            val owner = chatStreamClient.currentOwner()
            val message = request.messages.single()
            val attempt = submissionScope?.let { scope ->
                withContext(Dispatchers.IO) {
                    val inputs = request.copy(messageId = "", messages = listOf(message.copy(id = "")))
                    val signature = DreaminaJson.instance.encodeToString(DirectorChatRequest.serializer(), inputs)
                    checkNotNull(pending).reserve(scope, "director-chat", signature)
                }
            }
            val wire = if (attempt == null) request else request.copy(
                messageId = attempt.key,
                messages = listOf(message.copy(id = attempt.key)),
            )
            chatStreamClient.streamChat(wire, owner).collect { chunk ->
                if (terminalEmitted) return@collect
                owner.checkCurrent()
                when (chunk) {
                    is VercelAiStreamChunk.Error -> {
                        val updated = accumulator.apply(chunk)
                        terminalEmitted = true
                        emit(
                            DirectorChatStreamEvent.Failed(
                                error = ParsedApiError(statusCode = 0, message = chunk.errorText),
                                partialMessage = updated,
                            ),
                        )
                    }
                    is VercelAiStreamChunk.Finish -> {
                        finishReason = chunk.finishReason
                        val updated = accumulator.apply(chunk)
                        emit(DirectorChatStreamEvent.MessageUpdated(updated))
                    }
                    VercelAiStreamChunk.Done -> {
                        if (finishReason == "error") return@collect
                        val finalMessage = accumulator.apply(chunk)
                        if (attempt != null) withContext(Dispatchers.IO) {
                            checkNotNull(pending).acknowledge(attempt)
                        }
                        owner.checkCurrent()
                        terminalEmitted = true
                        emit(
                            DirectorChatStreamEvent.Completed(
                                message = finalMessage,
                                finishReason = finishReason,
                            ),
                        )
                    }
                    else -> {
                        val updated = accumulator.apply(chunk)
                        emit(DirectorChatStreamEvent.MessageUpdated(updated))
                    }
                }
            }
            if (!terminalEmitted) {
                accumulator.closeAllStreaming()
                emit(
                    DirectorChatStreamEvent.Failed(
                        error = ParsedApiError(0, "导演回复中断，任务可能已执行。请先核对对话和任务记录。"),
                        partialMessage = accumulator.snapshotOrNull(),
                    ),
                )
            }
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (throwable: Throwable) {
            accumulator.closeAllStreaming()
            emit(
                DirectorChatStreamEvent.Failed(
                    error = ApiErrorParser.parseThrowable(throwable),
                    partialMessage = accumulator.snapshotOrNull(),
                ),
            )
        }
    }

    private suspend inline fun <T> apiCall(crossinline block: suspend () -> T): Result<T> =
        withContext(Dispatchers.IO) {
            try {
                Result.success(block())
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (throwable: Throwable) {
                Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
            }
        }
}

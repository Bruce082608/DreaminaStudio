package xyz.dreaminastudio.core.network

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import xyz.dreaminastudio.core.model.DirectorMessagePart
import xyz.dreaminastudio.core.model.DirectorMessageTextParser
import xyz.dreaminastudio.core.model.DirectorUiMessage
import xyz.dreaminastudio.core.model.DirectorWireMessage

/**
 * Vercel AI SDK v6 SSE stream chunks emitted by `/studio-agent/chat`.
 */
sealed interface VercelAiStreamChunk {
    data class Start(
        val messageId: String? = null,
        val messageMetadata: JsonElement? = null,
    ) : VercelAiStreamChunk

    data object StartStep : VercelAiStreamChunk

    data object FinishStep : VercelAiStreamChunk

    data class TextStart(val id: String) : VercelAiStreamChunk

    data class TextDelta(
        val id: String,
        val delta: String,
    ) : VercelAiStreamChunk

    data class TextEnd(val id: String) : VercelAiStreamChunk

    data class ReasoningStart(val id: String) : VercelAiStreamChunk

    data class ReasoningDelta(
        val id: String,
        val delta: String,
    ) : VercelAiStreamChunk

    data class ReasoningEnd(val id: String) : VercelAiStreamChunk

    data class ToolInputStart(
        val toolCallId: String,
        val toolName: String,
        val dynamic: Boolean? = null,
        val providerExecuted: Boolean? = null,
    ) : VercelAiStreamChunk

    data class ToolInputDelta(
        val toolCallId: String,
        val inputTextDelta: String,
    ) : VercelAiStreamChunk

    data class ToolInputAvailable(
        val toolCallId: String,
        val toolName: String,
        val input: JsonElement? = null,
        val dynamic: Boolean? = null,
        val providerExecuted: Boolean? = null,
    ) : VercelAiStreamChunk

    data class ToolInputError(
        val toolCallId: String,
        val toolName: String,
        val input: JsonElement? = null,
        val errorText: String,
        val dynamic: Boolean? = null,
        val providerExecuted: Boolean? = null,
    ) : VercelAiStreamChunk

    data class ToolOutputAvailable(
        val toolCallId: String,
        val output: JsonElement? = null,
        val preliminary: Boolean? = null,
        val dynamic: Boolean? = null,
        val providerExecuted: Boolean? = null,
    ) : VercelAiStreamChunk

    data class ToolOutputError(
        val toolCallId: String,
        val errorText: String,
        val dynamic: Boolean? = null,
        val providerExecuted: Boolean? = null,
    ) : VercelAiStreamChunk

    data class Error(val errorText: String) : VercelAiStreamChunk

    data class Finish(
        val finishReason: String? = null,
        val messageMetadata: JsonElement? = null,
    ) : VercelAiStreamChunk

    data object Done : VercelAiStreamChunk
}

object VercelAiStreamParser {

    fun parseDataLine(data: String): VercelAiStreamChunk? {
        val trimmed = data.trim()
        if (trimmed.isEmpty()) return null
        if (trimmed == "[DONE]") return VercelAiStreamChunk.Done

        val obj = runCatching {
            DreaminaJson.instance.parseToJsonElement(trimmed) as? JsonObject
        }.getOrNull() ?: return null

        return when (obj.stringOrNull("type")) {
            "start" -> VercelAiStreamChunk.Start(
                messageId = obj.stringOrNull("messageId"),
                messageMetadata = obj["messageMetadata"],
            )
            "start-step" -> VercelAiStreamChunk.StartStep
            "finish-step" -> VercelAiStreamChunk.FinishStep
            "text-start" -> {
                val id = obj.stringOrNull("id") ?: return null
                VercelAiStreamChunk.TextStart(id = id)
            }
            "text-delta" -> {
                val id = obj.stringOrNull("id") ?: return null
                val delta = obj.stringOrNull("delta") ?: ""
                VercelAiStreamChunk.TextDelta(id = id, delta = delta)
            }
            "text-end" -> {
                val id = obj.stringOrNull("id") ?: return null
                VercelAiStreamChunk.TextEnd(id = id)
            }
            "reasoning-start" -> {
                val id = obj.stringOrNull("id") ?: return null
                VercelAiStreamChunk.ReasoningStart(id = id)
            }
            "reasoning-delta" -> {
                val id = obj.stringOrNull("id") ?: return null
                val delta = obj.stringOrNull("delta") ?: ""
                VercelAiStreamChunk.ReasoningDelta(id = id, delta = delta)
            }
            "reasoning-end" -> {
                val id = obj.stringOrNull("id") ?: return null
                VercelAiStreamChunk.ReasoningEnd(id = id)
            }
            "tool-input-start" -> {
                val toolCallId = obj.stringOrNull("toolCallId") ?: return null
                val toolName = obj.stringOrNull("toolName") ?: return null
                VercelAiStreamChunk.ToolInputStart(
                    toolCallId = toolCallId,
                    toolName = toolName,
                    dynamic = obj.booleanOrNull("dynamic"),
                    providerExecuted = obj.booleanOrNull("providerExecuted"),
                )
            }
            "tool-input-delta" -> {
                val toolCallId = obj.stringOrNull("toolCallId") ?: return null
                val inputTextDelta = obj.stringOrNull("inputTextDelta") ?: ""
                VercelAiStreamChunk.ToolInputDelta(
                    toolCallId = toolCallId,
                    inputTextDelta = inputTextDelta,
                )
            }
            "tool-input-available" -> {
                val toolCallId = obj.stringOrNull("toolCallId") ?: return null
                val toolName = obj.stringOrNull("toolName") ?: return null
                VercelAiStreamChunk.ToolInputAvailable(
                    toolCallId = toolCallId,
                    toolName = toolName,
                    input = obj["input"],
                    dynamic = obj.booleanOrNull("dynamic"),
                    providerExecuted = obj.booleanOrNull("providerExecuted"),
                )
            }
            "tool-input-error" -> {
                val toolCallId = obj.stringOrNull("toolCallId") ?: return null
                val toolName = obj.stringOrNull("toolName") ?: return null
                VercelAiStreamChunk.ToolInputError(
                    toolCallId = toolCallId,
                    toolName = toolName,
                    input = obj["input"],
                    errorText = obj.stringOrNull("errorText") ?: "",
                    dynamic = obj.booleanOrNull("dynamic"),
                    providerExecuted = obj.booleanOrNull("providerExecuted"),
                )
            }
            "tool-output-available" -> {
                val toolCallId = obj.stringOrNull("toolCallId") ?: return null
                VercelAiStreamChunk.ToolOutputAvailable(
                    toolCallId = toolCallId,
                    output = obj["output"],
                    preliminary = obj.booleanOrNull("preliminary"),
                    dynamic = obj.booleanOrNull("dynamic"),
                    providerExecuted = obj.booleanOrNull("providerExecuted"),
                )
            }
            "tool-output-error" -> {
                val toolCallId = obj.stringOrNull("toolCallId") ?: return null
                VercelAiStreamChunk.ToolOutputError(
                    toolCallId = toolCallId,
                    errorText = obj.stringOrNull("errorText") ?: "",
                    dynamic = obj.booleanOrNull("dynamic"),
                    providerExecuted = obj.booleanOrNull("providerExecuted"),
                )
            }
            "error" -> VercelAiStreamChunk.Error(
                errorText = obj.stringOrNull("errorText") ?: "AI 导演回复失败，请稍后重试",
            )
            "finish" -> VercelAiStreamChunk.Finish(
                finishReason = obj.stringOrNull("finishReason"),
                messageMetadata = obj["messageMetadata"],
            )
            else -> null
        }
    }

    /**
     * Converts a stored `UIMessage` returned by `GET /studio-agent/conversations/{id}` into a
     * domain [DirectorUiMessage].
     */
    fun parseWireMessage(wire: DirectorWireMessage): DirectorUiMessage {
        val parts = mutableListOf<DirectorMessagePart>()
        val rawTextBuilder = StringBuilder()

        wire.parts.forEachIndexed { index, partObj ->
            val type = partObj.stringOrNull("type") ?: return@forEachIndexed
            when {
                type == "text" -> {
                    val text = partObj.stringOrNull("text") ?: ""
                    if (rawTextBuilder.isNotEmpty() && text.isNotEmpty()) {
                        rawTextBuilder.append('\n')
                    }
                    rawTextBuilder.append(text)
                    parts.add(
                        DirectorMessagePart.Text(
                            id = "${wire.id}-text-$index",
                            text = text,
                            isStreaming = partObj.stringOrNull("state") == "streaming",
                        ),
                    )
                }
                type == "reasoning" -> {
                    val id = partObj.stringOrNull("id")?.takeIf { it.isNotBlank() }
                        ?: "${wire.id}-reasoning-$index"
                    parts.add(
                        DirectorMessagePart.Reasoning(
                            id = id,
                            text = partObj.stringOrNull("text") ?: "",
                            isStreaming = partObj.stringOrNull("state") == "streaming",
                        ),
                    )
                }
                type == "dynamic-tool" || type.startsWith("tool-") -> {
                    val toolName = if (type == "dynamic-tool") {
                        partObj.stringOrNull("toolName").orEmpty()
                    } else {
                        type.removePrefix("tool-")
                    }
                    if (toolName.isNotBlank()) {
                        val toolCallId = partObj.stringOrNull("toolCallId")?.takeIf { it.isNotBlank() }
                            ?: "${wire.id}-tool-$index"
                        parts.add(
                            DirectorMessagePart.ToolCall(
                                toolCallId = toolCallId,
                                toolName = toolName,
                                state = partObj.stringOrNull("state") ?: "input-available",
                                input = partObj["input"],
                                output = partObj["output"],
                                errorText = partObj.stringOrNull("errorText"),
                            ),
                        )
                    }
                }
            }
        }

        val metadataRefs = (wire.metadata?.get("referenceIds") as? JsonArray)
            ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull?.trim()?.takeIf { id -> id.isNotEmpty() } }
            ?: emptyList()

        val embeddedRefs = if (wire.role == "user" && rawTextBuilder.isNotEmpty()) {
            DirectorMessageTextParser.splitAttachments(rawTextBuilder.toString()).references.map { it.id }
        } else {
            emptyList()
        }

        val referenceIds = (metadataRefs + embeddedRefs).distinct()

        return DirectorUiMessage(
            id = wire.id,
            role = wire.role,
            parts = parts,
            referenceIds = referenceIds,
        )
    }
}

/**
 * Incrementally reduces [VercelAiStreamChunk] events into a [DirectorUiMessage].
 */
class AssistantMessageStreamAccumulator(
    initialMessageId: String = "",
) {
    private var messageId: String = initialMessageId
    private val parts = mutableListOf<DirectorMessagePart>()
    private val toolInputBuffers = mutableMapOf<String, StringBuilder>()
    private var hasReceivedChunk = false

    fun apply(chunk: VercelAiStreamChunk): DirectorUiMessage {
        hasReceivedChunk = true
        when (chunk) {
            is VercelAiStreamChunk.Start -> {
                val incomingId = chunk.messageId?.trim().orEmpty()
                if (incomingId.isNotEmpty()) {
                    messageId = incomingId
                }
            }
            VercelAiStreamChunk.StartStep,
            VercelAiStreamChunk.FinishStep,
            -> Unit

            is VercelAiStreamChunk.TextStart -> upsertText(chunk.id, delta = "", streaming = true)
            is VercelAiStreamChunk.TextDelta -> upsertText(chunk.id, delta = chunk.delta, streaming = true)
            is VercelAiStreamChunk.TextEnd -> closeText(chunk.id)

            is VercelAiStreamChunk.ReasoningStart -> upsertReasoning(chunk.id, delta = "", streaming = true)
            is VercelAiStreamChunk.ReasoningDelta -> upsertReasoning(chunk.id, delta = chunk.delta, streaming = true)
            is VercelAiStreamChunk.ReasoningEnd -> closeReasoning(chunk.id)

            is VercelAiStreamChunk.ToolInputStart -> {
                toolInputBuffers[chunk.toolCallId] = StringBuilder()
                upsertToolCall(
                    toolCallId = chunk.toolCallId,
                    defaultToolName = chunk.toolName,
                ) { existing ->
                    existing?.copy(
                        toolName = chunk.toolName,
                        state = "input-streaming",
                    ) ?: DirectorMessagePart.ToolCall(
                        toolCallId = chunk.toolCallId,
                        toolName = chunk.toolName,
                        state = "input-streaming",
                    )
                }
            }
            is VercelAiStreamChunk.ToolInputDelta -> {
                val buffer = toolInputBuffers.getOrPut(chunk.toolCallId) { StringBuilder() }
                buffer.append(chunk.inputTextDelta)
                val parsedPartial = runCatching {
                    DreaminaJson.instance.parseToJsonElement(buffer.toString())
                }.getOrNull()
                if (parsedPartial != null) {
                    upsertToolCall(
                        toolCallId = chunk.toolCallId,
                        defaultToolName = "",
                    ) { existing ->
                        existing?.copy(input = parsedPartial) ?: DirectorMessagePart.ToolCall(
                            toolCallId = chunk.toolCallId,
                            toolName = "",
                            state = "input-streaming",
                            input = parsedPartial,
                        )
                    }
                }
            }
            is VercelAiStreamChunk.ToolInputAvailable -> {
                toolInputBuffers.remove(chunk.toolCallId)
                upsertToolCall(
                    toolCallId = chunk.toolCallId,
                    defaultToolName = chunk.toolName,
                ) { existing ->
                    existing?.copy(
                        toolName = chunk.toolName,
                        state = "input-available",
                        input = chunk.input,
                    ) ?: DirectorMessagePart.ToolCall(
                        toolCallId = chunk.toolCallId,
                        toolName = chunk.toolName,
                        state = "input-available",
                        input = chunk.input,
                    )
                }
            }
            is VercelAiStreamChunk.ToolInputError -> {
                toolInputBuffers.remove(chunk.toolCallId)
                upsertToolCall(
                    toolCallId = chunk.toolCallId,
                    defaultToolName = chunk.toolName,
                ) { existing ->
                    existing?.copy(
                        toolName = chunk.toolName,
                        state = "output-error",
                        input = chunk.input ?: existing.input,
                        errorText = chunk.errorText,
                    ) ?: DirectorMessagePart.ToolCall(
                        toolCallId = chunk.toolCallId,
                        toolName = chunk.toolName,
                        state = "output-error",
                        input = chunk.input,
                        errorText = chunk.errorText,
                    )
                }
            }
            is VercelAiStreamChunk.ToolOutputAvailable -> {
                upsertToolCall(
                    toolCallId = chunk.toolCallId,
                    defaultToolName = "",
                ) { existing ->
                    existing?.copy(
                        state = "output-available",
                        output = chunk.output,
                        errorText = null,
                    ) ?: DirectorMessagePart.ToolCall(
                        toolCallId = chunk.toolCallId,
                        toolName = "",
                        state = "output-available",
                        output = chunk.output,
                    )
                }
            }
            is VercelAiStreamChunk.ToolOutputError -> {
                upsertToolCall(
                    toolCallId = chunk.toolCallId,
                    defaultToolName = "",
                ) { existing ->
                    existing?.copy(
                        state = "output-error",
                        errorText = chunk.errorText,
                    ) ?: DirectorMessagePart.ToolCall(
                        toolCallId = chunk.toolCallId,
                        toolName = "",
                        state = "output-error",
                        errorText = chunk.errorText,
                    )
                }
            }
            is VercelAiStreamChunk.Error,
            is VercelAiStreamChunk.Finish,
            VercelAiStreamChunk.Done,
            -> closeAllStreaming()
        }
        return snapshot()
    }

    fun closeAllStreaming() {
        for (i in parts.indices) {
            when (val part = parts[i]) {
                is DirectorMessagePart.Text -> if (part.isStreaming) {
                    parts[i] = part.copy(isStreaming = false)
                }
                is DirectorMessagePart.Reasoning -> if (part.isStreaming) {
                    parts[i] = part.copy(isStreaming = false)
                }
                is DirectorMessagePart.ToolCall -> Unit
            }
        }
    }

    fun snapshot(): DirectorUiMessage = DirectorUiMessage(
        id = messageId,
        role = "assistant",
        parts = parts.toList(),
    )

    fun snapshotOrNull(): DirectorUiMessage? =
        if (hasReceivedChunk || parts.isNotEmpty()) snapshot() else null

    private fun upsertText(id: String, delta: String, streaming: Boolean) {
        val index = parts.indexOfFirst { it is DirectorMessagePart.Text && it.id == id }
        if (index >= 0) {
            val current = parts[index] as DirectorMessagePart.Text
            parts[index] = current.copy(
                text = current.text + delta,
                isStreaming = streaming,
            )
        } else {
            parts.add(DirectorMessagePart.Text(id = id, text = delta, isStreaming = streaming))
        }
    }

    private fun closeText(id: String) {
        val index = parts.indexOfFirst { it is DirectorMessagePart.Text && it.id == id }
        if (index >= 0) {
            val current = parts[index] as DirectorMessagePart.Text
            parts[index] = current.copy(isStreaming = false)
        }
    }

    private fun upsertReasoning(id: String, delta: String, streaming: Boolean) {
        val index = parts.indexOfFirst { it is DirectorMessagePart.Reasoning && it.id == id }
        if (index >= 0) {
            val current = parts[index] as DirectorMessagePart.Reasoning
            parts[index] = current.copy(
                text = current.text + delta,
                isStreaming = streaming,
            )
        } else {
            parts.add(DirectorMessagePart.Reasoning(id = id, text = delta, isStreaming = streaming))
        }
    }

    private fun closeReasoning(id: String) {
        val index = parts.indexOfFirst { it is DirectorMessagePart.Reasoning && it.id == id }
        if (index >= 0) {
            val current = parts[index] as DirectorMessagePart.Reasoning
            parts[index] = current.copy(isStreaming = false)
        }
    }

    private inline fun upsertToolCall(
        toolCallId: String,
        defaultToolName: String,
        transform: (DirectorMessagePart.ToolCall?) -> DirectorMessagePart.ToolCall,
    ) {
        val index = parts.indexOfFirst { it is DirectorMessagePart.ToolCall && it.toolCallId == toolCallId }
        if (index >= 0) {
            val existing = parts[index] as DirectorMessagePart.ToolCall
            parts[index] = transform(existing)
        } else {
            parts.add(transform(null).let {
                if (it.toolName.isEmpty() && defaultToolName.isNotEmpty()) it.copy(toolName = defaultToolName) else it
            })
        }
    }
}

private fun JsonObject.stringOrNull(key: String): String? =
    (this[key] as? JsonPrimitive)?.contentOrNull

private fun JsonObject.booleanOrNull(key: String): Boolean? =
    (this[key] as? JsonPrimitive)?.booleanOrNull

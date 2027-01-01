package xyz.dreaminastudio.core.network

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.sse.EventSource
import okhttp3.sse.EventSourceListener
import okhttp3.sse.EventSources
import xyz.dreaminastudio.core.model.AgentRun
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

// Task and notification SSE send a heartbeat every 15 seconds. Keep a shorter
// caller-supplied limit, but do not pin a silent socket forever after sleep.
internal fun OkHttpClient.withHeartbeatTimeout(): OkHttpClient {
    val timeoutMs = readTimeoutMillis.takeIf { it in 1..45_000 } ?: 45_000
    return newBuilder().readTimeout(timeoutMs.toLong(), TimeUnit.MILLISECONDS)
        .retryOnConnectionFailure(true).build()
}

sealed interface AgentStreamEvent {
    data object Reconnected : AgentStreamEvent
    data class RunUpdated(val run: AgentRun) : AgentStreamEvent
    data class RunDeleted(val runId: String) : AgentStreamEvent
}

/**
 * Connects to `/agent/events` via OkHttp SSE with a heartbeat timeout and exponential backoff (2s -> 15s).
 */
class AgentEventStreamClient(
    baseOkHttpClient: OkHttpClient,
    private val onUnauthorized: suspend () -> Unit = {},
    private val currentLogin: () -> Any = { Unit },
) {
    private val sseClient = baseOkHttpClient.withHeartbeatTimeout()

    private val eventSourceFactory: EventSource.Factory = EventSources.createFactory(sseClient)

    fun events(): Flow<AgentStreamEvent> = events(RequestOwner(currentLogin))

    private fun events(owner: RequestOwner): Flow<AgentStreamEvent> = channelFlow {
        var backoffMs = INITIAL_BACKOFF_MS
        var reconnecting = false
        while (currentCoroutineContext().isActive && owner.isCurrent()) {
            val outcome = awaitSingleConnection(owner, reconnecting) { event ->
                // OkHttp invokes this on its SSE reader thread. Apply backpressure there
                // instead of discarding an update or deletion while the cache is busy.
                if (owner.isCurrent()) trySendBlocking(event)
            }
            reconnecting = true
            if (outcome.unauthorized && owner.isCurrent()) onUnauthorized()
            if (!currentCoroutineContext().isActive || !owner.isCurrent()) break
            backoffMs = if (outcome.opened) {
                INITIAL_BACKOFF_MS
            } else {
                (backoffMs * 2L).coerceAtMost(MAX_BACKOFF_MS)
            }
            val waitMs = if (outcome.unauthorized) MAX_BACKOFF_MS else backoffMs
            delay(waitMs)
        }
    }

    private suspend fun awaitSingleConnection(
        owner: RequestOwner,
        reconnecting: Boolean,
        onEvent: (AgentStreamEvent) -> Unit,
    ): ConnectionOutcome = suspendCancellableCoroutine { continuation ->
        var opened = false
        val request = Request.Builder()
            .tag(RequestOwner::class.java, owner)
            .url("${DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL}agent/events")
            .header("Accept", "text/event-stream")
            .header("Cache-Control", "no-cache")
            .build()

        val listener = object : EventSourceListener() {
            override fun onOpen(eventSource: EventSource, response: Response) {
                opened = true
                if (reconnecting) onEvent(AgentStreamEvent.Reconnected)
            }

            override fun onEvent(
                eventSource: EventSource,
                id: String?,
                type: String?,
                data: String,
            ) {
                if (data.isBlank()) return
                when (type) {
                    EVENT_AGENT_RUN -> {
                        val run = runCatching {
                            DreaminaJson.instance.decodeFromString(AgentRun.serializer(), data)
                        }.getOrNull()
                        if (run != null && run.id.isNotBlank()) {
                            onEvent(AgentStreamEvent.RunUpdated(run))
                        }
                    }
                    EVENT_AGENT_RUN_DELETED -> {
                        val runId = runCatching {
                            val obj = DreaminaJson.instance.parseToJsonElement(data) as? JsonObject
                            obj?.get("id")?.jsonPrimitive?.contentOrNull
                        }.getOrNull()
                        if (!runId.isNullOrBlank()) {
                            onEvent(AgentStreamEvent.RunDeleted(runId))
                        }
                    }
                }
            }

            override fun onClosed(eventSource: EventSource) {
                if (continuation.isActive) {
                    continuation.resume(ConnectionOutcome(opened = opened, unauthorized = false))
                }
            }

            override fun onFailure(
                eventSource: EventSource,
                t: Throwable?,
                response: Response?,
            ) {
                if (t is CancellationException) return
                val unauthorized = response?.code == 401 || response?.code == 403
                if (continuation.isActive) {
                    continuation.resume(ConnectionOutcome(opened = opened, unauthorized = unauthorized))
                }
            }
        }

        val eventSource = eventSourceFactory.newEventSource(request, listener)
        continuation.invokeOnCancellation {
            eventSource.cancel()
        }
    }

    private data class ConnectionOutcome(
        val opened: Boolean,
        val unauthorized: Boolean,
    )

    companion object {
        const val EVENT_AGENT_RUN = "agent_run"
        const val EVENT_AGENT_RUN_DELETED = "agent_run_deleted"
        const val INITIAL_BACKOFF_MS = 2_000L
        const val MAX_BACKOFF_MS = 15_000L
    }
}

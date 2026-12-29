package xyz.dreaminastudio.core.network

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.Serializable
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.sse.EventSource
import okhttp3.sse.EventSourceListener
import okhttp3.sse.EventSources
import xyz.dreaminastudio.core.model.NotificationRecord
import xyz.dreaminastudio.core.model.PublicUser
import java.math.BigDecimal
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

sealed interface NotificationStreamEvent {
    data class NewNotification(val notification: NotificationRecord) : NotificationStreamEvent
    data class AccountChanged(val creditBalance: Int? = null, val role: String? = null) : NotificationStreamEvent {
        fun shouldRefresh(user: PublicUser) = creditBalance != user.creditBalance || role != user.role
    }
    data object BannerChanged : NotificationStreamEvent
}

@Serializable
private data class SessionSnapshot(val creditBalance: Int, val role: String)

/**
 * Connects to `/notifications/stream?after=<cursor>` via OkHttp SSE with zero read timeout,
 * tracking the latest `createdAt` cursor across reconnects with exponential backoff (2s -> 15s).
 */
class NotificationStreamClient(
    sseOkHttpClient: OkHttpClient,
    private val onUnauthorized: suspend () -> Unit = {},
    private val currentLogin: () -> Any = { Unit },
) {
    private val streamClient: OkHttpClient = if (sseOkHttpClient.readTimeoutMillis == 0) {
        sseOkHttpClient
    } else {
        sseOkHttpClient.newBuilder()
            .readTimeout(0, TimeUnit.MILLISECONDS)
            .retryOnConnectionFailure(true)
            .build()
    }

    private val eventSourceFactory: EventSource.Factory = EventSources.createFactory(streamClient)

    fun events(initialAfter: Double = 0.0): Flow<NotificationStreamEvent> =
        events(initialAfter, RequestOwner(currentLogin))

    private fun events(initialAfter: Double, owner: RequestOwner): Flow<NotificationStreamEvent> = channelFlow {
        var backoffMs = INITIAL_BACKOFF_MS
        var cursor = initialAfter.coerceAtLeast(0.0)
        while (currentCoroutineContext().isActive && owner.isCurrent()) {
            val outcome = awaitSingleConnection(owner, afterCursor = cursor) { event ->
                // A banner refresh can hold up the collector during inbox catch-up.
                // Advance the resume cursor only after the bounded channel accepts the item.
                if (!owner.isCurrent() || trySendBlocking(event).isFailure) return@awaitSingleConnection
                if (event is NotificationStreamEvent.NewNotification && event.notification.createdAt > cursor) {
                    cursor = event.notification.createdAt
                }
            }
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
        afterCursor: Double,
        onEvent: (NotificationStreamEvent) -> Unit,
    ): ConnectionOutcome = suspendCancellableCoroutine { continuation ->
        var opened = false
        val url = "${DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL}notifications/stream"
            .toHttpUrl()
            .newBuilder()
            .addQueryParameter("after", formatCursor(afterCursor))
            .build()

        val request = Request.Builder()
            .tag(RequestOwner::class.java, owner)
            .url(url)
            .header("Accept", "text/event-stream")
            .header("Cache-Control", "no-cache")
            .build()

        val listener = object : EventSourceListener() {
            override fun onOpen(eventSource: EventSource, response: Response) {
                opened = true
            }

            override fun onEvent(
                eventSource: EventSource,
                id: String?,
                type: String?,
                data: String,
            ) {
                when (type) {
                    "account" -> onEvent(NotificationStreamEvent.AccountChanged())
                    "session" -> {
                        val snapshot = runCatching {
                            DreaminaJson.instance.decodeFromString(SessionSnapshot.serializer(), data)
                        }.getOrNull() ?: return
                        onEvent(NotificationStreamEvent.AccountChanged(snapshot.creditBalance, snapshot.role))
                    }
                    EVENT_BANNER -> onEvent(NotificationStreamEvent.BannerChanged)
                    EVENT_NOTIFICATION -> {
                        if (data.isBlank()) return
                        val record = runCatching {
                            DreaminaJson.instance.decodeFromString(NotificationRecord.serializer(), data)
                        }.getOrNull()
                        if (record != null && record.id.isNotBlank()) {
                            onEvent(NotificationStreamEvent.NewNotification(record))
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
        const val EVENT_NOTIFICATION = "notification"
        const val EVENT_BANNER = "banner"
        const val INITIAL_BACKOFF_MS = 2_000L
        const val MAX_BACKOFF_MS = 15_000L

        internal fun formatCursor(cursor: Double): String {
            if (!cursor.isFinite() || cursor <= 0.0) return "0"
            return BigDecimal.valueOf(cursor).stripTrailingZeros().toPlainString()
        }
    }
}

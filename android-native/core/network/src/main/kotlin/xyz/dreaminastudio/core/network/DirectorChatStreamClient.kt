package xyz.dreaminastudio.core.network

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import xyz.dreaminastudio.core.model.DirectorChatRequest
import java.util.concurrent.TimeUnit

/**
 * Streams `POST /studio-agent/chat` responses formatted using Vercel AI SDK v6 SSE chunks.
 */
class DirectorChatStreamClient(
    sseOkHttpClient: OkHttpClient,
    private val currentLogin: () -> Any = { Unit },
) {
    private val streamClient: OkHttpClient = if (sseOkHttpClient.readTimeoutMillis == 0) {
        sseOkHttpClient
    } else {
        sseOkHttpClient.newBuilder()
            .readTimeout(0, TimeUnit.MILLISECONDS)
            .build()
    }

    fun streamChat(request: DirectorChatRequest): Flow<VercelAiStreamChunk> =
        streamChat(request, RequestOwner(currentLogin))

    internal fun currentOwner() = RequestOwner(currentLogin)

    internal fun streamChat(request: DirectorChatRequest, owner: RequestOwner): Flow<VercelAiStreamChunk> = flow {
        owner.checkCurrent()
        val bodyJson = DreaminaJson.instance.encodeToString(DirectorChatRequest.serializer(), request)
        val httpRequest = Request.Builder()
            .tag(RequestOwner::class.java, owner)
            .url("${DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL}studio-agent/chat")
            .header("Accept", "text/event-stream")
            .header("Cache-Control", "no-cache")
            .post(bodyJson.toRequestBody(JSON_MEDIA_TYPE))
            .build()

        val call = streamClient.newCall(httpRequest)
        // The reader's own completion handler cannot fire until a blocking read
        // returns. A child job closes the call as soon as its parent is cancelled.
        val cancellation = Job(currentCoroutineContext()[Job])
        cancellation.invokeOnCompletion { cause ->
            if (cause != null) {
                call.cancel()
            }
        }

        try {
            val response = call.execute()
            response.use { resp ->
                if (!resp.isSuccessful) {
                    val errorBody = runCatching { resp.body?.string() }.getOrNull()
                    val headersMap = buildMap {
                        val headers = resp.headers
                        for (i in 0 until headers.size) {
                            put(headers.name(i), headers.value(i))
                        }
                    }
                    throw ApiException(
                        ApiErrorParser.parse(
                            statusCode = resp.code,
                            errorBody = errorBody,
                            headers = headersMap,
                        ),
                    )
                }

                val source = resp.body?.source()
                    ?: throw ApiException(ApiErrorParser.parse(statusCode = resp.code, errorBody = null))

                val dataLines = mutableListOf<String>()
                while (currentCoroutineContext().isActive) {
                    owner.checkCurrent()
                    val line = try {
                        source.readUtf8Line()
                    } catch (throwable: Throwable) {
                        if (!currentCoroutineContext().isActive || call.isCanceled()) {
                            throw CancellationException("Director chat stream cancelled", throwable)
                        }
                        throw throwable
                    } ?: break

                    owner.checkCurrent()
                    if (line.isEmpty()) {
                        if (dataLines.isNotEmpty()) {
                            val payload = dataLines.joinToString("\n")
                            dataLines.clear()
                            val chunk = VercelAiStreamParser.parseDataLine(payload)
                            if (chunk != null) {
                                emit(chunk)
                                if (chunk is VercelAiStreamChunk.Done) {
                                    return@use
                                }
                            }
                        }
                        continue
                    }
                    if (line.startsWith(":")) continue
                    if (line.startsWith("data:")) {
                        dataLines.add(line.removePrefix("data:").removePrefix(" "))
                    }
                }

                if (currentCoroutineContext().isActive && dataLines.isNotEmpty()) {
                    val payload = dataLines.joinToString("\n")
                    dataLines.clear()
                    val chunk = VercelAiStreamParser.parseDataLine(payload)
                    if (chunk != null) {
                        emit(chunk)
                    }
                }
            }
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (apiEx: ApiException) {
            throw apiEx
        } catch (throwable: Throwable) {
            if (!currentCoroutineContext().isActive || call.isCanceled()) {
                throw CancellationException("Director chat stream cancelled", throwable)
            }
            throw ApiException(ApiErrorParser.parseThrowable(throwable), throwable)
        } finally {
            cancellation.complete()
        }
    }.flowOn(Dispatchers.IO)

    companion object {
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
    }
}

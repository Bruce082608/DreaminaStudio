package xyz.dreaminastudio.core.network

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import java.util.Locale
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import xyz.dreaminastudio.core.model.AgentUploadResponse
import xyz.dreaminastudio.core.model.UploadPolicyResponse

sealed interface UploadState {
    data class Progress(val uploadedBytes: Long, val totalBytes: Long) : UploadState {
        val fraction: Float
            get() = if (totalBytes > 0L) {
                (uploadedBytes.toFloat() / totalBytes.toFloat()).coerceIn(0f, 1f)
            } else {
                0f
            }
    }

    data class Success(val response: AgentUploadResponse) : UploadState
    data class Error(val message: String, val cause: Throwable? = null) : UploadState
}

data class ResolvedUploadMetadata(
    val fileName: String,
    val sizeBytes: Long,
    val mimeType: String?,
)

class UploadRepository(
    context: Context,
    private val api: DreaminaApi,
) {
    private val contentResolver: ContentResolver = context.applicationContext.contentResolver

    private val _policy = MutableStateFlow<UploadPolicyResponse?>(null)
    val policy: StateFlow<UploadPolicyResponse?> = _policy.asStateFlow()

    suspend fun getUploadPolicy(forceRefresh: Boolean = false): Result<UploadPolicyResponse> =
        withContext(Dispatchers.IO) {
            if (!forceRefresh) {
                _policy.value?.let { return@withContext Result.success(it) }
            }
            try {
                val loaded = api.getUploadPolicy()
                _policy.value = loaded
                Result.success(loaded)
            } catch (throwable: Throwable) {
                Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
            }
        }

    fun uploadReferenceFlow(
        uri: Uri,
        idempotencyKey: String? = UUID.randomUUID().toString(),
    ): Flow<UploadState> = callbackFlow {
        val job = launch(Dispatchers.IO) {
            val result = uploadReference(
                uri = uri,
                idempotencyKey = idempotencyKey,
                onProgress = { uploaded, total ->
                    trySend(UploadState.Progress(uploaded, total))
                },
            )
            result.fold(
                onSuccess = { response ->
                    send(UploadState.Success(response))
                    close()
                },
                onFailure = { error ->
                    val parsed = ApiErrorParser.parseThrowable(error)
                    send(UploadState.Error(parsed.message, error))
                    close()
                },
            )
        }
        awaitClose { job.cancel() }
    }

    suspend fun uploadReference(
        uri: Uri,
        idempotencyKey: String? = UUID.randomUUID().toString(),
        onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit = { _, _ -> },
    ): Result<AgentUploadResponse> = withContext(Dispatchers.IO) {
        try {
            val metadata = readMetadata(uri)
            if (metadata.sizeBytes == 0L) {
                val msg = "参考素材为空"
                return@withContext Result.failure(
                    ApiException(ParsedApiError(statusCode = 400, message = msg)),
                )
            }
            validateAgainstPolicy(metadata)?.let { errorMessage ->
                return@withContext Result.failure(
                    ApiException(ParsedApiError(statusCode = 413, message = errorMessage)),
                )
            }

            val part = MediaUriResolver.buildMultipartPart(contentResolver, uri, "image", metadata, onProgress)
            val response = api.uploadReference(part, idempotencyKey = idempotencyKey)
            Result.success(response)
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    fun readMetadata(uri: Uri): ResolvedUploadMetadata =
        MediaUriResolver.readMetadata(contentResolver, uri, defaultPrefix = "reference")

    private fun validateAgainstPolicy(metadata: ResolvedUploadMetadata): String? {
        val currentPolicy = _policy.value ?: return null
        if (metadata.sizeBytes <= 0L) return null
        val mime = metadata.mimeType?.lowercase(Locale.US).orEmpty()
        val (label, limit) = when {
            mime.startsWith("video/") -> "视频" to currentPolicy.maxFileBytes.video
            mime.startsWith("audio/") -> "音频" to currentPolicy.maxFileBytes.audio
            mime.startsWith("image/") -> "图片" to currentPolicy.maxFileBytes.image
            else -> return null
        }
        if (limit > 0L && metadata.sizeBytes > limit) {
            val limitMiB = limit.toDouble() / (1024.0 * 1024.0)
            val formatted = if (limitMiB % 1.0 == 0.0) {
                limitMiB.toLong().toString()
            } else {
                String.format(Locale.US, "%.1f", limitMiB)
            }
            return "单个参考${label}超过大小限制（$formatted MiB）"
        }
        return null
    }
}

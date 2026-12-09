package xyz.dreaminastudio.core.network

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MultipartBody
import xyz.dreaminastudio.core.model.AgentUploadResponse
import xyz.dreaminastudio.core.model.UploadPolicyResponse
import java.util.Locale
import java.util.UUID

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
                    trySend(UploadState.Success(response))
                    close()
                },
                onFailure = { error ->
                    val parsed = ApiErrorParser.parseThrowable(error)
                    trySend(UploadState.Error(parsed.message, error))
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

            val body = ProgressRequestBody.fromUri(
                contentResolver = contentResolver,
                uri = uri,
                mimeType = metadata.mimeType,
                contentLength = metadata.sizeBytes,
                onProgress = onProgress,
            )
            // Backend POST /agent/uploads expects field name "image" for ALL media kinds.
            val part = MultipartBody.Part.createFormData("image", metadata.fileName, body)
            val response = api.uploadReference(part, idempotencyKey = idempotencyKey)
            Result.success(response)
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    fun readMetadata(uri: Uri): ResolvedUploadMetadata {
        var displayName: String? = null
        var sizeBytes = -1L
        contentResolver.query(
            uri,
            arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE),
            null,
            null,
            null,
        )?.use { cursor ->
            if (cursor.moveToFirst()) {
                val nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (nameIdx >= 0 && !cursor.isNull(nameIdx)) {
                    displayName = cursor.getString(nameIdx)
                }
                val sizeIdx = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (sizeIdx >= 0 && !cursor.isNull(sizeIdx)) {
                    sizeBytes = cursor.getLong(sizeIdx)
                }
            }
        }
        if (sizeBytes < 0L) {
            sizeBytes = runCatching {
                contentResolver.openAssetFileDescriptor(uri, "r")?.use { it.length } ?: -1L
            }.getOrDefault(-1L)
        }
        val mimeType = contentResolver.getType(uri)
        val safeName = sanitizeFileName(displayName, mimeType)
        return ResolvedUploadMetadata(
            fileName = safeName,
            sizeBytes = sizeBytes,
            mimeType = mimeType,
        )
    }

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

    private fun sanitizeFileName(rawName: String?, mimeType: String?): String {
        val cleaned = rawName?.trim()?.takeIf { it.isNotEmpty() }
        if (cleaned != null) return cleaned
        val ext = when (mimeType?.lowercase(Locale.US)) {
            "image/jpeg", "image/jpg" -> ".jpg"
            "image/png" -> ".png"
            "image/webp" -> ".webp"
            "video/mp4" -> ".mp4"
            "video/quicktime" -> ".mov"
            "video/webm" -> ".webm"
            "audio/mpeg" -> ".mp3"
            "audio/mp4" -> ".m4a"
            "audio/wav", "audio/x-wav" -> ".wav"
            "audio/ogg" -> ".ogg"
            "audio/flac", "audio/x-flac" -> ".flac"
            else -> ".bin"
        }
        return "reference_${System.currentTimeMillis()}$ext"
    }
}

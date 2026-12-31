package xyz.dreaminastudio.core.network

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MultipartBody
import retrofit2.Response
import java.util.Locale

internal suspend inline fun <T> safeApiCall(
    crossinline block: suspend () -> T,
): Result<T> = withContext(Dispatchers.IO) {
    try {
        Result.success(block())
    } catch (cancel: CancellationException) {
        throw cancel
    } catch (throwable: Throwable) {
        Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
    }
}

internal fun Response<Unit>.toUnitResult(): Result<Unit> {
    if (isSuccessful) return Result.success(Unit)
    val parsed = ApiErrorParser.parse(
        statusCode = code(),
        errorBody = runCatching { errorBody()?.string() }.getOrNull(),
    )
    return Result.failure(ApiException(parsed))
}

internal object MediaUriResolver {
    fun readMetadata(
        contentResolver: ContentResolver,
        uri: Uri,
        defaultPrefix: String = "upload",
    ): ResolvedUploadMetadata {
        var displayName: String? = null
        var sizeBytes = -1L
        // Cloud albums and some OEM pickers can supply a readable stream even
        // when their metadata projection is unsupported or reports size zero.
        runCatching {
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
        }
        if (sizeBytes <= 0L) {
            sizeBytes = runCatching {
                contentResolver.openAssetFileDescriptor(uri, "r")?.use { it.length } ?: -1L
            }.getOrDefault(-1L)
        }
        val mimeType = runCatching { contentResolver.getType(uri) }.getOrNull()
        val safeName = sanitizeFileName(displayName, mimeType, defaultPrefix)
        return ResolvedUploadMetadata(
            fileName = safeName,
            sizeBytes = sizeBytes,
            mimeType = mimeType,
        )
    }

    fun buildMultipartPart(
        contentResolver: ContentResolver,
        uri: Uri,
        fieldName: String,
        metadata: ResolvedUploadMetadata,
        onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit = { _, _ -> },
    ): MultipartBody.Part {
        val body = ProgressRequestBody.fromUri(
            contentResolver = contentResolver,
            uri = uri,
            mimeType = metadata.mimeType,
            contentLength = metadata.sizeBytes,
            onProgress = onProgress,
        )
        return MultipartBody.Part.createFormData(fieldName, metadata.fileName, body)
    }

    private fun sanitizeFileName(
        rawName: String?,
        mimeType: String?,
        defaultPrefix: String,
    ): String {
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
        return "${defaultPrefix}_${System.currentTimeMillis()}$ext"
    }
}

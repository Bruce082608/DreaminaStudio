package xyz.dreaminastudio.core.network

import android.content.ContentResolver
import android.net.Uri
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.RequestBody
import okio.BufferedSink
import java.io.ByteArrayInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileNotFoundException
import java.io.IOException
import java.io.InputStream

/**
 * Streams a file, Uri, or ByteArray in 32 KB chunks with throttled progress callbacks.
 */
class ProgressRequestBody private constructor(
    private val mediaType: MediaType?,
    private val knownLength: Long,
    private val openStream: () -> InputStream,
    private val onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit,
) : RequestBody() {

    override fun contentType(): MediaType? = mediaType

    override fun contentLength(): Long = knownLength

    override fun isOneShot(): Boolean = false

    override fun writeTo(sink: BufferedSink) {
        val buffer = ByteArray(CHUNK_SIZE_BYTES)
        var uploaded = 0L
        var lastEmitMs = 0L
        var lastEmitBytes = 0L

        openStream().use { input ->
            while (true) {
                val read = input.read(buffer)
                if (read == -1) break
                sink.write(buffer, 0, read)
                uploaded += read

                val nowMs = System.nanoTime() / 1_000_000L
                val elapsedMs = nowMs - lastEmitMs
                val deltaBytes = uploaded - lastEmitBytes
                if (elapsedMs >= THROTTLE_INTERVAL_MS || deltaBytes >= THROTTLE_MIN_BYTES) {
                    lastEmitMs = nowMs
                    lastEmitBytes = uploaded
                    onProgress(uploaded, knownLength)
                }
            }
        }

        if (uploaded != lastEmitBytes || uploaded == 0L) {
            onProgress(uploaded, if (knownLength > 0L) knownLength else uploaded)
        }
    }

    companion object {
        const val CHUNK_SIZE_BYTES = 32 * 1024
        private const val THROTTLE_INTERVAL_MS = 50L
        private const val THROTTLE_MIN_BYTES = 64L * 1024L

        fun fromUri(
            contentResolver: ContentResolver,
            uri: Uri,
            mimeType: String?,
            contentLength: Long = -1L,
            onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit,
        ): ProgressRequestBody = ProgressRequestBody(
            mediaType = mimeType?.toMediaTypeOrNull(),
            knownLength = if (contentLength >= 0L) contentLength else -1L,
            openStream = {
                // Only IOExceptions are delivered to Retrofit by OkHttp. An
                // expired grant must not crash the dispatcher thread.
                try {
                    contentResolver.openInputStream(uri) ?: throw FileNotFoundException()
                } catch (error: SecurityException) {
                    throw IOException("素材读取授权已失效，请重新选择文件", error)
                } catch (error: FileNotFoundException) {
                    throw IOException("无法读取素材，请先下载到本机再重新选择", error)
                }
            },
            onProgress = onProgress,
        )

        fun fromFile(
            file: File,
            mimeType: String?,
            onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit,
        ): ProgressRequestBody = ProgressRequestBody(
            mediaType = mimeType?.toMediaTypeOrNull(),
            knownLength = file.length(),
            openStream = { FileInputStream(file) },
            onProgress = onProgress,
        )

        fun fromBytes(
            bytes: ByteArray,
            mimeType: String?,
            onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit,
        ): ProgressRequestBody = ProgressRequestBody(
            mediaType = mimeType?.toMediaTypeOrNull(),
            knownLength = bytes.size.toLong(),
            openStream = { ByteArrayInputStream(bytes) },
            onProgress = onProgress,
        )
    }
}

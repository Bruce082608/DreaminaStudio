package xyz.dreaminastudio.core.media

import java.io.File
import java.io.IOException
import java.io.OutputStream
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.FlowCollector
import kotlinx.coroutines.job
import okhttp3.Call
import okhttp3.Request
import okhttp3.Response

private const val STREAM_BUFFER_BYTES = 32 * 1024
private const val PROGRESS_EMIT_STEP_BYTES = 64 * 1024L
private val FULL_RANGE = Regex("""bytes\s+0-(\d+)/(\d+)""", RegexOption.IGNORE_CASE)

/** Capture at the user's tap, before flowOn can queue the media request. */
internal class MediaExportSession(private val currentLogin: () -> Any) {
    private val owner = currentLogin()

    suspend fun ensureCurrent() {
        currentCoroutineContext().ensureActive()
        if (owner !== currentLogin()) throw IOException("登录会话已变更，下载已取消")
    }
}

private suspend inline fun Call.useUntilCancelled(block: (Response) -> Unit) {
    // Blocking execute/read cannot observe coroutine cancellation. An empty
    // child finishes on parent cancellation, even while this thread is in I/O.
    val guard = Job(currentCoroutineContext().job)
    guard.invokeOnCompletion { cause -> if (cause != null) cancel() }
    try {
        execute().use(block)
    } catch (error: IOException) {
        currentCoroutineContext().ensureActive()
        throw error
    } finally {
        guard.complete()
    }
}

internal suspend fun FlowCollector<MediaExportState>.streamUrlToOutput(
    okHttpClient: Call.Factory,
    session: MediaExportSession,
    resolvedUrl: String,
    out: OutputStream,
) {
    val request = Request.Builder()
        .url(resolvedUrl)
        .get()
        .build()

    val call = okHttpClient.newCall(request)
    // The network interceptor also checks the captured request owner at each
    // redirect. Check again when the response arrives and before publishing.
    session.ensureCurrent()
    call.useUntilCancelled { response ->
        session.ensureCurrent()
        if (!response.isSuccessful) {
            throw IOException(
                if (response.code == 403) {
                    "下载链接已过期，请刷新历史记录后重试"
                } else {
                    "媒体下载失败（HTTP ${response.code}）"
                },
            )
        }

        val body = response.body ?: throw IOException("媒体响应为空")
        val mime = response.header("Content-Type").orEmpty().substringBefore(';').trim().lowercase()
        if (mime.startsWith("text/") || mime == "application/json" || mime.endsWith("+json") ||
            mime == "multipart/byteranges"
        ) {
            throw IOException("下载地址未返回媒体文件，请刷新历史记录后重试")
        }
        val contentLength = body.contentLength()
        val buffer = ByteArray(STREAM_BUFFER_BYTES)
        var downloaded = 0L
        var lastEmittedBytes = 0L
        var lastEmittedPercent = -1

        body.byteStream().use { input ->
            while (true) {
                val read = input.read(buffer)
                if (read == -1) break
                session.ensureCurrent()
                out.write(buffer, 0, read)
                downloaded += read

                val percent = if (contentLength > 0L) {
                    ((downloaded * 100L) / contentLength).toInt().coerceIn(0, 99)
                } else {
                    0
                }

                val bytesDelta = downloaded - lastEmittedBytes
                if (percent != lastEmittedPercent || bytesDelta >= PROGRESS_EMIT_STEP_BYTES) {
                    lastEmittedBytes = downloaded
                    lastEmittedPercent = percent
                    emit(
                        MediaExportState.InProgress(
                            downloadedBytes = downloaded,
                            totalBytes = contentLength,
                            percent = percent,
                        ),
                    )
                }
            }
        }

        if (downloaded == 0L) {
            throw IOException("下载的媒体文件为空")
        }
        if (contentLength >= 0 && downloaded != contentLength) throw IOException("媒体文件不完整")
        val ranges = response.headers.values("Content-Range")
        if (response.code == 206 || ranges.isNotEmpty()) {
            val range = FULL_RANGE.matchEntire(ranges.singleOrNull().orEmpty().trim())?.groupValues
            if (range == null || range[1].toLongOrNull() != downloaded - 1 || range[2].toLongOrNull() != downloaded) {
                throw IOException("媒体文件不完整，请刷新历史记录后重试")
            }
        }
        out.flush()
        session.ensureCurrent()
        emit(
            MediaExportState.InProgress(
                downloadedBytes = downloaded,
                totalBytes = if (contentLength > 0L) contentLength else downloaded,
                percent = 100,
            ),
        )
    }
}

internal fun allocateUniqueFile(dir: File, filename: String): File {
    val candidate = File(dir, filename)
    if (candidate.createNewFile()) return candidate
    val dot = filename.lastIndexOf('.')
    val stem = if (dot > 0) filename.substring(0, dot) else filename
    val ext = if (dot > 0) filename.substring(dot) else ""
    for (i in 1 until 1000) {
        val next = File(dir, "$stem ($i)$ext")
        if (next.createNewFile()) return next
    }
    return File.createTempFile("ds_${stem}_", ext, dir)
}

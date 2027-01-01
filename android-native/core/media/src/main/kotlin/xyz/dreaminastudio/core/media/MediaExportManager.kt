package xyz.dreaminastudio.core.media

import android.app.Activity
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.core.content.FileProvider
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.Locale
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.FlowCollector
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.network.SessionCallFactory

sealed interface MediaExportState {
    data object Idle : MediaExportState
    data class InProgress(
        val downloadedBytes: Long,
        val totalBytes: Long,
        val percent: Int,
    ) : MediaExportState

    data class Success(
        val message: String,
        val uri: String,
    ) : MediaExportState

    data class Error(val message: String) : MediaExportState
}

/**
 * Streams authenticated media via [OkHttpClient] directly into Android [MediaStore] (or legacy
 * public directories on API 26–28) and `cacheDir/shared/` for native `FileProvider` sharing.
 */
class MediaExportManager(
    context: Context,
    okHttpClient: OkHttpClient,
    private val serverConfigStore: ServerConfigStore,
    private val currentLogin: () -> Any,
) {
    private val appContext = context.applicationContext
    private val calls = SessionCallFactory(okHttpClient, currentLogin)

    private fun export(
        block: suspend FlowCollector<MediaExportState>.(MediaExportSession) -> Unit,
    ): Flow<MediaExportState> {
        val session = MediaExportSession(currentLogin)
        return flow<MediaExportState> { block(session) }.flowOn(Dispatchers.IO)
    }

    fun saveToGallery(
        rawUrl: String,
        filename: String,
        mimeTypeHint: String = "",
    ): Flow<MediaExportState> = export { session ->
        val resolvedUrl = serverConfigStore.currentConfig.resolveUrl(rawUrl)
        if (resolvedUrl.isBlank()) {
            emit(MediaExportState.Error("没有可保存的媒体文件。"))
            return@export
        }

        val safeFilename = sanitizeFilename(filename)
        val mimeType = resolveMimeType(safeFilename, mimeTypeHint)
        val isImage = mimeType.startsWith("image/")
        val isVideo = mimeType.startsWith("video/")

        emit(MediaExportState.InProgress(downloadedBytes = 0L, totalBytes = -1L, percent = 0))

        try {
            session.ensureCurrent()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val collection: Uri
                val relativeDir: String
                val locationLabel: String
                when {
                    isImage -> {
                        collection = MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                        relativeDir = "${Environment.DIRECTORY_PICTURES}${File.separator}$SUBFOLDER"
                        locationLabel = "系统相册 · Pictures/$SUBFOLDER"
                    }
                    isVideo -> {
                        collection = MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                        relativeDir = "${Environment.DIRECTORY_MOVIES}${File.separator}$SUBFOLDER"
                        locationLabel = "系统相册 · Movies/$SUBFOLDER"
                    }
                    else -> {
                        collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                        relativeDir = "${Environment.DIRECTORY_DOWNLOADS}${File.separator}$SUBFOLDER"
                        locationLabel = "系统下载 · Download/$SUBFOLDER"
                    }
                }

                val resolver = appContext.contentResolver
                val values = ContentValues().apply {
                    put(MediaStore.MediaColumns.DISPLAY_NAME, safeFilename)
                    put(MediaStore.MediaColumns.MIME_TYPE, mimeType)
                    put(MediaStore.MediaColumns.RELATIVE_PATH, relativeDir)
                    put(MediaStore.MediaColumns.IS_PENDING, 1)
                }

                val itemUri = resolver.insert(collection, values)
                    ?: throw IOException("无法在系统媒体库创建文件")

                try {
                    val out = resolver.openOutputStream(itemUri)
                        ?: throw IOException("无法打开系统媒体库输出流")
                    out.use { stream ->
                        streamUrlToOutput(calls, session, resolvedUrl, stream)
                    }
                    val finish = ContentValues().apply {
                        put(MediaStore.MediaColumns.IS_PENDING, 0)
                    }
                    session.ensureCurrent()
                    if (resolver.update(itemUri, finish, null, null) != 1) {
                        throw IOException("无法完成系统媒体库保存")
                    }
                } catch (ex: Throwable) {
                    runCatching { resolver.delete(itemUri, null, null) }
                    throw ex
                }
                emit(
                    MediaExportState.Success(
                        message = "已保存到$locationLabel",
                        uri = itemUri.toString(),
                    ),
                )
            } else {
                val rootType = when {
                    isImage -> Environment.DIRECTORY_PICTURES
                    isVideo -> Environment.DIRECTORY_MOVIES
                    else -> Environment.DIRECTORY_DOWNLOADS
                }
                @Suppress("DEPRECATION")
                val baseDir = Environment.getExternalStoragePublicDirectory(rootType)
                var targetDir = File(baseDir, SUBFOLDER)
                if (!targetDir.exists() && !targetDir.mkdirs()) {
                    val externalFallback = appContext.getExternalFilesDir(rootType)
                        ?: File(appContext.filesDir, rootType)
                    targetDir = File(externalFallback, SUBFOLDER).apply { mkdirs() }
                }
                val outFile = allocateUniqueFile(targetDir, safeFilename)
                try {
                    FileOutputStream(outFile).use { stream ->
                        streamUrlToOutput(calls, session, resolvedUrl, stream)
                    }
                    session.ensureCurrent()
                } catch (ex: Throwable) {
                    outFile.delete()
                    throw ex
                }

                MediaScannerConnection.scanFile(
                    appContext,
                    arrayOf(outFile.absolutePath),
                    arrayOf(mimeType),
                    null,
                )
                emit(
                    MediaExportState.Success(
                        message = "已保存到 ${targetDir.name}",
                        uri = Uri.fromFile(outFile).toString(),
                    ),
                )
            }
        } catch (ce: CancellationException) {
            throw ce
        } catch (ex: Exception) {
            emit(
                MediaExportState.Error(
                    "保存失败：${ex.message ?: ex.javaClass.simpleName}",
                ),
            )
        }
    }

    fun shareMedia(
        activityContext: Context,
        rawUrl: String,
        filename: String,
        mimeTypeHint: String = "",
        title: String = "分享作品",
    ): Flow<MediaExportState> = export { session ->
        val resolvedUrl = serverConfigStore.currentConfig.resolveUrl(rawUrl)
        if (resolvedUrl.isBlank()) {
            emit(MediaExportState.Error("没有可分享的媒体文件。"))
            return@export
        }

        val safeFilename = sanitizeFilename(filename)
        val mimeType = resolveMimeType(safeFilename, mimeTypeHint)

        emit(MediaExportState.InProgress(downloadedBytes = 0L, totalBytes = -1L, percent = 0))

        try {
            session.ensureCurrent()
            val shareDir = File(appContext.cacheDir, SHARED_SUBDIR).apply { mkdirs() }
            cleanupOldSharedFiles(shareDir)
            val targetFile = allocateUniqueFile(shareDir, "${System.currentTimeMillis()}_$safeFilename")

            try {
                FileOutputStream(targetFile).use { stream ->
                    streamUrlToOutput(calls, session, resolvedUrl, stream)
                }
                session.ensureCurrent()
            } catch (ex: Throwable) {
                targetFile.delete()
                throw ex
            }

            val contentUri = FileProvider.getUriForFile(
                appContext,
                "${appContext.packageName}.fileprovider",
                targetFile,
            )

            val shareIntent = Intent(Intent.ACTION_SEND).apply {
                type = mimeType
                putExtra(Intent.EXTRA_STREAM, contentUri)
                putExtra(Intent.EXTRA_SUBJECT, safeFilename)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val chooser = Intent.createChooser(shareIntent, title).apply {
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                if (activityContext !is Activity) {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
            }

            withContext(Dispatchers.Main) {
                session.ensureCurrent()
                activityContext.startActivity(chooser)
            }

            emit(
                MediaExportState.Success(
                    message = "已调起系统分享",
                    uri = contentUri.toString(),
                ),
            )
        } catch (ce: CancellationException) {
            throw ce
        } catch (ex: Exception) {
            emit(
                MediaExportState.Error(
                    "分享失败：${ex.message ?: ex.javaClass.simpleName}",
                ),
            )
        }
    }

    companion object {
        private const val SUBFOLDER = "Dreamina Studio"
        private const val SHARED_SUBDIR = "shared"
        private const val SHARED_FILE_MAX_AGE_MS = 60L * 60L * 1000L
        private val UNSAFE_FILENAME_REGEX = Regex("[\\x00-\\x1f\\x7f<>:\"/\\\\|?*]")

        private fun cleanupOldSharedFiles(shareDir: File) {
            val files = shareDir.listFiles() ?: return
            val cutoff = System.currentTimeMillis() - SHARED_FILE_MAX_AGE_MS
            for (file in files) {
                if (file.lastModified() < cutoff) {
                    file.delete()
                }
            }
        }

        private fun sanitizeFilename(name: String?): String {
            if (name.isNullOrBlank()) return "dreamina_output.mp4"
            val cleaned = name.replace(UNSAFE_FILENAME_REGEX, "_").trim()
            return cleaned.ifEmpty { "dreamina_output.mp4" }
        }

        private fun resolveMimeType(filename: String, explicitMime: String?): String {
            val trimmedExplicit = explicitMime?.trim().orEmpty()
            if (trimmedExplicit.isNotEmpty() && trimmedExplicit != "application/octet-stream") {
                return trimmedExplicit
            }
            val lower = filename.lowercase(Locale.US)
            return when {
                lower.endsWith(".mp4") || lower.endsWith(".m4v") -> "video/mp4"
                lower.endsWith(".mov") -> "video/quicktime"
                lower.endsWith(".webm") -> "video/webm"
                lower.endsWith(".png") -> "image/png"
                lower.endsWith(".jpg") || lower.endsWith(".jpeg") -> "image/jpeg"
                lower.endsWith(".webp") -> "image/webp"
                lower.endsWith(".gif") -> "image/gif"
                lower.endsWith(".zip") -> "application/zip"
                else -> "application/octet-stream"
            }
        }
    }
}

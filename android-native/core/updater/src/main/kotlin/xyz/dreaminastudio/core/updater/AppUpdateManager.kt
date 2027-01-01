package xyz.dreaminastudio.core.updater

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import okhttp3.Call
import okhttp3.OkHttpClient
import okhttp3.Request
import xyz.dreaminastudio.core.model.AndroidReleaseCheckResponse
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.core.network.ApiErrorParser
import xyz.dreaminastudio.core.network.DreaminaApi
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.network.ServerUrlNormalizer
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.security.MessageDigest
import java.security.NoSuchAlgorithmException
import java.util.Locale
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import java.util.zip.ZipFile

/**
 * Handles Android APK release checks, coroutine-based streaming downloads with
 * SHA-256 and APK archive verification, unknown-sources install permission
 * checks, and FileProvider installer launches.
 */
class AppUpdateManager(
    context: Context,
    private val api: DreaminaApi,
    private val serverConfigStore: ServerConfigStore,
    baseOkHttpClient: OkHttpClient,
) {
    private val appContext = context.applicationContext

    private val downloadClient: OkHttpClient = baseOkHttpClient.newBuilder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(180, TimeUnit.SECONDS)
        .writeTimeout(180, TimeUnit.SECONDS)
        .followRedirects(true)
        .build()

    private val downloading = AtomicBoolean(false)
    private val cancelled = AtomicBoolean(false)
    private val activeCall = AtomicReference<Call?>(null)

    @Volatile
    private var pendingApkFile: File? = null

    @Volatile
    private var pendingSha256: String = ""

    @Volatile
    private var pendingVersionCode: Int = 0

    suspend fun checkLatestRelease(currentVersionCode: Int): Result<AndroidReleaseCheckResponse> {
        return try {
            val response = api.checkAndroidUpdate(
                currentVersionCode = currentVersionCode,
                currentWebVersion = 0,
            )
            Result.success(response)
        } catch (throwable: Throwable) {
            Result.failure(Exception(ApiErrorParser.parseThrowable(throwable).message, throwable))
        }
    }

    fun canRequestPackageInstalls(): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            appContext.packageManager.canRequestPackageInstalls()
        } else {
            true
        }
    }

    fun openInstallPermissionSettings(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            try {
                val pkgUri = Uri.parse("package:${context.packageName}")
                val intent = Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, pkgUri).apply {
                    if (context !is Activity) {
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                }
                context.startActivity(intent)
                return
            } catch (_: Exception) {
                // Fall back to security settings on OEM ROMs.
            }
        }
        val fallback = Intent(Settings.ACTION_SECURITY_SETTINGS).apply {
            if (context !is Activity) {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        }
        context.startActivity(fallback)
    }

    fun hasPendingApk(): Boolean {
        val file = pendingApkFile
        return file != null && file.isFile && file.length() > 0L
    }

    fun getPendingVersionCode(): Int = if (hasPendingApk()) pendingVersionCode else 0

    fun getPendingApkFile(): File? = if (hasPendingApk()) pendingApkFile else null

    fun getPendingSha256(): String = if (hasPendingApk()) pendingSha256 else ""

    fun cancelDownload(): Boolean {
        cancelled.set(true)
        val call = activeCall.getAndSet(null)
        if (call != null) {
            call.cancel()
            return true
        }
        return downloading.get()
    }

    fun downloadAndVerify(release: AndroidReleaseInfo): Flow<UpdateDownloadState> =
        downloadAndVerify(
            rawUrl = release.downloadUrl,
            rawFileName = release.fileName,
            expectedSha256 = release.sha256,
            versionCode = release.versionCode,
            release = release,
        )

    fun downloadAndVerify(
        rawUrl: String,
        rawFileName: String,
        expectedSha256: String,
        versionCode: Int,
        release: AndroidReleaseInfo? = null,
    ): Flow<UpdateDownloadState> = flow {
        if (!downloading.compareAndSet(false, true)) {
            emit(UpdateDownloadState.Error("已有更新任务正在下载中，请稍候。"))
            return@flow
        }
        cancelled.set(false)
        var partFile: File? = null
        try {
            val trimmedUrl = rawUrl.trim()
            if (trimmedUrl.isEmpty()) {
                emit(UpdateDownloadState.Error("更新包下载地址为空。"))
                return@flow
            }

            val normalizedExpected = expectedSha256.trim().lowercase(Locale.US)
            val safeFileName = sanitizeApkFileName(rawFileName, versionCode)
            val updatesDir = ensureUpdatesDir()
            val targetFile = File(updatesDir, safeFileName)

            // Reuse already downloaded and verified APK when SHA-256 matches.
            if (normalizedExpected.isNotEmpty() && targetFile.isFile && targetFile.length() > 0L) {
                emit(
                    UpdateDownloadState.Verifying(
                        downloadedBytes = targetFile.length(),
                        totalBytes = targetFile.length(),
                        message = "正在校验已缓存的安装包…",
                    ),
                )
                val cachedSha = computeFileSha256(targetFile)
                if (normalizedExpected.equals(cachedSha, ignoreCase = true) && isValidApkArchive(targetFile)) {
                    pendingApkFile = targetFile
                    pendingSha256 = cachedSha
                    pendingVersionCode = versionCode
                    emit(
                        UpdateDownloadState.Ready(
                            apkFilePath = targetFile.absolutePath,
                            sha256 = cachedSha,
                            totalBytes = targetFile.length(),
                            versionCode = versionCode,
                            release = release,
                        ),
                    )
                    return@flow
                }
                targetFile.delete()
            }

            val resolvedUrl = ServerUrlNormalizer.resolveUpstreamUrl(
                trimmedUrl,
                serverConfigStore.currentConfig,
            )
            if (resolvedUrl.isEmpty()) {
                emit(UpdateDownloadState.Error("无法解析更新包下载地址。"))
                return@flow
            }

            emit(
                UpdateDownloadState.Downloading(
                    downloadedBytes = 0L,
                    totalBytes = -1L,
                    percent = 0,
                    message = "正在连接下载服务器…",
                ),
            )

            val request = Request.Builder()
                .url(resolvedUrl)
                .get()
                .build()

            val call = downloadClient.newCall(request)
            activeCall.set(call)

            val tempPart = File(updatesDir, "$safeFileName.part")
            partFile = tempPart
            if (tempPart.exists()) {
                tempPart.delete()
            }

            val shaDigest = createSha256Digest()
            var downloadedBytes = 0L
            var totalBytes = -1L

            try {
                call.execute().use { response ->
                    if (cancelled.get()) {
                        deleteQuietly(tempPart)
                        emit(UpdateDownloadState.Cancelled)
                        return@flow
                    }
                    if (!response.isSuccessful) {
                        throw IOException("安装包下载失败（HTTP ${response.code}）")
                    }
                    val body = response.body ?: throw IOException("下载响应为空，请重试。")
                    totalBytes = body.contentLength()
                    var lastEmitAt = 0L
                    var lastPercent = -2

                    body.byteStream().use { input ->
                        FileOutputStream(tempPart).use { output ->
                            val buffer = ByteArray(32 * 1024)
                            while (true) {
                                val read = input.read(buffer)
                                if (read == -1) break
                                if (cancelled.get()) {
                                    deleteQuietly(tempPart)
                                    emit(UpdateDownloadState.Cancelled)
                                    return@flow
                                }
                                output.write(buffer, 0, read)
                                shaDigest.update(buffer, 0, read)
                                downloadedBytes += read

                                val now = System.currentTimeMillis()
                                val pct = computePercent(downloadedBytes, totalBytes)
                                if (now - lastEmitAt >= PROGRESS_THROTTLE_MS || (pct >= 0 && pct != lastPercent && pct == 100)) {
                                    lastEmitAt = now
                                    lastPercent = pct
                                    emit(
                                        UpdateDownloadState.Downloading(
                                            downloadedBytes = downloadedBytes,
                                            totalBytes = totalBytes,
                                            percent = pct,
                                            message = "正在下载安装包…",
                                        ),
                                    )
                                }
                            }
                            output.flush()
                        }
                    }
                }
            } catch (ex: IOException) {
                deleteQuietly(tempPart)
                if (cancelled.get() || call.isCanceled()) {
                    emit(UpdateDownloadState.Cancelled)
                    return@flow
                }
                throw ex
            }

            if (downloadedBytes <= 0L) {
                deleteQuietly(tempPart)
                throw IOException("下载的安装包为空，请稍后重试。")
            }

            val finalSize = if (totalBytes > 0L) totalBytes else downloadedBytes
            emit(
                UpdateDownloadState.Verifying(
                    downloadedBytes = downloadedBytes,
                    totalBytes = finalSize,
                    message = "正在校验安装包完整性…",
                ),
            )

            val actualSha = bytesToHex(shaDigest.digest())
            if (normalizedExpected.isNotEmpty() && !normalizedExpected.equals(actualSha, ignoreCase = true)) {
                deleteQuietly(tempPart)
                throw IOException("安装包校验失败（SHA-256 不匹配），文件可能已损坏，请重试。")
            }

            if (!isValidApkArchive(tempPart)) {
                deleteQuietly(tempPart)
                throw IOException("下载的文件不是有效的 Android APK 安装包，请检查更新链接。")
            }

            if (targetFile.exists() && !targetFile.delete()) {
                deleteQuietly(tempPart)
                throw IOException("无法替换旧的缓存安装包。")
            }
            if (!tempPart.renameTo(targetFile)) {
                deleteQuietly(tempPart)
                throw IOException("保存下载的安装包失败。")
            }
            partFile = null

            cleanupOtherUpdates(updatesDir, targetFile.name)
            pendingApkFile = targetFile
            pendingSha256 = actualSha
            pendingVersionCode = versionCode

            emit(
                UpdateDownloadState.Ready(
                    apkFilePath = targetFile.absolutePath,
                    sha256 = actualSha,
                    totalBytes = downloadedBytes,
                    versionCode = versionCode,
                    release = release,
                ),
            )
        } catch (ex: Exception) {
            emit(UpdateDownloadState.Error(ex.message ?: "更新下载失败，请稍后重试。"))
        } finally {
            partFile?.takeIf { it.exists() }?.let(::deleteQuietly)
            activeCall.set(null)
            downloading.set(false)
        }
    }.flowOn(Dispatchers.IO)

    fun launchApkInstaller(context: Context, apkFile: File) {
        if (!apkFile.isFile || apkFile.length() <= 0L) {
            throw IOException("安装包文件不存在，请重新下载。")
        }
        val contentUri = FileProvider.getUriForFile(
            appContext,
            "${appContext.packageName}.fileprovider",
            apkFile,
        )
        val installIntent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(contentUri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        context.startActivity(installIntent)
    }

    private fun ensureUpdatesDir(): File {
        val dir = File(appContext.cacheDir, UPDATES_SUBDIR)
        if (!dir.exists() && !dir.mkdirs()) {
            throw IOException("无法创建更新缓存目录。")
        }
        return dir
    }

    private fun cleanupOtherUpdates(updatesDir: File, keepName: String) {
        val files = updatesDir.listFiles() ?: return
        for (child in files) {
            if (child.isFile && child.name != keepName) {
                deleteQuietly(child)
            }
        }
    }

    private fun isValidApkArchive(file: File): Boolean {
        return try {
            ZipFile(file).use { zip ->
                zip.getEntry("AndroidManifest.xml") != null
            }
        } catch (_: Exception) {
            false
        }
    }

    private fun computeFileSha256(file: File): String {
        val digest = createSha256Digest()
        FileInputStream(file).use { input ->
            val buf = ByteArray(32 * 1024)
            while (true) {
                val read = input.read(buf)
                if (read == -1) break
                digest.update(buf, 0, read)
            }
        }
        return bytesToHex(digest.digest())
    }

    private fun createSha256Digest(): MessageDigest {
        return try {
            MessageDigest.getInstance("SHA-256")
        } catch (ex: NoSuchAlgorithmException) {
            throw IOException("设备不支持 SHA-256 校验。", ex)
        }
    }

    private fun bytesToHex(bytes: ByteArray): String {
        val sb = StringBuilder(bytes.size * 2)
        for (b in bytes) {
            sb.append(String.format(Locale.US, "%02x", b.toInt() and 0xff))
        }
        return sb.toString()
    }

    private fun computePercent(downloaded: Long, total: Long): Int {
        if (total <= 0L) return -1
        val pct = (downloaded * 100L) / total
        return pct.coerceIn(0L, 100L).toInt()
    }

    private fun sanitizeApkFileName(rawName: String, versionCode: Int): String {
        val fallback = "dreamina-studio-update-b${versionCode.coerceAtLeast(0)}.apk"
        val trimmed = rawName.trim()
        if (trimmed.isEmpty()) return fallback
        var cleaned = trimmed.replace(Regex("[^A-Za-z0-9._-]+"), "_")
        while (cleaned.startsWith(".")) {
            cleaned = cleaned.substring(1)
        }
        if (cleaned.isEmpty()) return fallback
        if (!cleaned.lowercase(Locale.US).endsWith(".apk")) {
            cleaned += ".apk"
        }
        if (cleaned.length > 120) {
            cleaned = cleaned.substring(cleaned.length - 120)
        }
        return cleaned
    }

    private fun deleteQuietly(file: File?) {
        if (file != null && file.exists()) {
            file.delete()
        }
    }

    companion object {
        private const val UPDATES_SUBDIR = "updates"
        private const val PROGRESS_THROTTLE_MS = 120L
    }
}

package xyz.dreaminastudio.core.updater

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.AppUpdateDialogState
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.network.ServerUrlNormalizer
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Coordinates app-wide update checks on startup and resume, system notification
 * deduplication, one-click APK download/verification, automatic unknown-sources
 * permission resumption, and browser fallback URL resolution.
 */
class AppUpdateController(
    context: Context,
    private val appUpdateManager: AppUpdateManager,
    private val serverConfigStore: ServerConfigStore,
    private val currentVersionCode: Int,
    private val currentVersionName: String,
    private val scope: CoroutineScope,
) {
    private val appContext = context.applicationContext

    private val prefs: SharedPreferences = appContext.getSharedPreferences(
        PREFS_NAME,
        Context.MODE_PRIVATE,
    )

    private val _uiState = MutableStateFlow(
        AppUpdateDialogState(
            currentVersionCode = currentVersionCode,
            currentVersionName = currentVersionName,
        ),
    )
    val uiState: StateFlow<AppUpdateDialogState> = _uiState.asStateFlow()

    private val _newlyDiscoveredRelease = MutableSharedFlow<AndroidReleaseInfo>(
        extraBufferCapacity = 8,
    )
    val newlyDiscoveredRelease: SharedFlow<AndroidReleaseInfo> = _newlyDiscoveredRelease.asSharedFlow()

    private val startupCheckScheduled = AtomicBoolean(false)
    private var downloadJob: Job? = null
    private var checkJob: Job? = null

    @Volatile
    private var snoozedVersionCode: Int = 0

    @Volatile
    private var lastCheckAtMs: Long = 0L

    fun checkOnStartup() {
        if (!startupCheckScheduled.compareAndSet(false, true)) return
        scope.launch {
            delay(STARTUP_CHECK_DELAY_MS)
            performSilentCheck()
        }
    }

    fun onAppResumed(context: Context) {
        val current = _uiState.value
        if (current.awaitingInstallPermission && appUpdateManager.canRequestPackageInstalls()) {
            val pendingFile = appUpdateManager.getPendingApkFile()
            if (pendingFile != null) {
                val readyState = UpdateDownloadState.Ready(
                    apkFilePath = pendingFile.absolutePath,
                    sha256 = appUpdateManager.getPendingSha256(),
                    totalBytes = pendingFile.length(),
                    versionCode = appUpdateManager.getPendingVersionCode(),
                    release = current.availableRelease,
                )
                _uiState.update {
                    it.copy(
                        awaitingInstallPermission = false,
                        downloadState = readyState,
                        isSheetVisible = true,
                    )
                }
                launchInstallerSafely(context, pendingFile)
            } else {
                _uiState.update {
                    it.copy(
                        awaitingInstallPermission = false,
                        downloadState = UpdateDownloadState.Error("安装包缓存已失效，请重新下载。"),
                    )
                }
            }
            return
        }

        val nowMs = System.currentTimeMillis()
        if (!isBusyWithTransfer(current.downloadState) &&
            !current.awaitingInstallPermission &&
            shouldAutoCheckOnResume(lastCheckAtMs, nowMs)
        ) {
            scope.launch {
                performSilentCheck()
            }
        }
    }

    fun checkManually() {
        val current = _uiState.value
        if (isBusyWithTransfer(current.downloadState)) {
            if (current.availableRelease != null) {
                _uiState.update { it.copy(isSheetVisible = true, upToDateFeedback = null) }
            }
            return
        }
        checkJob?.cancel()
        checkJob = scope.launch {
            _uiState.update {
                it.copy(
                    upToDateFeedback = null,
                    downloadState = UpdateDownloadState.Checking,
                )
            }
            lastCheckAtMs = System.currentTimeMillis()
            val result = appUpdateManager.checkLatestRelease(currentVersionCode)
            result.onSuccess { response ->
                val latest = response.latest
                if (response.hasUpdate && latest != null) {
                    markVersionNotified(latest.versionCode)
                    _uiState.update {
                        it.copy(
                            isSheetVisible = true,
                            availableRelease = latest,
                            mustUpdate = response.mustUpdate,
                            downloadState = UpdateDownloadState.Available(
                                release = latest,
                                mustUpdate = response.mustUpdate,
                            ),
                            upToDateFeedback = null,
                        )
                    }
                } else {
                    _uiState.update {
                        it.copy(
                            availableRelease = null,
                            mustUpdate = false,
                            downloadState = UpdateDownloadState.UpToDate(
                                currentVersionName = currentVersionName,
                                currentVersionCode = currentVersionCode,
                            ),
                            upToDateFeedback = "当前已是最新版本 v$currentVersionName",
                        )
                    }
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        downloadState = UpdateDownloadState.Error(
                            err.message ?: "检查更新失败，请稍后重试",
                        ),
                    )
                }
            }
        }
    }

    fun openUpdateSheet() {
        val current = _uiState.value
        if (current.availableRelease != null) {
            _uiState.update { state ->
                val release = state.availableRelease ?: return@update state
                val nextDownloadState = when (state.downloadState) {
                    UpdateDownloadState.Idle,
                    UpdateDownloadState.Cancelled,
                    is UpdateDownloadState.UpToDate,
                    -> UpdateDownloadState.Available(
                        release = release,
                        mustUpdate = state.mustUpdate,
                    )
                    else -> state.downloadState
                }
                state.copy(
                    isSheetVisible = true,
                    downloadState = nextDownloadState,
                    upToDateFeedback = null,
                )
            }
        } else {
            checkManually()
        }
    }

    fun startDownloadAndAutoInstall(context: Context) {
        val current = _uiState.value
        val release = current.availableRelease
            ?: (current.downloadState as? UpdateDownloadState.Available)?.release
            ?: return

        if (isBusyWithTransfer(current.downloadState)) return

        downloadJob?.cancel()
        downloadJob = scope.launch {
            appUpdateManager.downloadAndVerify(release).collect { state ->
                when (state) {
                    is UpdateDownloadState.Ready -> {
                        if (appUpdateManager.canRequestPackageInstalls()) {
                            _uiState.update {
                                it.copy(
                                    downloadState = state,
                                    awaitingInstallPermission = false,
                                )
                            }
                            launchInstallerSafely(appContext, File(state.apkFilePath))
                        } else {
                            _uiState.update {
                                it.copy(
                                    downloadState = UpdateDownloadState.PermissionRequired(
                                        apkFilePath = state.apkFilePath,
                                        sha256 = state.sha256,
                                        totalBytes = state.totalBytes,
                                        versionCode = state.versionCode,
                                        release = state.release ?: release,
                                    ),
                                    awaitingInstallPermission = true,
                                )
                            }
                        }
                    }
                    else -> {
                        _uiState.update { it.copy(downloadState = state) }
                    }
                }
            }
        }
    }

    fun openInstallPermissionSettings(context: Context) {
        _uiState.update { it.copy(awaitingInstallPermission = true) }
        runCatching {
            appUpdateManager.openInstallPermissionSettings(context)
        }.onFailure { err ->
            _uiState.update {
                it.copy(
                    awaitingInstallPermission = false,
                    downloadState = UpdateDownloadState.Error(
                        err.message ?: "无法打开安装权限设置页面，请使用浏览器下载安装。",
                    ),
                )
            }
        }
    }

    fun retryLaunchInstaller(context: Context) {
        val pendingFile = appUpdateManager.getPendingApkFile()
        if (pendingFile == null) {
            _uiState.update {
                it.copy(
                    downloadState = UpdateDownloadState.Error("未找到已校验的安装包，请重新下载。"),
                )
            }
            return
        }
        if (!appUpdateManager.canRequestPackageInstalls()) {
            val current = _uiState.value
            _uiState.update {
                it.copy(
                    awaitingInstallPermission = true,
                    downloadState = UpdateDownloadState.PermissionRequired(
                        apkFilePath = pendingFile.absolutePath,
                        sha256 = appUpdateManager.getPendingSha256(),
                        totalBytes = pendingFile.length(),
                        versionCode = appUpdateManager.getPendingVersionCode(),
                        release = current.availableRelease,
                    ),
                )
            }
            return
        }
        launchInstallerSafely(context, pendingFile)
    }

    fun cancelDownload() {
        val cancelledInFlight = appUpdateManager.cancelDownload()
        if (!cancelledInFlight) {
            downloadJob?.cancel()
            val current = _uiState.value
            val release = current.availableRelease
            _uiState.update {
                it.copy(
                    downloadState = if (release != null) {
                        UpdateDownloadState.Available(release, current.mustUpdate)
                    } else {
                        UpdateDownloadState.Cancelled
                    },
                )
            }
        }
    }

    fun snoozeUpdate() {
        val current = _uiState.value
        if (current.mustUpdate) return
        current.availableRelease?.let { release ->
            snoozedVersionCode = release.versionCode
        }
        _uiState.update { it.copy(isSheetVisible = false) }
    }

    fun skipVersion() {
        val current = _uiState.value
        if (current.mustUpdate) return
        current.availableRelease?.let { release ->
            prefs.edit().putInt(KEY_SKIPPED_VERSION_CODE, release.versionCode).apply()
        }
        _uiState.update { it.copy(isSheetVisible = false) }
    }

    fun clearUpToDateFeedback() {
        _uiState.update { it.copy(upToDateFeedback = null) }
    }

    fun resolveBrowserDownloadUrl(release: AndroidReleaseInfo): String {
        return ServerUrlNormalizer.resolveUpstreamUrl(
            release.downloadUrl,
            serverConfigStore.currentConfig,
        )
    }

    private suspend fun performSilentCheck() {
        val current = _uiState.value
        if (isBusyWithTransfer(current.downloadState) ||
            current.downloadState is UpdateDownloadState.Checking ||
            current.awaitingInstallPermission
        ) {
            return
        }
        lastCheckAtMs = System.currentTimeMillis()
        val result = appUpdateManager.checkLatestRelease(currentVersionCode)
        val response = result.getOrNull() ?: return
        val latest = response.latest
        if (response.hasUpdate && latest != null) {
            val notifiedVersion = prefs.getInt(KEY_NOTIFIED_VERSION_CODE, 0)
            if (latest.versionCode != notifiedVersion) {
                markVersionNotified(latest.versionCode)
                _newlyDiscoveredRelease.tryEmit(latest)
            }

            val skippedVersion = prefs.getInt(KEY_SKIPPED_VERSION_CODE, 0)
            val shouldOpen = shouldPromptUpdate(
                response = response,
                skippedVersionCode = skippedVersion,
                snoozedVersionCode = snoozedVersionCode,
            )

            _uiState.update { state ->
                val nextDownloadState = when (state.downloadState) {
                    UpdateDownloadState.Idle,
                    is UpdateDownloadState.UpToDate,
                    UpdateDownloadState.Cancelled,
                    -> UpdateDownloadState.Available(
                        release = latest,
                        mustUpdate = response.mustUpdate,
                    )
                    else -> state.downloadState
                }
                state.copy(
                    availableRelease = latest,
                    mustUpdate = response.mustUpdate,
                    downloadState = nextDownloadState,
                    isSheetVisible = state.isSheetVisible || shouldOpen,
                    upToDateFeedback = null,
                )
            }
        } else {
            _uiState.update { state ->
                if (state.isSheetVisible || isBusyWithTransfer(state.downloadState)) {
                    state
                } else {
                    state.copy(
                        availableRelease = null,
                        mustUpdate = false,
                    )
                }
            }
        }
    }

    private fun launchInstallerSafely(context: Context, apkFile: File) {
        try {
            appUpdateManager.launchApkInstaller(context, apkFile)
        } catch (ex: Exception) {
            _uiState.update {
                it.copy(
                    downloadState = UpdateDownloadState.Error(
                        ex.message ?: "无法拉起系统安装器，请尝试使用浏览器下载安装包。",
                    ),
                )
            }
        }
    }

    private fun markVersionNotified(versionCode: Int) {
        prefs.edit().putInt(KEY_NOTIFIED_VERSION_CODE, versionCode).apply()
    }

    private fun isBusyWithTransfer(state: UpdateDownloadState): Boolean {
        return state is UpdateDownloadState.Downloading ||
            state is UpdateDownloadState.Verifying
    }

    companion object {
        private const val PREFS_NAME = "dreamina_native_update_prefs"
        private const val KEY_SKIPPED_VERSION_CODE = "skipped_version_code"
        private const val KEY_NOTIFIED_VERSION_CODE = "notified_version_code"
        private const val STARTUP_CHECK_DELAY_MS = 1200L
    }
}

package xyz.dreaminastudio.core.model

import kotlinx.serialization.Serializable

@Serializable
data class AndroidReleaseInfo(
    val versionCode: Int,
    val versionName: String,
    val minSupportedVersionCode: Int = 0,
    val forceUpdate: Boolean = false,
    val releaseNotes: String = "",
    val downloadUrl: String = "",
    val fileName: String = "",
    val fileSize: Long = 0L,
    val sha256: String = "",
    val sourceType: String = "hosted",
    val publishedAt: Double = 0.0,
)

@Serializable
data class AndroidReleaseCheckResponse(
    val available: Boolean = false,
    val latest: AndroidReleaseInfo? = null,
    val hasUpdate: Boolean = false,
    val mustUpdate: Boolean = false,
)

sealed interface UpdateDownloadState {
    data object Idle : UpdateDownloadState
    data object Checking : UpdateDownloadState
    data class UpToDate(val currentVersionName: String, val currentVersionCode: Int) : UpdateDownloadState
    data class Available(
        val release: AndroidReleaseInfo,
        val mustUpdate: Boolean,
    ) : UpdateDownloadState

    data class Downloading(
        val downloadedBytes: Long,
        val totalBytes: Long,
        val percent: Int,
        val message: String,
    ) : UpdateDownloadState

    data class Verifying(
        val downloadedBytes: Long,
        val totalBytes: Long,
        val message: String,
    ) : UpdateDownloadState

    data class Ready(
        val apkFilePath: String,
        val sha256: String,
        val totalBytes: Long,
        val versionCode: Int,
        val release: AndroidReleaseInfo? = null,
    ) : UpdateDownloadState

    data class PermissionRequired(
        val apkFilePath: String,
        val sha256: String,
        val totalBytes: Long,
        val versionCode: Int,
        val release: AndroidReleaseInfo? = null,
    ) : UpdateDownloadState

    data object Cancelled : UpdateDownloadState
    data class Error(val message: String) : UpdateDownloadState
}

data class AppUpdateDialogState(
    val isSheetVisible: Boolean = false,
    val availableRelease: AndroidReleaseInfo? = null,
    val mustUpdate: Boolean = false,
    val downloadState: UpdateDownloadState = UpdateDownloadState.Idle,
    val awaitingInstallPermission: Boolean = false,
    val currentVersionCode: Int = 0,
    val currentVersionName: String = "",
    val upToDateFeedback: String? = null,
)

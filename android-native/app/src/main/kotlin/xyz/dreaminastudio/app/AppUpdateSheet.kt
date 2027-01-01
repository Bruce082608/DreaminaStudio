package xyz.dreaminastudio.app

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioDialogMotion
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.studioResize
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.AppUpdateDialogState
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.core.updater.formatUpdateSize

@Composable
fun AppUpdateSheet(
    state: AppUpdateDialogState,
    onStartDownload: () -> Unit,
    onCancelDownload: () -> Unit,
    onOpenInstallPermissionSettings: () -> Unit,
    onRetryLaunchInstaller: () -> Unit,
    onSnooze: () -> Unit,
    onSkipVersion: () -> Unit,
    resolveBrowserDownloadUrl: (AndroidReleaseInfo) -> String,
) {
    val release = state.availableRelease
    if (!state.isSheetVisible || release == null) return

    val colors = DreaminaTheme.colors
    val context = LocalContext.current

    val openBrowserFallback: () -> Unit = {
        val browserUrl = resolveBrowserDownloadUrl(release)
        if (browserUrl.isNotBlank()) {
            runCatching {
                val intent = Intent(Intent.ACTION_VIEW, Uri.parse(browserUrl)).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(intent)
            }
        }
    }

    Dialog(
        onDismissRequest = {
            if (!state.mustUpdate) {
                onSnooze()
            }
        },
        properties = DialogProperties(
            usePlatformDefaultWidth = false,
            dismissOnBackPress = !state.mustUpdate,
            dismissOnClickOutside = !state.mustUpdate,
        ),
    ) {
        StudioDialogMotion()
        Surface(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp).widthIn(max = 420.dp),
            shape = RoundedCornerShape(28.dp),
            color = colors.surfaceElevated,
        ) {
            Column(Modifier.studioResize().padding(start = 20.dp, end = 20.dp, top = 22.dp, bottom = 16.dp)) {
                Text(
                    text = if (state.mustUpdate) "需要更新才能继续使用" else "有新版本",
                    style = MaterialTheme.typography.titleLarge,
                    color = colors.ink,
                )
                Spacer(Modifier.height(3.dp))
                Text(
                    text = listOfNotNull(
                        "${state.currentVersionName} 更新到 ${release.versionName}",
                        if (release.fileSize > 0L) formatUpdateSize(release.fileSize) else null,
                    ).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
                Text(
                    text = release.releaseNotes.trim().ifBlank { "包含体验优化和问题修复。" },
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 16.dp)
                        .heightIn(max = 220.dp)
                        .verticalScroll(rememberScrollState()),
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.ink,
                )
                UpdateActions(
                    state = state,
                    onStartDownload = onStartDownload,
                    onCancelDownload = onCancelDownload,
                    onOpenInstallPermissionSettings = onOpenInstallPermissionSettings,
                    onRetryLaunchInstaller = onRetryLaunchInstaller,
                    onOpenBrowser = openBrowserFallback,
                    onSnooze = onSnooze,
                    onSkipVersion = onSkipVersion,
                )
            }
        }
    }
}

/** The lower half of the dialog: one line on where things stand, one black button, quiet links. */
@Composable
private fun UpdateActions(
    state: AppUpdateDialogState,
    onStartDownload: () -> Unit,
    onCancelDownload: () -> Unit,
    onOpenInstallPermissionSettings: () -> Unit,
    onRetryLaunchInstaller: () -> Unit,
    onOpenBrowser: () -> Unit,
    onSnooze: () -> Unit,
    onSkipVersion: () -> Unit,
) {
    when (val download = state.downloadState) {
        UpdateDownloadState.Idle,
        UpdateDownloadState.Checking,
        is UpdateDownloadState.Available,
        is UpdateDownloadState.UpToDate,
        -> UpdateChoices(null, false, "下载并安装", onStartDownload, onOpenBrowser, state.mustUpdate, onSnooze, onSkipVersion)

        UpdateDownloadState.Cancelled ->
            UpdateChoices("下载已取消。", false, "重新下载", onStartDownload, onOpenBrowser, state.mustUpdate, onSnooze, onSkipVersion)

        is UpdateDownloadState.Downloading -> {
            val known = download.totalBytes > 0L && download.percent >= 0
            UpdateProgress(
                text = download.message.ifBlank { "正在下载" },
                note = if (known) {
                    "${formatUpdateSize(download.downloadedBytes)} / ${formatUpdateSize(download.totalBytes)}"
                } else {
                    formatUpdateSize(download.downloadedBytes)
                },
                progress = if (known) (download.downloadedBytes.toFloat() / download.totalBytes).coerceIn(0f, 1f) else 0.38f,
            )
            DreaminaSecondaryButton(text = "取消下载", onClick = onCancelDownload, modifier = Modifier.fillMaxWidth())
        }

        is UpdateDownloadState.Verifying -> UpdateProgress(
            text = download.message.ifBlank { "正在校验安装包" },
            note = if (download.totalBytes > 0L) formatUpdateSize(download.totalBytes) else "",
            progress = 1f,
        )

        is UpdateDownloadState.PermissionRequired -> UpdateChoices(
            "安装包已通过校验。请允许安装未知应用，返回后会自动打开系统安装界面。", false,
            "去开启权限", onOpenInstallPermissionSettings, onOpenBrowser, state.mustUpdate, onSnooze, null,
        )

        is UpdateDownloadState.Ready -> UpdateChoices(
            "安装包已下载并通过校验。", false, "安装", onRetryLaunchInstaller, onOpenBrowser, state.mustUpdate, onSnooze, null,
        )

        is UpdateDownloadState.Error ->
            UpdateChoices(download.message, true, "重试", onStartDownload, onOpenBrowser, state.mustUpdate, onSnooze, onSkipVersion)
    }
}

@Composable
private fun UpdateChoices(
    note: String?,
    isError: Boolean,
    primary: String,
    onPrimary: () -> Unit,
    onOpenBrowser: () -> Unit,
    mustUpdate: Boolean,
    onSnooze: () -> Unit,
    onSkipVersion: (() -> Unit)?,
) {
    if (!note.isNullOrBlank()) {
        StudioNote(note, Modifier.padding(bottom = 12.dp), tone = if (isError) BadgeTone.Danger else BadgeTone.Neutral)
    }
    DreaminaPrimaryButton(text = primary, onClick = onPrimary, modifier = Modifier.fillMaxWidth())
    Spacer(Modifier.height(8.dp))
    DreaminaSecondaryButton(text = "用浏览器下载", onClick = onOpenBrowser, modifier = Modifier.fillMaxWidth())
    if (!mustUpdate) {
        Row(Modifier.fillMaxWidth().padding(top = 4.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
            QuietLink("稍后提醒", onSnooze)
            if (onSkipVersion != null) QuietLink("跳过这个版本", onSkipVersion)
        }
    }
}

@Composable
private fun UpdateProgress(text: String, note: String, progress: Float) {
    val colors = DreaminaTheme.colors
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(text, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = colors.ink)
        Text(
            note, style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"), color = colors.muted, maxLines = 1,
        )
    }
    DreaminaLiveProgressBar(
        progress = progress, active = true, modifier = Modifier.padding(top = 10.dp, bottom = 18.dp), trackColor = colors.line,
    )
}

@Composable
private fun QuietLink(text: String, onClick: () -> Unit) {
    Text(
        text = text,
        modifier = Modifier.clip(CircleShape).clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 12.dp),
        style = MaterialTheme.typography.bodyMedium,
        color = DreaminaTheme.colors.muted,
    )
}

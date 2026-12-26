package xyz.dreaminastudio.app

import androidx.compose.ui.res.stringResource
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.AdminPanelSettings
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.NewReleases
import androidx.compose.material.icons.outlined.SystemUpdate
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.AppUpdateDialogState
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.core.updater.formatUpdateSize

@OptIn(ExperimentalLayoutApi::class)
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
        DreaminaGlassCard(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .widthIn(max = 460.dp),
            shape = RoundedCornerShape(28.dp),
            containerColor = colors.surfaceOpaque,
            contentPadding = PaddingValues(22.dp),
        ) {
            // Header: Medallion Icon + Title
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                val medallionColors = if (state.mustUpdate) {
                    listOf(colors.warmSoft, colors.dangerSoft)
                } else {
                    listOf(colors.brandSoft, colors.surfaceElevated)
                }
                val medallionBorder = if (state.mustUpdate) colors.warmLine else colors.brandLine
                val medallionTint = if (state.mustUpdate) colors.dangerInk else colors.brandInk

                Surface(
                    modifier = Modifier.size(50.dp),
                    shape = CircleShape,
                    color = colors.surfaceElevated,
                    border = BorderStroke(1.2.dp, medallionBorder),
                ) {
                    Box(
                        modifier = Modifier
                            .background(Brush.linearGradient(medallionColors)),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = if (state.mustUpdate) {
                                Icons.Outlined.NewReleases
                            } else {
                                Icons.Outlined.SystemUpdate
                            },
                            contentDescription = null,
                            tint = medallionTint,
                            modifier = Modifier.size(24.dp),
                        )
                    }
                }

                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    Text(
                        text = if (state.mustUpdate) "重要更新 · 请立即升级" else "发现新版本",
                        style = MaterialTheme.typography.headlineSmall,
                        color = if (state.mustUpdate) colors.dangerInk else colors.ink,
                    )
                    Text(
                        text = "${stringResource(R.string.app_name)} Android 客户端",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
            }

            Spacer(modifier = Modifier.height(14.dp))

            // Version comparison pill + File size badge
            FlowRow(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Surface(
                    shape = CircleShape,
                    color = colors.brandSoft,
                    border = BorderStroke(1.dp, colors.brandLine),
                ) {
                    Text(
                        text = "v${state.currentVersionName} → v${release.versionName} (Build ${release.versionCode})",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.brandInk,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    )
                }

                if (release.fileSize > 0L) {
                    DreaminaStatusBadge(
                        text = formatUpdateSize(release.fileSize),
                        tone = BadgeTone.Neutral,
                    )
                }

                if (state.mustUpdate) {
                    DreaminaStatusBadge(
                        text = "必需升级",
                        tone = BadgeTone.Danger,
                    )
                }
            }

            Spacer(modifier = Modifier.height(14.dp))

            // Scrollable Release Notes Card
            val notesText = release.releaseNotes.trim().ifBlank {
                "包含核心体验优化、界面质感升级与已知问题修复，建议立即升级至最新版本。"
            }
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                color = colors.surfaceSoft,
                border = BorderStroke(1.dp, colors.lineSoft),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 64.dp, max = 168.dp)
                        .verticalScroll(rememberScrollState())
                        .padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = "更新内容",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.muted,
                    )
                    Text(
                        text = notesText,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.ink,
                    )
                }
            }

            Spacer(modifier = Modifier.height(18.dp))

            // State-driven controls
            when (val download = state.downloadState) {
                UpdateDownloadState.Idle,
                UpdateDownloadState.Checking,
                is UpdateDownloadState.Available,
                is UpdateDownloadState.UpToDate,
                UpdateDownloadState.Cancelled,
                -> {
                    if (download is UpdateDownloadState.Cancelled) {
                        Text(
                            text = "已取消下载，可重新发起或改用浏览器下载。",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                        Spacer(modifier = Modifier.height(10.dp))
                    }
                    DreaminaPrimaryButton(
                        text = "立即下载并安装",
                        onClick = onStartDownload,
                        modifier = Modifier.fillMaxWidth(),
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Outlined.Download,
                                contentDescription = null,
                                modifier = Modifier.size(18.dp),
                            )
                        },
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    BrowserFallbackButton(
                        onClick = openBrowserFallback,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (!state.mustUpdate) {
                        Spacer(modifier = Modifier.height(6.dp))
                        DismissActionsRow(
                            onSnooze = onSnooze,
                            onSkipVersion = onSkipVersion,
                        )
                    }
                }

                is UpdateDownloadState.Downloading -> {
                    val hasKnownTotal = download.totalBytes > 0L && download.percent >= 0
                    val progressFraction = if (hasKnownTotal) {
                        (download.downloadedBytes.toFloat() / download.totalBytes.toFloat()).coerceIn(0f, 1f)
                    } else {
                        0.38f
                    }
                    val progressMetric = if (hasKnownTotal) {
                        "${formatUpdateSize(download.downloadedBytes)} / ${formatUpdateSize(download.totalBytes)} · ${download.percent}%"
                    } else {
                        formatUpdateSize(download.downloadedBytes)
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        DreaminaShimmerText(
                            text = download.message.ifBlank { "正在下载安装包…" },
                            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                            baseColor = colors.brandInk,
                            highlightColor = colors.brand,
                            modifier = Modifier.weight(1f),
                        )
                        Text(
                            text = progressMetric,
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = colors.ink,
                        )
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    DreaminaLiveProgressBar(
                        progress = progressFraction,
                        active = true,
                        height = 8.dp,
                    )
                    Spacer(modifier = Modifier.height(14.dp))
                    DreaminaSecondaryButton(
                        text = "取消下载",
                        onClick = onCancelDownload,
                        modifier = Modifier.fillMaxWidth(),
                        containerColor = colors.surfaceElevated,
                    )
                }

                is UpdateDownloadState.Verifying -> {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        DreaminaShimmerText(
                            text = download.message.ifBlank { "正在校验安装包完整性…" },
                            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                            baseColor = colors.brandInk,
                            highlightColor = colors.brand,
                            modifier = Modifier.weight(1f),
                        )
                        if (download.totalBytes > 0L) {
                            Text(
                                text = formatUpdateSize(download.totalBytes),
                                style = MaterialTheme.typography.labelMedium,
                                color = colors.muted,
                            )
                        }
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    DreaminaLiveProgressBar(
                        progress = 1f,
                        active = true,
                        height = 8.dp,
                    )
                    Spacer(modifier = Modifier.height(14.dp))
                    DreaminaSecondaryButton(
                        text = "正在校验签名与完整性…",
                        onClick = {},
                        enabled = false,
                        modifier = Modifier.fillMaxWidth(),
                        containerColor = colors.surfaceElevated,
                    )
                }

                is UpdateDownloadState.PermissionRequired -> {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(16.dp),
                        color = colors.warmSoft,
                        border = BorderStroke(1.dp, colors.warmLine),
                    ) {
                        Row(
                            modifier = Modifier.padding(14.dp),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            verticalAlignment = Alignment.Top,
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.AdminPanelSettings,
                                contentDescription = null,
                                tint = colors.warmInk,
                                modifier = Modifier.size(20.dp),
                            )
                            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(
                                    text = "需要授予应用内安装权限",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = colors.warmInk,
                                )
                                Text(
                                    text = "安装包已校验通过（${formatUpdateSize(download.totalBytes)}）。开启「允许安装未知应用」后返回，将自动拉起系统安装界面。",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.warmInk,
                                )
                            }
                        }
                    }
                    Spacer(modifier = Modifier.height(12.dp))
                    DreaminaPrimaryButton(
                        text = "前往开启安装权限",
                        onClick = onOpenInstallPermissionSettings,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    BrowserFallbackButton(
                        onClick = openBrowserFallback,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (!state.mustUpdate) {
                        Spacer(modifier = Modifier.height(6.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.Center,
                        ) {
                            TextButton(onClick = onSnooze) {
                                Text(
                                    text = "稍后提醒",
                                    style = MaterialTheme.typography.labelLarge,
                                    color = colors.muted,
                                )
                            }
                        }
                    }
                }

                is UpdateDownloadState.Ready -> {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(16.dp),
                        color = colors.successSoft,
                        border = BorderStroke(1.dp, colors.successLine),
                    ) {
                        Row(
                            modifier = Modifier.padding(14.dp),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.CheckCircle,
                                contentDescription = null,
                                tint = colors.success,
                                modifier = Modifier.size(20.dp),
                            )
                            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(
                                    text = "安装包已就绪，校验通过",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = colors.success,
                                )
                                Text(
                                    text = "文件大小 ${formatUpdateSize(download.totalBytes)}，点击下方按钮立即完成安装",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.success,
                                )
                            }
                        }
                    }
                    Spacer(modifier = Modifier.height(12.dp))
                    DreaminaPrimaryButton(
                        text = "立即安装",
                        onClick = onRetryLaunchInstaller,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    BrowserFallbackButton(
                        onClick = openBrowserFallback,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (!state.mustUpdate) {
                        Spacer(modifier = Modifier.height(6.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.Center,
                        ) {
                            TextButton(onClick = onSnooze) {
                                Text(
                                    text = "稍后提醒",
                                    style = MaterialTheme.typography.labelLarge,
                                    color = colors.muted,
                                )
                            }
                        }
                    }
                }

                is UpdateDownloadState.Error -> {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(16.dp),
                        color = colors.dangerSoft,
                        border = BorderStroke(1.dp, colors.dangerLine),
                    ) {
                        Row(
                            modifier = Modifier.padding(14.dp),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            verticalAlignment = Alignment.Top,
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.ErrorOutline,
                                contentDescription = null,
                                tint = colors.dangerInk,
                                modifier = Modifier.size(20.dp),
                            )
                            Text(
                                text = download.message,
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.dangerInk,
                            )
                        }
                    }
                    Spacer(modifier = Modifier.height(12.dp))
                    DreaminaPrimaryButton(
                        text = "重试下载",
                        onClick = onStartDownload,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    BrowserFallbackButton(
                        onClick = openBrowserFallback,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (!state.mustUpdate) {
                        Spacer(modifier = Modifier.height(6.dp))
                        DismissActionsRow(
                            onSnooze = onSnooze,
                            onSkipVersion = onSkipVersion,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun BrowserFallbackButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    DreaminaSecondaryButton(
        text = "用浏览器下载安装包",
        onClick = onClick,
        modifier = modifier,
        containerColor = colors.surfaceElevated,
        leadingIcon = {
            Icon(
                imageVector = Icons.AutoMirrored.Outlined.OpenInNew,
                contentDescription = null,
                modifier = Modifier.size(16.dp),
                tint = colors.ink,
            )
        },
    )
}

@Composable
private fun DismissActionsRow(
    onSnooze: () -> Unit,
    onSkipVersion: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceEvenly,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        TextButton(onClick = onSnooze) {
            Text(
                text = "稍后提醒",
                style = MaterialTheme.typography.labelLarge,
                color = colors.muted,
            )
        }
        TextButton(onClick = onSkipVersion) {
            Text(
                text = "跳过此版本",
                style = MaterialTheme.typography.labelLarge,
                color = colors.faint,
            )
        }
    }
}

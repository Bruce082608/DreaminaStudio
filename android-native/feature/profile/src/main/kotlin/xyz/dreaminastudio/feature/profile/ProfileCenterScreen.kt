package xyz.dreaminastudio.feature.profile

import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioBackButton
import xyz.dreaminastudio.core.designsystem.StudioBarTitle
import xyz.dreaminastudio.core.designsystem.StudioCards
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioInitial
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.StudioPage
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioTag
import xyz.dreaminastudio.core.model.AccountUsage
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.feature.auth.ServerConfigBottomSheet

private enum class ProfileSheet {
    APPEARANCE_STUDIO,
    CREATION_DEFAULTS,
    ACCOUNT_PASSWORD,
    TWO_FACTOR,
    LOGIN_DEVICES,
    SERVER_CONFIG,
}

/** The two account sheets that the drawer can also open. */
enum class AccountSheet { CREDITS, NOTIFICATIONS }

/** The settings page. */
@Composable
fun ProfileCenterScreen(
    offlineDegraded: Boolean,
    themeMode: ThemeMode,
    onSelectTheme: (ThemeMode) -> Unit,
    onOpenAccountSheet: (AccountSheet) -> Unit,
    onBack: () -> Unit,
    viewModel: ProfileCenterViewModel,
    modifier: Modifier = Modifier,
    appearance: AppearanceSettings = DreaminaTheme.appearance,
    onUpdateAppearance: (AppearanceSettings) -> Unit = {},
    availableUpdateRelease: AndroidReleaseInfo? = null,
    onOpenGlobalUpdateSheet: (() -> Unit)? = null,
    onCheckGlobalUpdate: (() -> Unit)? = null,
    isCheckingGlobalUpdate: Boolean = false,
    globalUpToDateFeedback: String? = null,
    globalUpdateError: String? = null,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()

    val effectiveAppearance = remember(appearance, themeMode) {
        if (appearance.themeMode != themeMode) appearance.copy(themeMode = themeMode) else appearance
    }

    val syncAppearance: (AppearanceSettings) -> Unit = { next ->
        if (next.themeMode != effectiveAppearance.themeMode) {
            onSelectTheme(next.themeMode)
        }
        onUpdateAppearance(next)
    }

    val syncThemeMode: (ThemeMode) -> Unit = { nextMode ->
        onSelectTheme(nextMode)
        onUpdateAppearance(effectiveAppearance.copy(themeMode = nextMode))
    }

    var activeSheet by remember { mutableStateOf<ProfileSheet?>(null) }

    val avatarPickerLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickVisualMedia(),
    ) { uri ->
        if (uri != null) {
            viewModel.uploadAvatar(uri)
        }
    }
    val pickAvatar = {
        avatarPickerLauncher.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }

    // Auto-clear top floating banner after a brief display when no sheet is open.
    LaunchedEffect(uiState.bannerMessage, activeSheet) {
        if (uiState.bannerMessage != null && activeSheet == null) {
            delay(3600L)
            viewModel.clearBanner()
        }
    }

    val activeUser = uiState.user
    val effectiveBalance = uiState.billing?.balance ?: activeUser.creditBalance

    Box(modifier = modifier.fillMaxSize()) {
        StudioPage(
            panel = false,
            leading = { StudioBackButton(onBack) },
            center = { StudioBarTitle("设置") },
            trailing = {
                if (uiState.isRefreshing) {
                    Box(Modifier.size(44.dp), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp, color = colors.muted)
                    }
                } else {
                    StudioRoundButton(StudioIcons.Refresh, "刷新个人数据", viewModel::refreshAll)
                }
            },
        ) {
            Column(
                Modifier
                    .fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .navigationBarsPadding()
                    .padding(top = 6.dp, bottom = 32.dp),
            ) {
                StudioCards {
                    AccountCard(
                        user = activeUser,
                        offlineDegraded = offlineDegraded,
                        serverConfig = uiState.serverConfig,
                        isUploadingAvatar = uiState.isUploadingAvatar,
                        avatarUploadPercent = uiState.avatarUploadPercent,
                        onPickAvatar = pickAvatar,
                        onOpenAccount = { activeSheet = ProfileSheet.ACCOUNT_PASSWORD },
                    )

                    val firstRecharge = uiState.billing?.firstRechargeAvailable == true ||
                        uiState.billing?.firstTrialCheckoutAvailable == true
                    StudioGroup {
                        row(
                            "积分与兑换", icon = StudioIcons.Toll,
                            value = ProfileFormatters.formatCredits(effectiveBalance),
                            badge = if (firstRecharge) "首充优惠" else null,
                            onClick = { onOpenAccountSheet(AccountSheet.CREDITS) },
                        )
                        row(
                            "通知", icon = StudioIcons.Notifications, chevron = true,
                            value = if (uiState.unreadCount > 0) "${uiState.unreadCount} 条未读" else null,
                            onClick = { onOpenAccountSheet(AccountSheet.NOTIFICATIONS) },
                        )
                        uiState.usage?.let { usage ->
                            item { UsageStats(usage) }
                            item { StorageUsage(usage) }
                        }
                    }

                    val palette = if (effectiveAppearance.useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                        "系统取色"
                    } else {
                        effectiveAppearance.palette.label
                    }
                    StudioGroup {
                        row(
                            "外观", icon = StudioIcons.Palette, value = "${themeMode.label} · $palette",
                            onClick = { activeSheet = ProfileSheet.APPEARANCE_STUDIO },
                        )
                        row(
                            "创作预设与通知", icon = StudioIcons.Tune, chevron = true,
                            value = uiState.settings?.creationDefaults?.let { CreationEngine.taskLabel(it.taskType) },
                            onClick = { activeSheet = ProfileSheet.CREATION_DEFAULTS },
                        )
                    }

                    StudioGroup {
                        row(
                            "昵称与密码", icon = StudioIcons.Person, chevron = true,
                            onClick = { activeSheet = ProfileSheet.ACCOUNT_PASSWORD },
                        )
                        row(
                            "两步验证", icon = StudioIcons.Shield, value = if (activeUser.totpEnabled) "已开启" else "未开启",
                            onClick = { activeSheet = ProfileSheet.TWO_FACTOR },
                        )
                        row(
                            "登录设备", icon = StudioIcons.Devices, chevron = true,
                            onClick = { activeSheet = ProfileSheet.LOGIN_DEVICES },
                        )
                    }

                    val updateState = uiState.updateState
                    val checking = isCheckingGlobalUpdate || updateState is UpdateDownloadState.Checking
                    val busy = checking || updateState is UpdateDownloadState.Downloading || updateState is UpdateDownloadState.Verifying
                    StudioGroup {
                        row(
                            "服务器", icon = StudioIcons.Dns, chevron = true,
                            value = uiState.serverConfig.apiBaseUrl.substringAfter("://").substringBefore("/"),
                            onClick = { activeSheet = ProfileSheet.SERVER_CONFIG },
                        )
                        row(
                            title = when {
                                checking -> "正在检查更新…"
                                availableUpdateRelease != null && onOpenGlobalUpdateSheet != null ->
                                    "升级到 v${availableUpdateRelease.versionName}"
                                availableUpdateRelease != null -> "发现新版 v${availableUpdateRelease.versionName}"
                                else -> "检查更新"
                            },
                            icon = StudioIcons.SystemUpdate,
                            value = "v${viewModel.currentVersionName} (${viewModel.currentVersionCode})",
                            badge = if (availableUpdateRelease != null) "新" else null,
                            enabled = !busy,
                            onClick = {
                                if (availableUpdateRelease != null && onOpenGlobalUpdateSheet != null) {
                                    onOpenGlobalUpdateSheet()
                                } else {
                                    (onCheckGlobalUpdate ?: viewModel::checkForUpdate)()
                                }
                            },
                        )
                        if (globalUpToDateFeedback != null && updateState !is UpdateDownloadState.UpToDate) {
                            item { UpdateText(globalUpToDateFeedback) }
                        }
                        if (globalUpdateError != null && availableUpdateRelease == null && updateState !is UpdateDownloadState.Error) {
                            item { UpdateText(globalUpdateError, error = true) }
                        }
                        if (updateState !is UpdateDownloadState.Idle && updateState !is UpdateDownloadState.Checking) {
                            item {
                                UpdateStatusPanel(
                                    updateState = updateState,
                                    onStartDownload = viewModel::startDownload,
                                    onCancelDownload = viewModel::cancelDownload,
                                    onDismissUpdate = viewModel::dismissUpdateState,
                                    canInstallPackages = viewModel::canRequestPackageInstalls,
                                    onOpenInstallSettings = { viewModel.openInstallPermissionSettings(context) },
                                    onInstallApk = { path -> viewModel.installApk(path, context) },
                                )
                            }
                        }
                        if (activeUser.isAdmin) {
                            row(
                                "Web 管理后台", icon = StudioIcons.Layers,
                                trailing = { Icon(StudioIcons.OpenInNew, null, Modifier.size(18.dp), tint = colors.muted) },
                                onClick = {
                                    openExternalUrl(context, "${uiState.serverConfig.serverUrl.trimEnd('/')}/#/admin")
                                },
                            )
                        }
                    }

                    StudioGroup {
                        row("退出登录", icon = StudioIcons.Logout, danger = true, onClick = viewModel::logout)
                    }
                }
            }
        }

        if (activeSheet == null && (uiState.bannerMessage != null || uiState.errorMessage != null)) {
            val isError = uiState.errorMessage != null
            DreaminaFloatingBanner(
                message = uiState.errorMessage ?: uiState.bannerMessage.orEmpty(),
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .navigationBarsPadding()
                    .padding(start = 16.dp, end = 16.dp, bottom = 14.dp),
                onDismiss = {
                    if (isError) viewModel.clearError() else viewModel.clearBanner()
                },
            )
        }
    }

    val closeSheet = {
        viewModel.clearBanner()
        viewModel.clearError()
        activeSheet = null
    }
    when (activeSheet) {
        ProfileSheet.APPEARANCE_STUDIO -> AppearanceStudioSheet(
            appearance = effectiveAppearance,
            onUpdateAppearance = syncAppearance,
            onSelectTheme = syncThemeMode,
            onDismiss = { activeSheet = null },
        )

        ProfileSheet.CREATION_DEFAULTS -> CreationDefaultsSheet(
            settings = uiState.settings,
            contractState = uiState.contractState,
            isRefreshing = uiState.isRefreshing,
            onRefresh = viewModel::refreshAll,
            isSaving = uiState.isSavingSettings,
            bannerMessage = uiState.bannerMessage,
            errorMessage = uiState.errorMessage,
            onSave = viewModel::saveAccountSettings,
            onDismiss = closeSheet,
        )

        ProfileSheet.ACCOUNT_PASSWORD -> AccountPasswordSheet(
            currentName = activeUser.name,
            isUpdating = uiState.isUpdatingProfile,
            bannerMessage = uiState.bannerMessage,
            errorMessage = uiState.errorMessage,
            onSaveProfile = viewModel::updateProfile,
            onDismiss = closeSheet,
        )

        ProfileSheet.TWO_FACTOR -> TwoFactorAuthSheet(
            uiState = uiState,
            onLoadStatus = viewModel::loadMfaStatus,
            onSetupMfa = viewModel::setupMfa,
            onEnableMfa = viewModel::enableMfa,
            onDisableMfa = viewModel::disableMfa,
            onShowMessage = viewModel::showBanner,
            onDismiss = {
                viewModel.clearMfaSetup()
                closeSheet()
            },
        )

        ProfileSheet.LOGIN_DEVICES -> LoginDevicesSheet(
            loginEvents = uiState.loginEvents,
            isLoading = uiState.isLoadingLogins,
            isRevoking = uiState.isRevokingSessions,
            bannerMessage = uiState.bannerMessage,
            errorMessage = uiState.errorMessage,
            onRefresh = viewModel::loadLoginEvents,
            onRevokeOtherSessions = viewModel::revokeOtherSessions,
            onDismiss = closeSheet,
        )

        ProfileSheet.SERVER_CONFIG -> ServerConfigBottomSheet(
            currentConfig = uiState.serverConfig,
            onProbe = viewModel::probeServer,
            onSave = viewModel::saveServerConfig,
            onDismiss = { activeSheet = null },
        )

        null -> Unit
    }
}

/** Shows the credits or the notifications sheet over whatever page is open. */
@Composable
fun AccountSheetHost(
    sheet: AccountSheet?,
    viewModel: ProfileCenterViewModel,
    onNavigateNotificationAction: (actionPath: String?, entityId: String?) -> Unit,
    onDismiss: () -> Unit,
) {
    if (sheet == null) return
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    when (sheet) {
        AccountSheet.CREDITS -> CreditsAndRedeemSheet(
            uiState = uiState,
            onRefresh = viewModel::refreshAll,
            onRedeemCode = viewModel::redeemCode,
            onCheckoutFirstTrial = viewModel::checkoutFirstTrial,
            onClearFirstTrialCheckout = viewModel::clearFirstTrialCheckout,
            onShowMessage = viewModel::showBanner,
            onDismiss = {
                viewModel.clearBanner()
                viewModel.clearError()
                onDismiss()
            },
        )

        AccountSheet.NOTIFICATIONS -> NotificationCenterSheet(
            notifications = uiState.notifications,
            unreadCount = uiState.unreadCount,
            isMarkingAll = uiState.isMarkingNotifications,
            onMarkRead = viewModel::markNotificationRead,
            onMarkAllRead = viewModel::markAllNotificationsRead,
            onNavigateAction = onNavigateNotificationAction,
            onDismiss = onDismiss,
        )
    }
}

@Composable
private fun AccountCard(
    user: PublicUser,
    offlineDegraded: Boolean,
    serverConfig: ServerConfig,
    isUploadingAvatar: Boolean,
    avatarUploadPercent: Int,
    onPickAvatar: () -> Unit,
    onOpenAccount: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(MaterialTheme.shapes.medium)
            .background(colors.card)
            .clickable(role = Role.Button, onClick = onOpenAccount)
            .height(71.4.dp)
            .padding(start = 14.dp, end = 15.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier
                .size(44.dp)
                .clip(CircleShape)
                .clickable(enabled = !isUploadingAvatar, role = Role.Button, onClick = onPickAvatar)
                .semantics { contentDescription = "更换头像" },
            contentAlignment = Alignment.Center,
        ) {
            if (isUploadingAvatar) {
                CircularProgressIndicator(Modifier.size(30.dp), strokeWidth = 2.dp, color = colors.ink)
                if (avatarUploadPercent > 0) {
                    Text("$avatarUploadPercent", style = MaterialTheme.typography.labelSmall, color = colors.muted)
                }
            } else {
                ProfileAvatar(user, serverConfig, 44.dp)
            }
        }
        Spacer(Modifier.size(13.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(1.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                Text(
                    text = user.name,
                    modifier = Modifier.weight(1f, fill = false),
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                StudioTag(ProfileFormatters.roleLabel(user.role) + if (offlineDegraded) " · 离线" else "")
            }
            Text(
                text = user.email,
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Icon(StudioIcons.ChevronRight, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.muted)
    }
}

@Composable
fun ProfileAvatar(user: PublicUser, serverConfig: ServerConfig, size: Dp, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val url = user.avatarUrl?.takeIf { it.isNotBlank() }?.let { serverConfig.resolveUrl(it) }
    if (url.isNullOrBlank()) {
        StudioInitial(user.name, size, modifier)
        return
    }
    val request = remember(context, url, user.avatarUpdatedAt) {
        ImageRequest.Builder(context).data(url).crossfade(true).build()
    }
    SubcomposeAsyncImage(
        model = request,
        contentDescription = null,
        contentScale = ContentScale.Crop,
        modifier = modifier.size(size).clip(CircleShape),
        loading = { StudioInitial(user.name, size) },
        error = { StudioInitial(user.name, size) },
    )
}

@Composable
private fun UsageStats(usage: AccountUsage) {
    Row(Modifier.fillMaxWidth().padding(vertical = 14.dp, horizontal = 8.dp)) {
        UsageMetricItem("本月视频", usage.month.videos, usage.total.videos, Modifier.weight(1f))
        UsageMetricItem("本月图片", usage.month.images, usage.total.images, Modifier.weight(1f))
        UsageMetricItem("本月用掉积分", usage.month.creditsSpent, usage.total.creditsSpent, Modifier.weight(1f))
    }
}

@Composable
private fun UsageMetricItem(label: String, value: Int, total: Int, modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    Column(
        modifier = modifier.semantics(mergeDescendants = true) {},
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(1.dp),
    ) {
        Text(
            ProfileFormatters.formatCredits(value),
            style = MaterialTheme.typography.titleLarge.copy(fontFeatureSettings = "tnum"), color = colors.ink,
        )
        Text(label, style = MaterialTheme.typography.bodySmall, color = colors.muted)
        Text("累计 ${ProfileFormatters.formatCredits(total)}", style = MaterialTheme.typography.labelSmall, color = colors.faint)
    }
}

@Composable
private fun StorageUsage(usage: AccountUsage) {
    val colors = DreaminaTheme.colors
    val storage = usage.storage
    val size = ProfileFormatters.formatBytes(storage.libraryBytes) +
        if (storage.libraryLimitBytes > 0L) " / ${ProfileFormatters.formatBytes(storage.libraryLimitBytes)}" else ""
    val count = if (storage.libraryLimitCount > 0) {
        "${storage.libraryCount}/${storage.libraryLimitCount} 项"
    } else {
        "${storage.libraryCount} 项"
    }
    Column(
        Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.6.dp, top = 15.dp, bottom = 17.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("资产库空间", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge, color = colors.ink)
            Text("$size · $count", style = MaterialTheme.typography.bodySmall, color = colors.muted)
        }
        if (storage.libraryLimitBytes > 0L) {
            DreaminaLiveProgressBar(
                progress = (storage.libraryBytes.toFloat() / storage.libraryLimitBytes.toFloat()).coerceIn(0f, 1f),
                active = false,
            )
        }
    }
}

@Composable
private fun UpdateText(text: String, error: Boolean = false) {
    Text(
        text = text,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
        style = MaterialTheme.typography.bodySmall,
        color = if (error) DreaminaTheme.colors.dangerInk else DreaminaTheme.colors.muted,
    )
}

@Composable
private fun UpdateStatusPanel(
    updateState: UpdateDownloadState,
    onStartDownload: (AndroidReleaseInfo) -> Unit,
    onCancelDownload: () -> Unit,
    onDismissUpdate: () -> Unit,
    canInstallPackages: () -> Boolean,
    onOpenInstallSettings: () -> Unit,
    onInstallApk: (String) -> Result<Unit>,
) {
    val colors = DreaminaTheme.colors
    when (updateState) {
        UpdateDownloadState.Idle,
        UpdateDownloadState.Checking,
        -> Unit

        is UpdateDownloadState.UpToDate -> UpdateText("已经是最新版本（v${updateState.currentVersionName}）")

        is UpdateDownloadState.Available -> UpdateBlock {
            val release = updateState.release
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                Text(
                    "新版本 v${release.versionName} (${release.versionCode})",
                    style = MaterialTheme.typography.titleMedium, color = colors.ink,
                )
                if (updateState.mustUpdate) StudioTag("建议更新", strong = true)
            }
            if (release.releaseNotes.isNotBlank()) {
                Text(release.releaseNotes, style = MaterialTheme.typography.bodySmall, color = colors.muted)
            }
            if (release.fileSize > 0L) {
                Text(
                    "安装包 ${ProfileFormatters.formatBytes(release.fileSize)}",
                    style = MaterialTheme.typography.bodySmall, color = colors.muted,
                )
            }
            Row(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                StudioPillButton(
                    "稍后", onDismissUpdate, Modifier.weight(1f), container = colors.surfaceSubtle, contentColor = colors.ink, height = 44.dp,
                )
                StudioPillButton("下载并安装", { onStartDownload(release) }, Modifier.weight(1f), height = 44.dp)
            }
        }

        is UpdateDownloadState.Downloading -> UpdateBlock {
            Row {
                Text(updateState.message, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = colors.ink)
                Text(
                    if (updateState.percent >= 0) "${updateState.percent}%" else ProfileFormatters.formatBytes(updateState.downloadedBytes),
                    style = MaterialTheme.typography.bodyMedium, color = colors.muted,
                )
            }
            DreaminaLiveProgressBar(progress = updateState.percent.coerceAtLeast(0) / 100f, active = true)
            StudioPillButton(
                "取消下载", onCancelDownload, Modifier.fillMaxWidth(), container = colors.surfaceSubtle, contentColor = colors.ink, height = 44.dp,
            )
        }

        is UpdateDownloadState.Verifying -> UpdateText(updateState.message)

        is UpdateDownloadState.Ready -> UpdateBlock {
            val needsPermission = !canInstallPackages()
            Text(
                "安装包已校验（${ProfileFormatters.formatBytes(updateState.totalBytes)}）",
                style = MaterialTheme.typography.titleMedium, color = colors.ink,
            )
            if (needsPermission) {
                Text("首次在应用内安装，要先允许「安装未知应用」。", style = MaterialTheme.typography.bodySmall, color = colors.muted)
                StudioPillButton("去授权并安装", onOpenInstallSettings, Modifier.fillMaxWidth(), height = 44.dp)
            } else {
                StudioPillButton("立即安装", { onInstallApk(updateState.apkFilePath) }, Modifier.fillMaxWidth(), height = 44.dp)
            }
        }

        is UpdateDownloadState.PermissionRequired -> UpdateBlock {
            Text(
                "安装包已校验（${ProfileFormatters.formatBytes(updateState.totalBytes)}）",
                style = MaterialTheme.typography.titleMedium, color = colors.ink,
            )
            Text("首次在应用内安装，要先允许「安装未知应用」。", style = MaterialTheme.typography.bodySmall, color = colors.muted)
            StudioPillButton("去开启安装权限", onOpenInstallSettings, Modifier.fillMaxWidth(), height = 44.dp)
        }

        UpdateDownloadState.Cancelled -> UpdateText("已取消下载")

        is UpdateDownloadState.Error -> UpdateText(updateState.message, error = true)
    }
}

@Composable
private fun UpdateBlock(content: @Composable () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) { content() }
}

/** What just happened inside a sheet: a mistake in red, anything else in grey. */
@Composable
internal fun SheetInlineFeedback(bannerMessage: String?, errorMessage: String?) {
    when {
        !errorMessage.isNullOrBlank() -> StudioNote(errorMessage, tone = BadgeTone.Danger)
        !bannerMessage.isNullOrBlank() -> StudioNote(bannerMessage)
    }
}

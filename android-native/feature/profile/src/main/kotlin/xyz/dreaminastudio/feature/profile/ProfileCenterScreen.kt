package xyz.dreaminastudio.feature.profile

import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Logout
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.outlined.AccountBalanceWallet
import androidx.compose.material.icons.outlined.AdminPanelSettings
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.CameraAlt
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.outlined.DarkMode
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.LightMode
import androidx.compose.material.icons.outlined.ManageAccounts
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Palette
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Storage
import androidx.compose.material.icons.outlined.SystemUpdate
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material.icons.outlined.VerifiedUser
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaProgressiveTopBar
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AccountUsage
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.feature.auth.ServerConfigBottomSheet

private enum class ProfileSheet {
    CREDITS,
    NOTIFICATIONS,
    APPEARANCE_STUDIO,
    CREATION_DEFAULTS,
    ACCOUNT_PASSWORD,
    TWO_FACTOR,
    LOGIN_DEVICES,
    SERVER_CONFIG,
}

@Composable
fun ProfileCenterScreen(
    user: PublicUser,
    offlineDegraded: Boolean,
    themeMode: ThemeMode,
    onSelectTheme: (ThemeMode) -> Unit,
    onOpenAssets: () -> Unit,
    onOpenInspiration: () -> Unit,
    onNavigateNotificationAction: (actionPath: String?, entityId: String?) -> Unit,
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
    val dockBottomPadding = LocalFloatingDockPadding.current
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()

    LaunchedEffect(user) {
        viewModel.syncExternalUser(user)
    }

    val effectiveAppearance = remember(appearance, themeMode) {
        if (appearance.themeMode != themeMode) {
            appearance.copy(themeMode = themeMode)
        } else {
            appearance
        }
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

    // Auto-clear top floating banner after a brief display when no sheet is open.
    LaunchedEffect(uiState.bannerMessage, activeSheet) {
        if (uiState.bannerMessage != null && activeSheet == null) {
            delay(3600L)
            viewModel.clearBanner()
        }
    }

    val activeUser = uiState.user
    val effectiveBalance = uiState.billing?.balance ?: activeUser.creditBalance

    Box(
        modifier = modifier.fillMaxSize(),
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(
                    start = 20.dp,
                    end = 20.dp,
                    top = 78.dp,
                    bottom = 18.dp + dockBottomPadding,
                ),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // 1. Hero Profile Card
            HeroProfileCard(
                user = activeUser,
                offlineDegraded = offlineDegraded,
                effectiveBalance = effectiveBalance,
                firstRechargeAvailable = uiState.billing?.firstRechargeAvailable == true ||
                    uiState.billing?.firstTrialCheckoutAvailable == true,
                avatarFullUrl = activeUser.avatarUrl
                    ?.takeIf { it.isNotBlank() }
                    ?.let { uiState.serverConfig.resolveUrl(it) },
                isUploadingAvatar = uiState.isUploadingAvatar,
                avatarUploadPercent = uiState.avatarUploadPercent,
                onPickAvatar = {
                    avatarPickerLauncher.launch(
                        PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                    )
                },
                onOpenCredits = { activeSheet = ProfileSheet.CREDITS },
                onOpenTwoFactor = { activeSheet = ProfileSheet.TWO_FACTOR },
            )

            // 2. Usage Strip (when usage != null, or subtle shimmer during initial load)
            val usage = uiState.usage
            if (usage != null) {
                UsageStatsCard(usage = usage)
            } else if (uiState.isRefreshing) {
                DreaminaGlassCard(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(22.dp),
                ) {
                    DreaminaShimmerBox(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(74.dp),
                        shape = RoundedCornerShape(12.dp),
                    )
                }
            }

            // 3. Creator Tools 2x2 Grid
            Text(
                text = "创作者工具",
                style = MaterialTheme.typography.titleSmall,
                color = colors.muted,
            )
            CreatorToolsGrid(
                unreadCount = uiState.unreadCount,
                effectiveBalance = effectiveBalance,
                onOpenAssets = onOpenAssets,
                onOpenInspiration = onOpenInspiration,
                onOpenNotifications = { activeSheet = ProfileSheet.NOTIFICATIONS },
                onOpenCredits = { activeSheet = ProfileSheet.CREDITS },
            )

            // 4. Appearance & Wallpaper Studio Card
            AppearanceStudioCard(
                appearance = effectiveAppearance,
                onSelectQuickTheme = syncThemeMode,
                onOpenStudio = { activeSheet = ProfileSheet.APPEARANCE_STUDIO },
            )

            // 5. Preferences, Security & Client Settings Card
            Text(
                text = "偏好、安全与客户端设置",
                style = MaterialTheme.typography.titleSmall,
                color = colors.muted,
            )
            val creationSummary = uiState.settings?.creationDefaults?.let { defaults ->
                "${CreationEngine.taskLabel(defaults.taskType)} · ${defaults.ratio} · ${defaults.resolution.uppercase()}"
            } ?: "默认规格与通知开关"

            DreaminaGlassCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(22.dp),
                contentPadding = PaddingValues(0.dp),
            ) {
                SettingsListRow(
                    icon = Icons.Outlined.Tune,
                    title = "创作与导演预设",
                    subtitle = creationSummary,
                    onClick = { activeSheet = ProfileSheet.CREATION_DEFAULTS },
                )
                HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                SettingsListRow(
                    icon = Icons.Outlined.ManageAccounts,
                    title = "账号昵称与密码",
                    subtitle = activeUser.name,
                    onClick = { activeSheet = ProfileSheet.ACCOUNT_PASSWORD },
                )
                HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                SettingsListRow(
                    icon = Icons.Outlined.VerifiedUser,
                    title = "两步验证 (2FA)",
                    subtitle = if (activeUser.totpEnabled) "已受动态口令保护" else "建议开启以保护账号资产",
                    trailingBadge = {
                        DreaminaStatusBadge(
                            text = if (activeUser.totpEnabled) "已开启" else "未开启",
                            tone = if (activeUser.totpEnabled) BadgeTone.Success else BadgeTone.Neutral,
                        )
                    },
                    onClick = { activeSheet = ProfileSheet.TWO_FACTOR },
                )
                HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                SettingsListRow(
                    icon = Icons.Outlined.Devices,
                    title = "登录设备与会话",
                    subtitle = "查看近期登录 IP 或下线其他设备",
                    onClick = { activeSheet = ProfileSheet.LOGIN_DEVICES },
                )
                HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                SettingsListRow(
                    icon = Icons.Outlined.Dns,
                    title = "服务器配置",
                    subtitle = uiState.serverConfig.apiBaseUrl,
                    trailingBadge = {
                        DreaminaStatusBadge(text = "切换", tone = BadgeTone.Neutral)
                    },
                    onClick = { activeSheet = ProfileSheet.SERVER_CONFIG },
                )
                HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                AppUpdateSectionRow(
                    versionName = viewModel.currentVersionName,
                    versionCode = viewModel.currentVersionCode,
                    updateState = uiState.updateState,
                    availableUpdateRelease = availableUpdateRelease,
                    onOpenGlobalUpdateSheet = onOpenGlobalUpdateSheet,
                    isCheckingGlobalUpdate = isCheckingGlobalUpdate,
                    globalUpToDateFeedback = globalUpToDateFeedback,
                    globalUpdateError = globalUpdateError,
                    onCheckUpdate = {
                        if (availableUpdateRelease != null && onOpenGlobalUpdateSheet != null) {
                            onOpenGlobalUpdateSheet()
                        } else {
                            (onCheckGlobalUpdate ?: viewModel::checkForUpdate)()
                        }
                    },
                    onStartDownload = viewModel::startDownload,
                    onCancelDownload = viewModel::cancelDownload,
                    onDismissUpdate = viewModel::dismissUpdateState,
                    canInstallPackages = viewModel::canRequestPackageInstalls,
                    onOpenInstallSettings = { viewModel.openInstallPermissionSettings(context) },
                    onInstallApk = { path -> viewModel.installApk(path, context) },
                )
            }

            // 6. Admin-only Web Admin Console shortcut via Chrome Custom Tabs
            if (activeUser.isAdmin) {
                DreaminaGlassCard(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(20.dp),
                    containerColor = colors.brandSoft.copy(alpha = if (colors.isDark) 0.72f else 0.85f),
                    onClick = {
                        val adminUrl = "${uiState.serverConfig.serverUrl.trimEnd('/')}/#/admin"
                        openExternalUrl(context, adminUrl)
                    },
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                            modifier = Modifier.weight(1f),
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(40.dp)
                                    .background(colors.surface, CircleShape),
                                contentAlignment = Alignment.Center,
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.AdminPanelSettings,
                                    contentDescription = null,
                                    tint = colors.brandInk,
                                )
                            }
                            Column {
                                Text(
                                    text = "打开 Web 管理后台",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = colors.brandInk,
                                )
                                Text(
                                    text = "使用系统安全浏览器管理用户、充值码与版本发布",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.muted,
                                )
                            }
                        }
                        Icon(
                            imageVector = Icons.AutoMirrored.Outlined.OpenInNew,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                            tint = colors.brandInk,
                        )
                    }
                }
            }

            Spacer(modifier = Modifier.height(2.dp))

            // 7. Logout CTA
            DreaminaSecondaryButton(
                text = "退出登录",
                onClick = viewModel::logout,
                modifier = Modifier.fillMaxWidth(),
                containerColor = colors.glassSurfaceStrong,
                contentColor = colors.dangerInk,
                borderColor = colors.dangerLine,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.AutoMirrored.Outlined.Logout,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                        tint = colors.dangerInk,
                    )
                },
            )

            Spacer(modifier = Modifier.height(12.dp))
        }

        // Progressive Floating Top Header
        DreaminaProgressiveTopBar(
            modifier = Modifier.align(Alignment.TopCenter),
            contentPadding = PaddingValues(horizontal = 20.dp, vertical = 12.dp),
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = "个人中心",
                        style = MaterialTheme.typography.headlineSmall,
                        color = colors.ink,
                    )
                    Surface(
                        shape = CircleShape,
                        color = if (offlineDegraded) colors.warmSoft else colors.glassSurfaceStrong,
                        border = BorderStroke(
                            width = 1.dp,
                            color = if (offlineDegraded) colors.warmLine else colors.glassBorder,
                        ),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .clip(CircleShape)
                                    .background(
                                        when {
                                            uiState.isRefreshing -> colors.brand
                                            offlineDegraded -> colors.warm
                                            else -> colors.success
                                        },
                                    ),
                            )
                            Text(
                                text = when {
                                    uiState.isRefreshing -> "同步中"
                                    offlineDegraded -> "离线缓存"
                                    else -> "工作台已连接"
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = if (offlineDegraded) colors.warmInk else colors.muted,
                            )
                        }
                    }
                }
                Text(
                    text = "账号资产、创作预设与外观工坊",
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Surface(
                    onClick = viewModel::refreshAll,
                    enabled = !uiState.isRefreshing,
                    modifier = Modifier
                        .size(38.dp)
                        .tactilePress(enabled = !uiState.isRefreshing),
                    shape = CircleShape,
                    color = colors.glassSurfaceStrong,
                    border = BorderStroke(
                        1.dp,
                        Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
                    ),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        if (uiState.isRefreshing) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(16.dp),
                                strokeWidth = 2.dp,
                                color = colors.brand,
                            )
                        } else {
                            Icon(
                                imageVector = Icons.Outlined.Refresh,
                                contentDescription = "刷新个人数据",
                                modifier = Modifier.size(18.dp),
                                tint = colors.muted,
                            )
                        }
                    }
                }

                Surface(
                    onClick = { activeSheet = ProfileSheet.NOTIFICATIONS },
                    modifier = Modifier
                        .size(38.dp)
                        .tactilePress(),
                    shape = CircleShape,
                    color = colors.glassSurfaceStrong,
                    border = BorderStroke(
                        1.dp,
                        Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
                    ),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        if (uiState.unreadCount > 0) {
                            BadgedBox(
                                badge = {
                                    Badge(
                                        containerColor = colors.brand,
                                        contentColor = colors.onBrand,
                                    ) {
                                        Text(
                                            text = if (uiState.unreadCount > 99) "99+" else "${uiState.unreadCount}",
                                            style = MaterialTheme.typography.labelSmall,
                                        )
                                    }
                                },
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.Notifications,
                                    contentDescription = "通知中心",
                                    modifier = Modifier.size(18.dp),
                                    tint = colors.ink,
                                )
                            }
                        } else {
                            Icon(
                                imageVector = Icons.Outlined.Notifications,
                                contentDescription = "通知中心",
                                modifier = Modifier.size(18.dp),
                                tint = colors.muted,
                            )
                        }
                    }
                }
            }
        }

        // Bottom floating banner when no sheet is open
        if (activeSheet == null && (uiState.bannerMessage != null || uiState.errorMessage != null)) {
            val isError = uiState.errorMessage != null
            val message = uiState.errorMessage ?: uiState.bannerMessage.orEmpty()
            DreaminaFloatingBanner(
                message = message,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(
                        start = 20.dp,
                        end = 20.dp,
                        bottom = 14.dp + dockBottomPadding,
                    ),
                onDismiss = {
                    if (isError) viewModel.clearError() else viewModel.clearBanner()
                },
                leadingIcon = {
                    Icon(
                        imageVector = if (isError) Icons.Outlined.Notifications else Icons.Outlined.CheckCircle,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                },
            )
        }
    }

    // Bottom Sheets
    when (activeSheet) {
        ProfileSheet.CREDITS -> CreditsAndRedeemSheet(
            uiState = uiState,
            onRefresh = viewModel::refreshAll,
            onRedeemCode = viewModel::redeemCode,
            onCheckoutFirstTrial = viewModel::checkoutFirstTrial,
            onClearFirstTrialCheckout = viewModel::clearFirstTrialCheckout,
            onShowMessage = viewModel::showBanner,
            onDismiss = {
                viewModel.clearBanner()
                viewModel.clearError()
                activeSheet = null
            },
        )

        ProfileSheet.NOTIFICATIONS -> NotificationCenterSheet(
            notifications = uiState.notifications,
            unreadCount = uiState.unreadCount,
            isMarkingAll = uiState.isMarkingNotifications,
            onMarkRead = viewModel::markNotificationRead,
            onMarkAllRead = viewModel::markAllNotificationsRead,
            onNavigateAction = onNavigateNotificationAction,
            onDismiss = { activeSheet = null },
        )

        ProfileSheet.APPEARANCE_STUDIO -> AppearanceStudioSheet(
            appearance = effectiveAppearance,
            onUpdateAppearance = syncAppearance,
            onSelectTheme = syncThemeMode,
            onDismiss = { activeSheet = null },
        )

        ProfileSheet.CREATION_DEFAULTS -> CreationDefaultsSheet(
            settings = uiState.settings,
            contractState = uiState.contractState,
            isSaving = uiState.isSavingSettings,
            bannerMessage = uiState.bannerMessage,
            errorMessage = uiState.errorMessage,
            onSave = viewModel::saveAccountSettings,
            onDismiss = {
                viewModel.clearBanner()
                viewModel.clearError()
                activeSheet = null
            },
        )

        ProfileSheet.ACCOUNT_PASSWORD -> AccountPasswordSheet(
            currentName = activeUser.name,
            isUpdating = uiState.isUpdatingProfile,
            bannerMessage = uiState.bannerMessage,
            errorMessage = uiState.errorMessage,
            onSaveProfile = viewModel::updateProfile,
            onDismiss = {
                viewModel.clearBanner()
                viewModel.clearError()
                activeSheet = null
            },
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
                viewModel.clearBanner()
                viewModel.clearError()
                activeSheet = null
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
            onDismiss = {
                viewModel.clearBanner()
                viewModel.clearError()
                activeSheet = null
            },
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

@Composable
private fun HeroProfileCard(
    user: PublicUser,
    offlineDegraded: Boolean,
    effectiveBalance: Int,
    firstRechargeAvailable: Boolean,
    avatarFullUrl: String?,
    isUploadingAvatar: Boolean,
    avatarUploadPercent: Int,
    onPickAvatar: () -> Unit,
    onOpenCredits: () -> Unit,
    onOpenTwoFactor: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current

    DreaminaGlassCard(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(24.dp),
        containerColor = colors.glassSurfaceStrong,
        contentPadding = PaddingValues(18.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Circular Avatar with Subtle Radial Palette Glow Halo & Camera Edit Badge
            Box(
                modifier = Modifier.size(80.dp),
                contentAlignment = Alignment.Center,
            ) {
                Canvas(modifier = Modifier.fillMaxSize()) {
                    drawCircle(
                        brush = Brush.radialGradient(
                            colors = listOf(
                                colors.ambientGlowPrimary.copy(alpha = if (colors.isDark) 0.34f else 0.24f),
                                colors.ambientGlowSecondary.copy(alpha = if (colors.isDark) 0.14f else 0.10f),
                                Color.Transparent,
                            ),
                        ),
                    )
                }

                Box(
                    modifier = Modifier
                        .size(68.dp)
                        .tactilePress(enabled = !isUploadingAvatar)
                        .clickable(enabled = !isUploadingAvatar, onClick = onPickAvatar),
                ) {
                    Surface(
                        modifier = Modifier.size(68.dp),
                        shape = CircleShape,
                        color = colors.brandSoft,
                        border = BorderStroke(
                            1.5.dp,
                            Brush.linearGradient(
                                listOf(colors.glassHighlight, colors.brandLine),
                            ),
                        ),
                    ) {
                        if (!avatarFullUrl.isNullOrBlank()) {
                            val request = remember(context, avatarFullUrl, user.avatarUpdatedAt) {
                                ImageRequest.Builder(context)
                                    .data(avatarFullUrl)
                                    .crossfade(true)
                                    .build()
                            }
                            SubcomposeAsyncImage(
                                model = request,
                                contentDescription = "${user.name} 头像",
                                contentScale = ContentScale.Crop,
                                modifier = Modifier
                                    .fillMaxSize()
                                    .clip(CircleShape),
                                loading = {
                                    AvatarInitialFallback(name = user.name)
                                },
                                error = {
                                    AvatarInitialFallback(name = user.name)
                                },
                            )
                        } else {
                            AvatarInitialFallback(name = user.name)
                        }
                    }

                    if (isUploadingAvatar) {
                        Box(
                            modifier = Modifier
                                .size(68.dp)
                                .clip(CircleShape)
                                .background(colors.scrimDark),
                            contentAlignment = Alignment.Center,
                        ) {
                            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(20.dp),
                                    strokeWidth = 2.dp,
                                    color = Color.White,
                                )
                                if (avatarUploadPercent > 0) {
                                    Text(
                                        text = "$avatarUploadPercent%",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = Color.White,
                                    )
                                }
                            }
                        }
                    }

                    // Camera Edit Badge
                    Box(
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .size(24.dp)
                            .clip(CircleShape)
                            .background(colors.ink)
                            .border(1.5.dp, colors.surfaceElevated, CircleShape),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.CameraAlt,
                            contentDescription = "更换头像",
                            modifier = Modifier.size(13.dp),
                            tint = colors.onInk,
                        )
                    }
                }
            }

            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text(
                    text = user.name,
                    style = MaterialTheme.typography.titleLarge,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = user.email,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(modifier = Modifier.height(2.dp))
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    DreaminaStatusBadge(
                        text = ProfileFormatters.roleLabel(user.role),
                        tone = if (user.isAdmin) BadgeTone.Brand else BadgeTone.Neutral,
                    )
                    DreaminaStatusBadge(
                        text = if (user.totpEnabled) "2FA 已开启" else "2FA 未开启",
                        tone = if (user.totpEnabled) BadgeTone.Success else BadgeTone.Neutral,
                        modifier = Modifier.clickable(onClick = onOpenTwoFactor),
                    )
                    if (offlineDegraded) {
                        DreaminaStatusBadge(text = "离线缓存", tone = BadgeTone.Warm)
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(14.dp))

        // Luminous Frosted Credit Balance Pill
        Surface(
            onClick = onOpenCredits,
            modifier = Modifier
                .fillMaxWidth()
                .tactilePress(),
            shape = RoundedCornerShape(18.dp),
            color = colors.glassSurface,
            border = BorderStroke(
                width = 1.dp,
                brush = Brush.verticalGradient(
                    colors = listOf(colors.glassHighlight, colors.brandLine.copy(alpha = 0.72f)),
                ),
            ),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(
                        Brush.horizontalGradient(
                            colors = listOf(
                                colors.goldSoft.copy(alpha = if (colors.isDark) 0.52f else 0.72f),
                                colors.brandSoft.copy(alpha = if (colors.isDark) 0.48f else 0.62f),
                                colors.glassSurfaceStrong.copy(alpha = 0.55f),
                            ),
                        ),
                    )
                    .padding(horizontal = 15.dp, vertical = 13.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Text(
                                text = "可用创作积分",
                                style = MaterialTheme.typography.labelMedium,
                                color = colors.muted,
                            )
                            if (firstRechargeAvailable) {
                                DreaminaStatusBadge(text = "首充优惠", tone = BadgeTone.Warm)
                            }
                        }
                        Spacer(modifier = Modifier.height(2.dp))
                        Text(
                            text = ProfileFormatters.formatCredits(effectiveBalance),
                            style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Bold),
                            color = colors.ink,
                        )
                    }

                    Surface(
                        onClick = onOpenCredits,
                        shape = CircleShape,
                        color = colors.ink,
                        contentColor = colors.onInk,
                        border = BorderStroke(0.75.dp, colors.glassHighlight.copy(alpha = 0.4f)),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 9.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.AccountBalanceWallet,
                                contentDescription = null,
                                modifier = Modifier.size(15.dp),
                            )
                            Text(
                                text = "充值与明细",
                                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun AvatarInitialFallback(name: String) {
    val colors = DreaminaTheme.colors
    Box(
        modifier = Modifier.fillMaxSize(),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = name.trim().firstOrNull()?.uppercase() ?: "D",
            style = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.Bold),
            color = colors.brandInk,
        )
    }
}

@Composable
private fun UsageStatsCard(usage: AccountUsage) {
    val colors = DreaminaTheme.colors
    DreaminaGlassCard(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(22.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            UsageMetricItem(
                label = "本月视频",
                value = ProfileFormatters.formatCredits(usage.month.videos),
                sublabel = "累计 ${ProfileFormatters.formatCredits(usage.total.videos)}",
                modifier = Modifier.weight(1f),
            )
            Box(
                modifier = Modifier
                    .width(1.dp)
                    .height(34.dp)
                    .background(colors.lineSoft),
            )
            UsageMetricItem(
                label = "本月图片",
                value = ProfileFormatters.formatCredits(usage.month.images),
                sublabel = "累计 ${ProfileFormatters.formatCredits(usage.total.images)}",
                modifier = Modifier.weight(1f),
            )
            Box(
                modifier = Modifier
                    .width(1.dp)
                    .height(34.dp)
                    .background(colors.lineSoft),
            )
            UsageMetricItem(
                label = "累计消耗积分",
                value = ProfileFormatters.formatCredits(usage.total.creditsSpent),
                sublabel = "本月 ${ProfileFormatters.formatCredits(usage.month.creditsSpent)}",
                modifier = Modifier.weight(1f),
            )
        }

        Spacer(modifier = Modifier.height(12.dp))
        HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
        Spacer(modifier = Modifier.height(10.dp))

        val storage = usage.storage
        val usedText = ProfileFormatters.formatBytes(storage.libraryBytes)
        val limitText = if (storage.libraryLimitBytes > 0L) {
            " / ${ProfileFormatters.formatBytes(storage.libraryLimitBytes)}"
        } else {
            ""
        }
        val countText = if (storage.libraryLimitCount > 0) {
            "${storage.libraryCount}/${storage.libraryLimitCount} 项"
        } else {
            "${storage.libraryCount} 项"
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.Storage,
                    contentDescription = null,
                    modifier = Modifier.size(15.dp),
                    tint = colors.muted,
                )
                Text(
                    text = "资产库空间：$usedText$limitText",
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.muted,
                )
            }
            Text(
                text = countText,
                style = MaterialTheme.typography.labelMedium,
                color = colors.faint,
            )
        }

        if (storage.libraryLimitBytes > 0L) {
            val fraction = (storage.libraryBytes.toFloat() / storage.libraryLimitBytes.toFloat())
                .coerceIn(0f, 1f)
            Spacer(modifier = Modifier.height(8.dp))
            DreaminaLiveProgressBar(
                progress = fraction,
                active = false,
                height = 5.dp,
            )
        }
    }
}

@Composable
private fun UsageMetricItem(
    label: String,
    value: String,
    sublabel: String,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    Column(
        modifier = modifier.padding(horizontal = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            color = colors.muted,
        )
        Text(
            text = value,
            style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold),
            color = colors.ink,
        )
        Text(
            text = sublabel,
            style = MaterialTheme.typography.labelSmall,
            color = colors.faint,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun CreatorToolsGrid(
    unreadCount: Int,
    effectiveBalance: Int,
    onOpenAssets: () -> Unit,
    onOpenInspiration: () -> Unit,
    onOpenNotifications: () -> Unit,
    onOpenCredits: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            CreatorToolTile(
                icon = Icons.Outlined.Collections,
                gradientColors = listOf(colors.brand, colors.ambientGlowSecondary),
                title = "资产库",
                subtitle = "角色与场景参考",
                onClick = onOpenAssets,
                modifier = Modifier.weight(1f),
            )
            CreatorToolTile(
                icon = Icons.Outlined.AutoAwesome,
                gradientColors = listOf(Color(0xFF7B61FF), Color(0xFFE07AA8)),
                title = "找灵感",
                subtitle = "视频拆解与创意",
                onClick = onOpenInspiration,
                modifier = Modifier.weight(1f),
            )
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            CreatorToolTile(
                icon = Icons.Outlined.Notifications,
                gradientColors = listOf(Color(0xFF3E78C9), Color(0xFF56A8D8)),
                title = "通知中心",
                subtitle = if (unreadCount > 0) "$unreadCount 条未读提醒" else "系统与任务消息",
                badgeText = if (unreadCount > 0) "$unreadCount" else null,
                onClick = onOpenNotifications,
                modifier = Modifier.weight(1f),
            )
            CreatorToolTile(
                icon = Icons.Outlined.AccountBalanceWallet,
                gradientColors = listOf(colors.goldWarm, Color(0xFFE7AA4F)),
                title = "积分与兑换",
                subtitle = "余额 ${ProfileFormatters.formatCredits(effectiveBalance)}",
                onClick = onOpenCredits,
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@Composable
private fun CreatorToolTile(
    icon: ImageVector,
    gradientColors: List<Color>,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    badgeText: String? = null,
) {
    val colors = DreaminaTheme.colors
    DreaminaGlassCard(
        modifier = modifier,
        shape = RoundedCornerShape(20.dp),
        onClick = onClick,
        contentPadding = PaddingValues(14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.Top,
        ) {
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .clip(CircleShape)
                    .background(Brush.linearGradient(gradientColors))
                    .border(1.dp, Color.White.copy(alpha = 0.42f), CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    modifier = Modifier.size(19.dp),
                    tint = Color.White,
                )
            }
            if (!badgeText.isNullOrBlank()) {
                DreaminaStatusBadge(text = badgeText, tone = BadgeTone.Brand)
            }
        }
        Spacer(modifier = Modifier.height(11.dp))
        Text(
            text = title,
            style = MaterialTheme.typography.titleSmall,
            color = colors.ink,
        )
        Spacer(modifier = Modifier.height(2.dp))
        Text(
            text = subtitle,
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun AppearanceStudioCard(
    appearance: AppearanceSettings,
    onSelectQuickTheme: (ThemeMode) -> Unit,
    onOpenStudio: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val paletteLabel = if (appearance.useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        "动态取色"
    } else {
        "${appearance.palette.label}色板"
    }

    DreaminaGlassCard(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(22.dp),
        onClick = onOpenStudio,
        contentPadding = PaddingValues(16.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                modifier = Modifier.weight(1f),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(CircleShape)
                        .background(
                            Brush.linearGradient(
                                colors = listOf(colors.ambientGlowPrimary, colors.ambientGlowSecondary),
                            ),
                        )
                        .border(1.5.dp, colors.glassHighlight, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Palette,
                        contentDescription = null,
                        modifier = Modifier.size(14.dp),
                        tint = Color.White,
                    )
                }
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "外观与壁纸工坊",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    Text(
                        text = "${appearance.themeMode.label} · $paletteLabel",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                DreaminaStatusBadge(
                    text = appearance.wallpaperPreset.label,
                    tone = BadgeTone.Brand,
                )
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                    contentDescription = "打开外观工坊",
                    modifier = Modifier.size(18.dp),
                    tint = colors.faint,
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                DreaminaSelectablePill(
                    selected = appearance.themeMode == ThemeMode.LIGHT,
                    label = ThemeMode.LIGHT.label,
                    onClick = { onSelectQuickTheme(ThemeMode.LIGHT) },
                    leadingContent = {
                        Icon(
                            imageVector = Icons.Outlined.LightMode,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                        )
                    },
                )
                DreaminaSelectablePill(
                    selected = appearance.themeMode == ThemeMode.DARK,
                    label = ThemeMode.DARK.label,
                    onClick = { onSelectQuickTheme(ThemeMode.DARK) },
                    leadingContent = {
                        Icon(
                            imageVector = Icons.Outlined.DarkMode,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                        )
                    },
                )
            }

            Text(
                text = "自定义工坊 →",
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                color = colors.brandInk,
            )
        }
    }
}

@Composable
private fun SettingsListRow(
    icon: ImageVector,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
    trailingBadge: (@Composable () -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 14.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            modifier = Modifier.weight(1f),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                modifier = Modifier.size(20.dp),
                tint = colors.brandInk,
            )
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            if (trailingBadge != null) {
                trailingBadge()
            }
            Icon(
                imageVector = Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                contentDescription = null,
                modifier = Modifier.size(18.dp),
                tint = colors.faint,
            )
        }
    }
}

@Composable
private fun AppUpdateSectionRow(
    versionName: String,
    versionCode: Int,
    updateState: UpdateDownloadState,
    availableUpdateRelease: AndroidReleaseInfo?,
    onOpenGlobalUpdateSheet: (() -> Unit)?,
    isCheckingGlobalUpdate: Boolean,
    globalUpToDateFeedback: String?,
    globalUpdateError: String?,
    onCheckUpdate: () -> Unit,
    onStartDownload: (AndroidReleaseInfo) -> Unit,
    onCancelDownload: () -> Unit,
    onDismissUpdate: () -> Unit,
    canInstallPackages: () -> Boolean,
    onOpenInstallSettings: () -> Unit,
    onInstallApk: (String) -> Result<Unit>,
) {
    val colors = DreaminaTheme.colors
    val isChecking = isCheckingGlobalUpdate || updateState is UpdateDownloadState.Checking
    val isBusy = isChecking ||
        updateState is UpdateDownloadState.Downloading ||
        updateState is UpdateDownloadState.Verifying

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(enabled = !isBusy, onClick = onCheckUpdate)
            .padding(horizontal = 16.dp, vertical = 14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                modifier = Modifier.weight(1f),
            ) {
                Icon(
                    imageVector = Icons.Outlined.SystemUpdate,
                    contentDescription = null,
                    modifier = Modifier.size(20.dp),
                    tint = colors.brandInk,
                )
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            text = "应用版本与更新",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                        )
                        if (availableUpdateRelease != null) {
                            DreaminaStatusBadge(
                                text = "发现新版 v${availableUpdateRelease.versionName}",
                                tone = BadgeTone.Brand,
                            )
                        }
                    }
                    Text(
                        text = "v$versionName (Build $versionCode)",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
            }

            DreaminaSecondaryButton(
                text = when {
                    isChecking -> "检查中…"
                    availableUpdateRelease != null && onOpenGlobalUpdateSheet != null -> "立即升级"
                    else -> "检查更新"
                },
                onClick = onCheckUpdate,
                loading = isChecking,
                enabled = !isBusy,
            )
        }

        if (globalUpToDateFeedback != null && updateState !is UpdateDownloadState.UpToDate) {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.successSoft,
                border = BorderStroke(1.dp, colors.successLine),
            ) {
                Row(
                    modifier = Modifier.padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.CheckCircle,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                        tint = colors.success,
                    )
                    Text(
                        text = globalUpToDateFeedback,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.success,
                    )
                }
            }
        }

        if (globalUpdateError != null && availableUpdateRelease == null && updateState !is UpdateDownloadState.Error) {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.dangerSoft,
                border = BorderStroke(1.dp, colors.dangerLine),
            ) {
                Text(
                    text = globalUpdateError,
                    modifier = Modifier.padding(12.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.dangerInk,
                )
            }
        }

        UpdateStatusPanel(
            updateState = updateState,
            onStartDownload = onStartDownload,
            onCancelDownload = onCancelDownload,
            onDismissUpdate = onDismissUpdate,
            canInstallPackages = canInstallPackages,
            onOpenInstallSettings = onOpenInstallSettings,
            onInstallApk = onInstallApk,
        )
    }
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

        is UpdateDownloadState.UpToDate -> {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.successSoft,
                border = BorderStroke(1.dp, colors.successLine),
            ) {
                Row(
                    modifier = Modifier.padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.CheckCircle,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                        tint = colors.success,
                    )
                    Text(
                        text = "当前已是最新版本（v${updateState.currentVersionName}）",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.success,
                    )
                }
            }
        }

        is UpdateDownloadState.Available -> {
            val release = updateState.release
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.brandSoft,
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Column(modifier = Modifier.padding(12.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "发现新版本 v${release.versionName} (Build ${release.versionCode})",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.brandInk,
                        )
                        if (updateState.mustUpdate) {
                            DreaminaStatusBadge(text = "建议更新", tone = BadgeTone.Warm)
                        }
                    }
                    if (release.releaseNotes.isNotBlank()) {
                        Spacer(modifier = Modifier.height(6.dp))
                        Text(
                            text = release.releaseNotes,
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.ink,
                        )
                    }
                    if (release.fileSize > 0L) {
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(
                            text = "安装包大小：${ProfileFormatters.formatBytes(release.fileSize)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        DreaminaPrimaryButton(
                            text = "下载并安装",
                            onClick = { onStartDownload(release) },
                            modifier = Modifier.weight(1f),
                        )
                        DreaminaSecondaryButton(
                            text = "稍后",
                            onClick = onDismissUpdate,
                        )
                    }
                }
            }
        }

        is UpdateDownloadState.Downloading -> {
            Spacer(modifier = Modifier.height(12.dp))
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = updateState.message,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.ink,
                    )
                    Text(
                        text = if (updateState.percent >= 0) {
                            "${updateState.percent}%"
                        } else {
                            ProfileFormatters.formatBytes(updateState.downloadedBytes)
                        },
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.brandInk,
                    )
                }
                if (updateState.percent >= 0) {
                    LinearProgressIndicator(
                        progress = { updateState.percent / 100f },
                        modifier = Modifier.fillMaxWidth(),
                        color = colors.brand,
                        trackColor = colors.surfaceSoft,
                    )
                } else {
                    LinearProgressIndicator(
                        modifier = Modifier.fillMaxWidth(),
                        color = colors.brand,
                        trackColor = colors.surfaceSoft,
                    )
                }
                DreaminaSecondaryButton(
                    text = "取消下载",
                    onClick = onCancelDownload,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }

        is UpdateDownloadState.Verifying -> {
            Spacer(modifier = Modifier.height(12.dp))
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = updateState.message,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.brandInk,
                )
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth(),
                    color = colors.brand,
                    trackColor = colors.surfaceSoft,
                )
            }
        }

        is UpdateDownloadState.Ready -> {
            val needsInstallPermission = !canInstallPackages()
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.successSoft,
                border = BorderStroke(1.dp, colors.successLine),
            ) {
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = "安装包校验通过（${ProfileFormatters.formatBytes(updateState.totalBytes)}）",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.success,
                    )
                    if (needsInstallPermission) {
                        Text(
                            text = "首次应用内安装需授予「允许安装未知应用」权限",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.warmInk,
                        )
                        DreaminaPrimaryButton(
                            text = "前往授权并安装",
                            onClick = onOpenInstallSettings,
                            modifier = Modifier.fillMaxWidth(),
                        )
                    } else {
                        DreaminaPrimaryButton(
                            text = "立即安装",
                            onClick = { onInstallApk(updateState.apkFilePath) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                }
            }
        }

        is UpdateDownloadState.PermissionRequired -> {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.warmSoft,
                border = BorderStroke(1.dp, colors.warmLine),
            ) {
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = "安装包校验通过（${ProfileFormatters.formatBytes(updateState.totalBytes)}）",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.warmInk,
                    )
                    Text(
                        text = "首次应用内安装需授予「允许安装未知应用」权限",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.warmInk,
                    )
                    DreaminaPrimaryButton(
                        text = "前往开启安装权限",
                        onClick = onOpenInstallSettings,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }
        }

        UpdateDownloadState.Cancelled -> {
            Spacer(modifier = Modifier.height(12.dp))
            Text(
                text = "已取消更新下载",
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
            )
        }

        is UpdateDownloadState.Error -> {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.dangerSoft,
                border = BorderStroke(1.dp, colors.dangerLine),
            ) {
                Text(
                    text = updateState.message,
                    modifier = Modifier.padding(12.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.dangerInk,
                )
            }
        }
    }
}

package xyz.dreaminastudio.feature.profile

import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Logout
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.outlined.AdminPanelSettings
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.CameraAlt
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.Dns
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
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.studioEntrance
import xyz.dreaminastudio.core.designsystem.studioPulse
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
        Column(modifier = Modifier.fillMaxSize()) {
            ProfileTopBar(
                isRefreshing = uiState.isRefreshing,
                unreadCount = uiState.unreadCount,
                onRefresh = viewModel::refreshAll,
                onNotifications = { activeSheet = ProfileSheet.NOTIFICATIONS },
            )
            Column(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .studioEntrance(35)
                    .padding(horizontal = 20.dp)
                    .padding(top = 8.dp, bottom = 20.dp + dockBottomPadding),
            ) {
                ProfileIdentity(
                    user = activeUser,
                    offlineDegraded = offlineDegraded,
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
                )
                Spacer(Modifier.height(16.dp))
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .studioEntrance(85)
                        .clip(MaterialTheme.shapes.medium)
                        .background(colors.surface),
                ) {
                    CreditBalanceRow(
                        balance = effectiveBalance,
                        firstRechargeAvailable = uiState.billing?.firstRechargeAvailable == true ||
                            uiState.billing?.firstTrialCheckoutAvailable == true,
                        onClick = { activeSheet = ProfileSheet.CREDITS },
                    )
                    HorizontalDivider(modifier = Modifier.padding(horizontal = 16.dp), color = colors.lineSoft)
                    Row(modifier = Modifier.fillMaxWidth()) {
                        CreatorShortcut(Icons.Outlined.Collections, "资产库", onOpenAssets, Modifier.weight(1f))
                        CreatorShortcut(Icons.Outlined.AutoAwesome, "找灵感", onOpenInspiration, Modifier.weight(1f))
                    }
                }

                val usage = uiState.usage
                if (usage != null) {
                    UsageStats(usage)
                } else if (uiState.isRefreshing) {
                    DreaminaShimmerBox(
                        modifier = Modifier.fillMaxWidth().padding(top = 16.dp).height(96.dp),
                        shape = RoundedCornerShape(8.dp),
                    )
                }

                ProfileSectionTitle("偏好设置")
                val palette = if (effectiveAppearance.useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    "系统取色"
                } else {
                    effectiveAppearance.palette.label
                }
                SettingsListRow(
                    icon = Icons.Outlined.Palette,
                    title = "外观与壁纸",
                    subtitle = "${themeMode.label} · $palette · ${effectiveAppearance.wallpaperPreset.label}",
                    onClick = { activeSheet = ProfileSheet.APPEARANCE_STUDIO },
                )
                SettingsListRow(
                    icon = Icons.Outlined.Tune,
                    title = "创作预设与通知",
                    subtitle = uiState.settings?.creationDefaults?.let { defaults ->
                        "${CreationEngine.taskLabel(defaults.taskType)} · ${defaults.ratio} · ${defaults.resolution.uppercase()}"
                    },
                    onClick = { activeSheet = ProfileSheet.CREATION_DEFAULTS },
                )

                ProfileSectionTitle("账号与安全")
                SettingsListRow(
                    icon = Icons.Outlined.ManageAccounts,
                    title = "昵称与密码",
                    onClick = { activeSheet = ProfileSheet.ACCOUNT_PASSWORD },
                )
                SettingsListRow(
                    icon = Icons.Outlined.VerifiedUser,
                    title = "两步验证",
                    status = if (activeUser.totpEnabled) "已开启" else "未开启",
                    onClick = { activeSheet = ProfileSheet.TWO_FACTOR },
                )
                SettingsListRow(
                    icon = Icons.Outlined.Devices,
                    title = "登录设备与会话",
                    onClick = { activeSheet = ProfileSheet.LOGIN_DEVICES },
                )

                ProfileSectionTitle("应用")
                SettingsListRow(
                    icon = Icons.Outlined.Dns,
                    title = "服务器配置",
                    subtitle = uiState.serverConfig.apiBaseUrl,
                    onClick = { activeSheet = ProfileSheet.SERVER_CONFIG },
                )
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
                if (activeUser.isAdmin) {
                    SettingsListRow(
                        icon = Icons.Outlined.AdminPanelSettings,
                        title = "Web 管理后台",
                        trailingIcon = Icons.AutoMirrored.Outlined.OpenInNew,
                        onClick = {
                            val adminUrl = "${uiState.serverConfig.serverUrl.trimEnd('/')}/#/admin"
                            openExternalUrl(context, adminUrl)
                        },
                    )
                }

                Spacer(Modifier.height(24.dp))
                DreaminaSecondaryButton(
                    text = "退出登录",
                    onClick = viewModel::logout,
                    modifier = Modifier.fillMaxWidth(),
                    containerColor = colors.surface,
                    contentColor = colors.dangerInk,
                    borderColor = colors.lineSoft,
                    leadingIcon = {
                        Icon(Icons.AutoMirrored.Outlined.Logout, contentDescription = null, modifier = Modifier.size(18.dp))
                    },
                )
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
            isRefreshing = uiState.isRefreshing,
            onRefresh = viewModel::refreshAll,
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
private fun ProfileTopBar(
    isRefreshing: Boolean,
    unreadCount: Int,
    onRefresh: () -> Unit,
    onNotifications: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = "个人中心",
            modifier = Modifier.weight(1f).semantics { heading() },
            style = MaterialTheme.typography.headlineMedium,
            color = colors.ink,
        )
        IconButton(onClick = onRefresh, enabled = !isRefreshing) {
            if (isRefreshing) {
                CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = colors.brand)
            } else {
                Icon(Icons.Outlined.Refresh, contentDescription = "刷新个人数据", tint = colors.muted)
            }
        }
        IconButton(onClick = onNotifications) {
            BadgedBox(
                badge = {
                    if (unreadCount > 0) {
                        Badge(containerColor = colors.brand, contentColor = colors.onBrand) {
                            Text(if (unreadCount > 99) "99+" else unreadCount.toString())
                        }
                    }
                },
            ) {
                Icon(Icons.Outlined.Notifications, contentDescription = "通知中心", tint = colors.ink)
            }
        }
    }
}

@Composable
private fun ProfileIdentity(
    user: PublicUser,
    offlineDegraded: Boolean,
    avatarFullUrl: String?,
    isUploadingAvatar: Boolean,
    avatarUploadPercent: Int,
    onPickAvatar: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Box(
            modifier = Modifier
                .size(64.dp)
                .tactilePress(enabled = !isUploadingAvatar)
                .clickable(enabled = !isUploadingAvatar, role = Role.Button, onClick = onPickAvatar),
        ) {
            Surface(modifier = Modifier.fillMaxSize(), shape = CircleShape, color = colors.brandSoft) {
                if (isUploadingAvatar) {
                    Column(
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = colors.brand)
                        if (avatarUploadPercent > 0) {
                            Text("$avatarUploadPercent%", style = MaterialTheme.typography.labelSmall, color = colors.brandInk)
                        }
                    }
                } else if (!avatarFullUrl.isNullOrBlank()) {
                    val request = remember(context, avatarFullUrl, user.avatarUpdatedAt) {
                        ImageRequest.Builder(context).data(avatarFullUrl).crossfade(true).build()
                    }
                    SubcomposeAsyncImage(
                        model = request,
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                        loading = { AvatarInitialFallback(name = user.name) },
                        error = { AvatarInitialFallback(name = user.name) },
                    )
                } else {
                    AvatarInitialFallback(name = user.name)
                }
            }
            if (!isUploadingAvatar) {
                Icon(
                    imageVector = Icons.Outlined.CameraAlt,
                    contentDescription = "更换头像",
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .size(24.dp)
                        .background(colors.ink, CircleShape)
                        .border(2.dp, colors.bg, CircleShape)
                        .padding(5.dp),
                    tint = colors.onInk,
                )
            }
        }
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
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
            Text(
                text = ProfileFormatters.roleLabel(user.role) + if (offlineDegraded) " · 离线缓存" else "",
                style = MaterialTheme.typography.labelMedium,
                color = if (offlineDegraded) colors.warmInk else colors.muted,
            )
        }
    }
}

@Composable
private fun CreditBalanceRow(balance: Int, firstRechargeAvailable: Boolean, onClick: () -> Unit) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text("可用积分", style = MaterialTheme.typography.bodySmall, color = colors.muted)
            Text(ProfileFormatters.formatCredits(balance), modifier = Modifier.studioPulse(balance), style = MaterialTheme.typography.titleLarge, color = colors.ink)
        }
        Column(horizontalAlignment = Alignment.End) {
            Text("充值与明细", style = MaterialTheme.typography.labelLarge, color = colors.brandInk)
            if (firstRechargeAvailable) {
                Text("首充优惠", style = MaterialTheme.typography.labelSmall, color = colors.warmInk)
            }
        }
        Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null, Modifier.size(18.dp), tint = colors.faint)
    }
}

@Composable
private fun CreatorShortcut(icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = modifier.clickable(role = Role.Button, onClick = onClick).heightIn(min = 52.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, Modifier.size(20.dp), tint = colors.muted)
        Text(label, style = MaterialTheme.typography.titleSmall, color = colors.ink)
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
private fun UsageStats(usage: AccountUsage) {
    val colors = DreaminaTheme.colors
    Column(modifier = Modifier.padding(top = 20.dp)) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            UsageMetricItem(
                label = "本月视频",
                value = ProfileFormatters.formatCredits(usage.month.videos),
                sublabel = "累计 ${ProfileFormatters.formatCredits(usage.total.videos)}",
                modifier = Modifier.weight(1f),
            )
            UsageMetricItem(
                label = "本月图片",
                value = ProfileFormatters.formatCredits(usage.month.images),
                sublabel = "累计 ${ProfileFormatters.formatCredits(usage.total.images)}",
                modifier = Modifier.weight(1f),
            )
            UsageMetricItem(
                label = "本月积分消耗",
                value = ProfileFormatters.formatCredits(usage.month.creditsSpent),
                sublabel = "累计 ${ProfileFormatters.formatCredits(usage.total.creditsSpent)}",
                modifier = Modifier.weight(1.2f),
            )
        }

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
            modifier = Modifier.fillMaxWidth().padding(top = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Icon(Icons.Outlined.Storage, null, Modifier.size(16.dp), tint = colors.muted)
            Text(
                text = "资产库 $usedText$limitText · $countText",
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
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
        modifier = modifier.semantics(mergeDescendants = true) {},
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
            style = MaterialTheme.typography.titleMedium,
            color = colors.ink,
        )
        Text(
            text = sublabel,
            style = MaterialTheme.typography.labelSmall,
            color = colors.muted,
            textAlign = TextAlign.Center,
        )
    }
}

@Composable
private fun ProfileSectionTitle(title: String) {
    val colors = DreaminaTheme.colors
    HorizontalDivider(modifier = Modifier.padding(top = 18.dp, bottom = 16.dp), color = colors.lineSoft)
    Text(
        text = title,
        modifier = Modifier.padding(bottom = 4.dp).semantics { heading() },
        style = MaterialTheme.typography.labelLarge,
        color = colors.muted,
    )
}

@Composable
private fun SettingsListRow(
    icon: ImageVector,
    title: String,
    onClick: () -> Unit,
    subtitle: String? = null,
    status: String? = null,
    trailingIcon: ImageVector = Icons.AutoMirrored.Rounded.KeyboardArrowRight,
    enabled: Boolean = true,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .heightIn(min = 52.dp)
            .padding(vertical = 10.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, Modifier.size(20.dp), tint = colors.muted)
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(text = title, style = MaterialTheme.typography.titleSmall, color = colors.ink)
            if (!subtitle.isNullOrBlank()) {
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        if (status != null) {
            Text(status, style = MaterialTheme.typography.bodySmall, color = colors.muted)
        }
        if (enabled) {
            Icon(trailingIcon, null, Modifier.size(18.dp), tint = colors.faint)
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

    Column(modifier = Modifier.fillMaxWidth()) {
        SettingsListRow(
            icon = Icons.Outlined.SystemUpdate,
            title = when {
                isChecking -> "正在检查更新…"
                availableUpdateRelease != null && onOpenGlobalUpdateSheet != null -> "升级至 v${availableUpdateRelease.versionName}"
                availableUpdateRelease != null -> "发现新版 v${availableUpdateRelease.versionName}"
                else -> "检查更新"
            },
            subtitle = "v$versionName (Build $versionCode)",
            enabled = !isBusy,
            onClick = onCheckUpdate,
        )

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
                            modifier = Modifier.weight(1f),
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
                        modifier = Modifier.weight(1f),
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

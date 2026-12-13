package xyz.dreaminastudio.app

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import xyz.dreaminastudio.core.designsystem.studioPage
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Campaign
import androidx.compose.material.icons.outlined.MovieCreation
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.util.Locale
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.DreaminaAmbientBackdrop
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingDock
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.DreaminaWorkspacePet
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.MediaKind
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.SiteBannerRecord
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.feature.assets.AssetsScreen
import xyz.dreaminastudio.feature.assets.AssetsViewModel
import xyz.dreaminastudio.feature.create.CreateScreen
import xyz.dreaminastudio.feature.create.CreateViewModel
import xyz.dreaminastudio.feature.director.DirectorScreen
import xyz.dreaminastudio.feature.director.DirectorViewModel
import xyz.dreaminastudio.feature.inspiration.InspirationScreen
import xyz.dreaminastudio.feature.inspiration.InspirationViewModel
import xyz.dreaminastudio.feature.profile.ProfileCenterScreen
import xyz.dreaminastudio.feature.profile.ProfileCenterViewModel
import xyz.dreaminastudio.feature.tasks.TasksScreen
import xyz.dreaminastudio.feature.tasks.TasksViewModel

private enum class MainTab(
    val label: String,
    val icon: ImageVector,
) {
    CREATE("创作", Icons.Outlined.AutoAwesome),
    TASKS("任务", Icons.Outlined.TaskAlt),
    DIRECTOR("AI 导演", Icons.Outlined.MovieCreation),
    PROFILE("我的", Icons.Outlined.Person),
}

private enum class ActiveModal {
    ASSETS,
    INSPIRATION,
}

@Composable
fun MainShellScreen(
    user: PublicUser,
    offlineDegraded: Boolean,
    appearance: AppearanceSettings,
    onSelectTheme: (ThemeMode) -> Unit,
    onUpdateAppearance: (AppearanceSettings) -> Unit,
    okHttpClient: OkHttpClient,
    activeBanner: SiteBannerRecord?,
    unreadCount: Int,
    onDismissBanner: suspend (String) -> Result<Unit>,
    pendingShareAction: PendingShareAction?,
    onConsumePendingShare: () -> Unit,
    createViewModel: CreateViewModel,
    tasksViewModel: TasksViewModel,
    directorViewModel: DirectorViewModel,
    assetsViewModel: AssetsViewModel,
    inspirationViewModel: InspirationViewModel,
    profileCenterViewModel: ProfileCenterViewModel,
    availableUpdateRelease: AndroidReleaseInfo? = null,
    onOpenGlobalUpdateSheet: (() -> Unit)? = null,
    onCheckGlobalUpdate: (() -> Unit)? = null,
    isCheckingGlobalUpdate: Boolean = false,
    globalUpToDateFeedback: String? = null,
    globalUpdateError: String? = null,
    modifier: Modifier = Modifier,
) {
    var selectedTab by rememberSaveable { mutableStateOf(MainTab.CREATE) }
    var activeModal by rememberSaveable { mutableStateOf<ActiveModal?>(null) }
    var renderedModal by remember { mutableStateOf(activeModal) }
    if (activeModal != null) {
        renderedModal = activeModal
    }

    val tasksUiState by tasksViewModel.uiState.collectAsStateWithLifecycle()
    val directorUiState by directorViewModel.uiState.collectAsStateWithLifecycle()
    val inFlightCount = tasksUiState.inFlightRuns.size
    val directorActive = directorUiState.isStreaming ||
        directorUiState.directorWorking ||
        directorUiState.isFollowing

    val colors = DreaminaTheme.colors
    val density = LocalDensity.current
    val imeVisible = WindowInsets.ime.getBottom(density) > 0
    val scope = rememberCoroutineScope()

    fun handleNotificationAction(actionPath: String?, entityId: String?) {
        val path = actionPath?.trim()?.lowercase(Locale.US)
        val cleanEntity = entityId?.trim()?.takeIf { it.isNotEmpty() }
        activeModal = null
        when {
            path == "#/credits" -> {
                selectedTab = MainTab.PROFILE
                profileCenterViewModel.refreshAll()
                profileCenterViewModel.showBanner("请在「积分与兑换」查看积分余额与明细")
            }
            path == "#/profile" -> {
                selectedTab = MainTab.PROFILE
            }
            path == "#/assets" -> {
                activeModal = ActiveModal.ASSETS
            }
            path == "#/inspiration" -> {
                activeModal = ActiveModal.INSPIRATION
            }
            path == "#/admin" -> {
                selectedTab = MainTab.PROFILE
            }
            cleanEntity != null -> {
                selectedTab = MainTab.TASKS
                tasksViewModel.openRunById(cleanEntity)
            }
            path == "#/create" -> {
                selectedTab = MainTab.CREATE
            }
            path == "#/tasks" -> {
                selectedTab = MainTab.TASKS
            }
            path == "#/director" -> {
                selectedTab = MainTab.DIRECTOR
            }
            else -> Unit
        }
    }

    LaunchedEffect(pendingShareAction) {
        when (val share = pendingShareAction) {
            is PendingShareAction.SharedText -> {
                inspirationViewModel.prefillSharedContent(share.text)
                activeModal = ActiveModal.INSPIRATION
                onConsumePendingShare()
            }
            is PendingShareAction.SharedMedia -> {
                activeModal = null
                selectedTab = MainTab.CREATE
                val createState = createViewModel.uiState.value
                val currentTask = createState.draft.taskType
                if (share.isVideo) {
                    if (currentTask != AgentTaskType.MULTIMODAL2VIDEO.raw) {
                        createViewModel.selectTaskType(AgentTaskType.MULTIMODAL2VIDEO.raw)
                    }
                } else if (currentTask == AgentTaskType.TEXT2VIDEO.raw ||
                    currentTask == AgentTaskType.TEXT2IMAGE.raw
                ) {
                    val nextTask = if (createState.mediaKind == MediaKind.IMAGE) {
                        AgentTaskType.IMAGE2IMAGE.raw
                    } else {
                        AgentTaskType.IMAGE2VIDEO.raw
                    }
                    createViewModel.selectTaskType(nextTask)
                }
                createViewModel.uploadUris(
                    uris = listOf(share.uri),
                    expectedKind = if (share.isVideo) "video" else "image",
                )
                onConsumePendingShare()
            }
            null -> Unit
        }
    }

    Box(modifier = modifier.fillMaxSize()) {
        // Bottom Layer: Ambient Frosted Studio Backdrop
        DreaminaAmbientBackdrop(
            appearance = appearance,
            modifier = Modifier.fillMaxSize(),
        )

        // Main Workspace Content Column
        Column(modifier = Modifier.fillMaxSize().navigationBarsPadding()) {
            AnimatedVisibility(
                visible = activeBanner != null,
                enter = fadeIn() + expandVertically(),
                exit = fadeOut() + shrinkVertically(),
            ) {
                activeBanner?.let { banner ->
                    SiteAnnouncementBanner(
                        banner = banner,
                        onAction = {
                            handleNotificationAction(banner.actionPath, banner.entityId)
                        },
                        onDismiss = {
                            scope.launch { onDismissBanner(banner.id) }
                        },
                    )
                }
            }

            CompositionLocalProvider(
                LocalFloatingDockPadding provides (if (imeVisible) 0.dp else 72.dp),
            ) {
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .studioPage(selectedTab.ordinal),
                ) {
                    val topInsetModifier = if (activeBanner == null) {
                        Modifier.statusBarsPadding()
                    } else {
                        Modifier
                    }

                    when (selectedTab) {
                        MainTab.CREATE -> CreateScreen(
                            viewModel = createViewModel,
                            onNavigateToTasks = { selectedTab = MainTab.TASKS },
                            onOpenAssets = { activeModal = ActiveModal.ASSETS },
                            modifier = topInsetModifier,
                        )
                        MainTab.TASKS -> TasksScreen(
                            viewModel = tasksViewModel,
                            okHttpClient = okHttpClient,
                            onRemix = { run ->
                                createViewModel.applyRemixFromRun(run)
                                selectedTab = MainTab.CREATE
                            },
                            onNavigateToCreate = { selectedTab = MainTab.CREATE },
                            onOpenDirectorConversation = { convId ->
                                directorViewModel.openConversation(convId)
                                selectedTab = MainTab.DIRECTOR
                            },
                        )
                        MainTab.DIRECTOR -> DirectorScreen(
                            viewModel = directorViewModel,
                            okHttpClient = okHttpClient,
                            onFillPrompt = { promptText ->
                                createViewModel.applyPromptText(promptText)
                                selectedTab = MainTab.CREATE
                            },
                            onOpenShotInCreate = { shot ->
                                createViewModel.applyDirectorShot(shot)
                                selectedTab = MainTab.CREATE
                            },
                            onOpenRun = { runId ->
                                selectedTab = MainTab.TASKS
                                tasksViewModel.openRunById(runId)
                            },
                            onOpenAssets = { activeModal = ActiveModal.ASSETS },
                            onOpenInspiration = { activeModal = ActiveModal.INSPIRATION },
                        )
                        MainTab.PROFILE -> ProfileCenterScreen(
                            user = user,
                            offlineDegraded = offlineDegraded,
                            themeMode = appearance.themeMode,
                            onSelectTheme = onSelectTheme,
                            onOpenAssets = { activeModal = ActiveModal.ASSETS },
                            onOpenInspiration = { activeModal = ActiveModal.INSPIRATION },
                            onNavigateNotificationAction = ::handleNotificationAction,
                            viewModel = profileCenterViewModel,
                            modifier = topInsetModifier,
                            appearance = appearance,
                            onUpdateAppearance = onUpdateAppearance,
                            availableUpdateRelease = availableUpdateRelease,
                            onOpenGlobalUpdateSheet = onOpenGlobalUpdateSheet,
                            onCheckGlobalUpdate = onCheckGlobalUpdate,
                            isCheckingGlobalUpdate = isCheckingGlobalUpdate,
                            globalUpToDateFeedback = globalUpToDateFeedback,
                            globalUpdateError = globalUpdateError,
                        )
                    }
                }
            }
        }

        // Reserve a slot in the dock so the companion never intercepts a primary action.
        val petBusy = inFlightCount > 0 || directorActive
        val petStatusHint = when {
            inFlightCount > 0 && directorActive -> "渲染 ${inFlightCount} · 导演工作中"
            inFlightCount > 0 -> "${inFlightCount} 个任务渲染中"
            directorActive -> "AI 导演工作中"
            else -> "轻触陪伴"
        }
        AnimatedVisibility(
            visible = !imeVisible && activeModal == null,
            enter = if (appearance.enableMotionEffects) fadeIn() + slideInVertically { it } else EnterTransition.None,
            exit = if (appearance.enableMotionEffects) fadeOut() + slideOutVertically { it } else ExitTransition.None,
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .background(colors.dockBg.copy(alpha = 0.98f))
                .navigationBarsPadding(),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center,
            ) {
                DreaminaFloatingDock(
                    items = MainTab.entries,
                    selected = selectedTab,
                    label = { it.label },
                    icon = { it.icon },
                    badgeCount = { tab ->
                        when (tab) {
                            MainTab.TASKS -> inFlightCount
                            MainTab.PROFILE -> unreadCount
                            else -> 0
                        }
                    },
                    showLiveDot = { tab ->
                        tab == MainTab.DIRECTOR && directorActive
                    },
                    onSelect = { tab ->
                        selectedTab = tab
                    },
                    modifier = Modifier.weight(1f, fill = false).widthIn(max = 520.dp).fillMaxWidth(),
                )
                if (appearance.showWorkspacePet) {
                    DreaminaWorkspacePet(isBusy = petBusy, statusHint = petStatusHint)
                }
            }
        }

        // Full-screen modal overlays for Asset Library and Inspiration
        AnimatedVisibility(
            visible = activeModal != null,
            enter = if (appearance.enableMotionEffects) fadeIn() + slideInVertically { it / 8 } else EnterTransition.None,
            exit = if (appearance.enableMotionEffects) fadeOut() + slideOutVertically { it / 8 } else ExitTransition.None,
        ) {
            BackHandler(enabled = activeModal != null) {
                activeModal = null
            }

            when (renderedModal) {
                ActiveModal.ASSETS -> AssetsScreen(
                    viewModel = assetsViewModel,
                    onUseInCreate = { asset ->
                        createViewModel.attachLibraryAsset(asset)
                        activeModal = null
                        selectedTab = MainTab.CREATE
                    },
                    onUseInDirector = { asset ->
                        directorViewModel.attachLibraryAsset(asset)
                        activeModal = null
                        selectedTab = MainTab.DIRECTOR
                    },
                    onBack = { activeModal = null },
                )

                ActiveModal.INSPIRATION -> InspirationScreen(
                    viewModel = inspirationViewModel,
                    onSendBriefToDirector = { briefText, assets ->
                        directorViewModel.startNewConversationWithBrief(briefText, assets)
                        activeModal = null
                        selectedTab = MainTab.DIRECTOR
                    },
                    onBack = { activeModal = null },
                    modifier = Modifier
                        .fillMaxSize()
                        .background(colors.bg)
                        .statusBarsPadding()
                        .navigationBarsPadding(),
                )

                null -> Unit
            }
        }
    }
}

@Composable
private fun SiteAnnouncementBanner(
    banner: SiteBannerRecord,
    onAction: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val customHexColor = remember(banner.bannerColor) {
        banner.bannerColor?.trim()?.takeIf { it.isNotEmpty() }?.let { hex ->
            runCatching { Color(android.graphics.Color.parseColor(hex)) }.getOrNull()
        }
    }

    val (containerColor, borderColor, accentColor) = when {
        customHexColor != null -> Triple(
            customHexColor.copy(alpha = if (colors.isDark) 0.24f else 0.14f),
            customHexColor.copy(alpha = if (colors.isDark) 0.55f else 0.42f),
            if (colors.isDark) colors.ink else colors.brandInk,
        )
        banner.severity.equals("warning", ignoreCase = true) ||
            banner.severity.equals("warn", ignoreCase = true) -> Triple(
            colors.warmSoft,
            colors.warmLine,
            colors.warmInk,
        )
        banner.severity.equals("error", ignoreCase = true) ||
            banner.severity.equals("danger", ignoreCase = true) -> Triple(
            colors.dangerSoft,
            colors.dangerLine,
            colors.dangerInk,
        )
        banner.severity.equals("success", ignoreCase = true) -> Triple(
            colors.successSoft,
            colors.successLine,
            colors.success,
        )
        else -> Triple(
            colors.brandSoft,
            colors.brandLine,
            colors.brandInk,
        )
    }

    val hasAction = !banner.actionPath.isNullOrBlank() || !banner.actionLabel.isNullOrBlank()

    Surface(
        color = containerColor,
        modifier = Modifier
            .fillMaxWidth()
            .statusBarsPadding()
            .padding(horizontal = 12.dp, vertical = 6.dp),
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, borderColor),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 12.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(
                imageVector = Icons.Outlined.Campaign,
                contentDescription = null,
                tint = customHexColor ?: accentColor,
                modifier = Modifier.size(18.dp),
            )

            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                if (banner.title.isNotBlank()) {
                    Text(
                        text = banner.title,
                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (banner.message.isNotBlank()) {
                    Text(
                        text = banner.message,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }

            if (hasAction) {
                Surface(
                    onClick = onAction,
                    modifier = Modifier.tactilePress(),
                    shape = CircleShape,
                    color = colors.surface,
                    border = BorderStroke(1.dp, borderColor),
                ) {
                    Text(
                        text = banner.actionLabel?.takeIf { it.isNotBlank() } ?: "查看",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = accentColor,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                    )
                }
            }

            IconButton(
                onClick = onDismiss,
                modifier = Modifier.size(32.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "关闭公告",
                    tint = colors.muted,
                    modifier = Modifier.size(16.dp),
                )
            }
        }
    }
}

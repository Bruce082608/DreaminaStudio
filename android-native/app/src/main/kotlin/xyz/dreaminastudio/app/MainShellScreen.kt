package xyz.dreaminastudio.app

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.util.Locale
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.DreaminaAmbientBackdrop
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioShell
import xyz.dreaminastudio.core.designsystem.StudioDrawerHost
import xyz.dreaminastudio.core.designsystem.StudioFloatingTabBar
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioPushHost
import xyz.dreaminastudio.core.designsystem.StudioShell
import xyz.dreaminastudio.core.designsystem.StudioTab
import xyz.dreaminastudio.core.designsystem.StudioTabBar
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
import xyz.dreaminastudio.feature.director.ConversationActions
import xyz.dreaminastudio.feature.director.ConversationSearchPage
import xyz.dreaminastudio.feature.director.DirectorScreen
import xyz.dreaminastudio.feature.director.DirectorViewModel
import xyz.dreaminastudio.feature.inspiration.InspirationScreen
import xyz.dreaminastudio.feature.inspiration.InspirationViewModel
import xyz.dreaminastudio.feature.profile.AccountSheet
import xyz.dreaminastudio.feature.profile.AccountSheetHost
import xyz.dreaminastudio.feature.profile.ProfileCenterScreen
import xyz.dreaminastudio.feature.profile.ProfileCenterViewModel
import xyz.dreaminastudio.feature.profile.ProfileFormatters
import xyz.dreaminastudio.feature.tasks.TasksScreen
import xyz.dreaminastudio.feature.tasks.TasksViewModel

private enum class MainTab(val label: String, val icon: ImageVector, val selectedIcon: ImageVector) {
    CREATE("创作", StudioIcons.Palette, StudioIcons.CreateFilled),
    TASKS("任务", StudioIcons.Tabs, StudioIcons.TasksFilled),
    DIRECTOR("AI 导演", StudioIcons.MovieCreation, StudioIcons.DirectorFilled),
    ASSETS("资产库", StudioIcons.Image, StudioIcons.AssetsFilled),
}

/** Pages that slide over the tabs and the side menu. */
private enum class PushedPage { SETTINGS, INSPIRATION, SEARCH }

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
    var drawerOpen by rememberSaveable { mutableStateOf(false) }
    var pushed by rememberSaveable { mutableStateOf<PushedPage?>(null) }
    var accountSheet by rememberSaveable { mutableStateOf<AccountSheet?>(null) }

    val tasksUiState by tasksViewModel.uiState.collectAsStateWithLifecycle()
    val directorUiState by directorViewModel.uiState.collectAsStateWithLifecycle()
    val profileUiState by profileCenterViewModel.uiState.collectAsStateWithLifecycle()
    val inFlightCount = tasksUiState.inFlightRuns.size
    val directorActive = directorUiState.isStreaming ||
        directorUiState.directorWorking ||
        directorUiState.isFollowing

    val motion = DreaminaTheme.motion
    val focus = LocalFocusManager.current
    val scope = rememberCoroutineScope()
    val tabStates = rememberSaveableStateHolder()

    LaunchedEffect(user) { profileCenterViewModel.syncExternalUser(user) }
    LaunchedEffect(drawerOpen) {
        if (drawerOpen) {
            focus.clearFocus()
            directorViewModel.refreshConversations()
        }
    }

    fun closeEverything() {
        pushed = null
        drawerOpen = false
        accountSheet = null
    }

    fun show(tab: MainTab) {
        closeEverything()
        selectedTab = tab
    }

    fun handleNotificationAction(actionPath: String?, entityId: String?) {
        val path = actionPath?.trim()?.lowercase(Locale.US)
        val cleanEntity = entityId?.trim()?.takeIf { it.isNotEmpty() }
        when {
            path == "#/credits" -> {
                closeEverything()
                profileCenterViewModel.refreshAll()
                accountSheet = AccountSheet.CREDITS
            }
            path == "#/profile" || path == "#/admin" -> {
                closeEverything()
                pushed = PushedPage.SETTINGS
            }
            path == "#/assets" -> show(MainTab.ASSETS)
            path == "#/inspiration" -> {
                closeEverything()
                pushed = PushedPage.INSPIRATION
            }
            cleanEntity != null -> {
                show(MainTab.TASKS)
                tasksViewModel.openRunById(cleanEntity)
            }
            path == "#/create" -> show(MainTab.CREATE)
            path == "#/tasks" -> show(MainTab.TASKS)
            path == "#/director" -> show(MainTab.DIRECTOR)
            else -> closeEverything()
        }
    }

    LaunchedEffect(pendingShareAction) {
        when (val share = pendingShareAction) {
            is PendingShareAction.SharedText -> {
                inspirationViewModel.prefillSharedContent(share.text)
                pushed = PushedPage.INSPIRATION
                onConsumePendingShare()
            }
            is PendingShareAction.SharedMedia -> {
                closeEverything()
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

    val conversationActions = ConversationActions(
        open = { id ->
            directorViewModel.openConversation(id)
            show(MainTab.DIRECTOR)
        },
        togglePin = directorViewModel::togglePinConversation,
        rename = directorViewModel::renameConversation,
        delete = directorViewModel::deleteConversation,
    )
    val startConversation = {
        directorViewModel.requestNewConversation()
        show(MainTab.DIRECTOR)
    }
    val hasUnread = unreadCount > 0
    val shell = remember(hasUnread) { StudioShell(openDrawer = { drawerOpen = true }, menuDot = hasUnread) }

    StudioPushHost(
        page = pushed,
        onBack = { pushed = null },
        modifier = modifier,
        under = {
            StudioDrawerHost(
                open = drawerOpen,
                onOpenChange = { drawerOpen = it },
                gesturesEnabled = pushed == null,
                drawer = {
                    StudioDrawerContent(
                        credits = ProfileFormatters.formatCredits(
                            profileUiState.billing?.balance ?: profileUiState.user.creditBalance,
                        ),
                        unreadCount = unreadCount,
                        conversations = directorUiState.conversations,
                        activeConversationId = if (selectedTab == MainTab.DIRECTOR) directorUiState.conversationId else "",
                        isLoading = directorUiState.isLoadingConversations,
                        actions = conversationActions,
                        onNewConversation = startConversation,
                        onOpenCredits = { accountSheet = AccountSheet.CREDITS },
                        onOpenNotifications = { accountSheet = AccountSheet.NOTIFICATIONS },
                        onOpenInspiration = { pushed = PushedPage.INSPIRATION },
                        onOpenSettings = { pushed = PushedPage.SETTINGS },
                        onOpenSearch = { pushed = PushedPage.SEARCH },
                    )
                },
            ) {
                DreaminaAmbientBackdrop(appearance = appearance, modifier = Modifier.fillMaxSize())
                Column(Modifier.fillMaxSize()) {
                    var lastBanner by remember { mutableStateOf(activeBanner) }
                    if (activeBanner != null) lastBanner = activeBanner
                    AnimatedVisibility(visible = activeBanner != null, enter = motion.unfold, exit = motion.fold) {
                        lastBanner?.let { banner ->
                            SiteAnnouncementBanner(
                                banner = banner,
                                onAction = { handleNotificationAction(banner.actionPath, banner.entityId) },
                                onDismiss = { scope.launch { onDismissBanner(banner.id) } },
                            )
                        }
                    }
                    Box(
                        Modifier
                            .weight(1f)
                            .fillMaxWidth()
                            .then(if (activeBanner != null) Modifier.consumeWindowInsets(WindowInsets.statusBars) else Modifier),
                    ) {
                        CompositionLocalProvider(LocalStudioShell provides shell) {
                            AnimatedContent(
                                targetState = selectedTab,
                                modifier = Modifier.fillMaxSize(),
                                transitionSpec = { motion.sideways(targetState.ordinal > initialState.ordinal) },
                                label = "tab",
                            ) { tab ->
                                tabStates.SaveableStateProvider(tab.name) {
                                    when (tab) {
                                        MainTab.CREATE -> CreateScreen(
                                            viewModel = createViewModel,
                                            userName = user.name,
                                            onNavigateToTasks = { show(MainTab.TASKS) },
                                            onOpenAssets = { show(MainTab.ASSETS) },
                                            onOpenInspiration = { pushed = PushedPage.INSPIRATION },
                                        )
                                        MainTab.TASKS -> TasksScreen(
                                            viewModel = tasksViewModel,
                                            okHttpClient = okHttpClient,
                                            onRemix = { run ->
                                                createViewModel.applyRemixFromRun(run)
                                                show(MainTab.CREATE)
                                            },
                                            onNavigateToCreate = { show(MainTab.CREATE) },
                                            onOpenDirectorConversation = { convId ->
                                                directorViewModel.openConversation(convId)
                                                show(MainTab.DIRECTOR)
                                            },
                                        )
                                        MainTab.DIRECTOR -> DirectorScreen(
                                            viewModel = directorViewModel,
                                            okHttpClient = okHttpClient,
                                            onFillPrompt = { promptText ->
                                                createViewModel.applyPromptText(promptText)
                                                show(MainTab.CREATE)
                                            },
                                            onOpenShotInCreate = { shot ->
                                                createViewModel.applyDirectorShot(shot)
                                                show(MainTab.CREATE)
                                            },
                                            onOpenRun = { runId ->
                                                show(MainTab.TASKS)
                                                tasksViewModel.openRunById(runId)
                                            },
                                            onOpenAssets = { show(MainTab.ASSETS) },
                                            onOpenInspiration = { pushed = PushedPage.INSPIRATION },
                                        )
                                        MainTab.ASSETS -> AssetsScreen(
                                            viewModel = assetsViewModel,
                                            onUseInCreate = { asset ->
                                                createViewModel.attachLibraryAsset(asset)
                                                show(MainTab.CREATE)
                                            },
                                            onUseInDirector = { asset ->
                                                directorViewModel.attachLibraryAsset(asset)
                                                show(MainTab.DIRECTOR)
                                            },
                                        )
                                    }
                                }
                            }
                            StudioFloatingTabBar {
                                StudioTabBar(
                                    tabs = MainTab.entries.map { tab ->
                                        StudioTab(
                                            label = tab.label,
                                            icon = tab.icon,
                                            selectedIcon = tab.selectedIcon,
                                            dot = tab == MainTab.DIRECTOR && directorActive,
                                            badge = if (tab == MainTab.TASKS) inFlightCount else 0,
                                        )
                                    },
                                    selected = selectedTab.ordinal,
                                    onSelect = { selectedTab = MainTab.entries[it] },
                                )
                            }
                        }
                    }
                }
            }
        },
    ) { page ->
        Box(Modifier.fillMaxSize()) {
            DreaminaAmbientBackdrop(appearance = appearance, modifier = Modifier.fillMaxSize())
            when (page) {
                PushedPage.SETTINGS -> ProfileCenterScreen(
                    offlineDegraded = offlineDegraded,
                    themeMode = appearance.themeMode,
                    onSelectTheme = onSelectTheme,
                    onOpenAccountSheet = { accountSheet = it },
                    onBack = { pushed = null },
                    viewModel = profileCenterViewModel,
                    appearance = appearance,
                    onUpdateAppearance = onUpdateAppearance,
                    availableUpdateRelease = availableUpdateRelease,
                    onOpenGlobalUpdateSheet = onOpenGlobalUpdateSheet,
                    onCheckGlobalUpdate = onCheckGlobalUpdate,
                    isCheckingGlobalUpdate = isCheckingGlobalUpdate,
                    globalUpToDateFeedback = globalUpToDateFeedback,
                    globalUpdateError = globalUpdateError,
                )

                PushedPage.INSPIRATION -> InspirationScreen(
                    viewModel = inspirationViewModel,
                    onSendBriefToDirector = { briefText, assets ->
                        directorViewModel.startNewConversationWithBrief(briefText, assets)
                        show(MainTab.DIRECTOR)
                    },
                    onBack = { pushed = null },
                )

                PushedPage.SEARCH -> ConversationSearchPage(
                    conversations = directorUiState.conversations,
                    activeConversationId = directorUiState.conversationId,
                    isLoading = directorUiState.isLoadingConversations,
                    actions = conversationActions,
                    onNewConversation = startConversation,
                    onBack = { pushed = null },
                )
            }
        }
    }

    AccountSheetHost(
        sheet = accountSheet,
        viewModel = profileCenterViewModel,
        onNavigateNotificationAction = ::handleNotificationAction,
        onDismiss = { accountSheet = null },
    )
}

@Composable
private fun SiteAnnouncementBanner(
    banner: SiteBannerRecord,
    onAction: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val custom = remember(banner.bannerColor) {
        banner.bannerColor?.trim()?.takeIf { it.isNotEmpty() }?.let { hex ->
            runCatching { Color(android.graphics.Color.parseColor(hex)) }.getOrNull()
        }
    }
    val accent = custom ?: when (banner.severity.lowercase(Locale.US)) {
        "warning", "warn" -> colors.warmInk
        "error", "danger" -> colors.dangerInk
        else -> colors.muted
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(if (colors.overWallpaper) Color.Transparent else colors.bg)
            .statusBarsPadding()
            .padding(start = 12.dp, end = 12.dp, top = 10.dp)
            .background(colors.card, MaterialTheme.shapes.medium)
            .padding(start = 14.dp, end = 4.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(StudioIcons.Campaign, contentDescription = null, modifier = Modifier.size(18.dp), tint = accent)
        Column(
            Modifier.weight(1f).padding(start = 12.dp, top = 4.dp, bottom = 4.dp),
            verticalArrangement = Arrangement.spacedBy(1.dp),
        ) {
            if (banner.title.isNotBlank()) {
                Text(
                    banner.title, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                    color = colors.ink, maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
            }
            if (banner.message.isNotBlank()) {
                Text(
                    banner.message, style = MaterialTheme.typography.bodySmall,
                    color = colors.muted, maxLines = 2, overflow = TextOverflow.Ellipsis,
                )
            }
        }
        if (!banner.actionPath.isNullOrBlank() || !banner.actionLabel.isNullOrBlank()) {
            Text(
                text = banner.actionLabel?.takeIf { it.isNotBlank() } ?: "查看",
                modifier = Modifier.clip(CircleShape).clickable(onClick = onAction).padding(horizontal = 10.dp, vertical = 10.dp),
                style = MaterialTheme.typography.bodyMedium,
                color = colors.brandInk,
            )
        }
        Box(
            Modifier.size(40.dp).clip(CircleShape).clickable(onClick = onDismiss).semantics { contentDescription = "关闭公告" },
            contentAlignment = Alignment.Center,
        ) { Icon(StudioIcons.Close, contentDescription = null, modifier = Modifier.size(16.dp), tint = colors.muted) }
    }
}

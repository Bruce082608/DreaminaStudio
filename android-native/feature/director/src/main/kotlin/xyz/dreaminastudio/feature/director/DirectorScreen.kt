package xyz.dreaminastudio.feature.director

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.HelpOutline
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.outlined.AddComment
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.outlined.Explore
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.MovieCreation
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.CheckCircleOutline
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material.icons.rounded.Menu
import androidx.compose.material.icons.rounded.NotificationsNone
import androidx.compose.material.icons.rounded.Payments
import androidx.compose.material.icons.rounded.Psychology
import androidx.compose.material.icons.rounded.Schedule
import androidx.compose.material.icons.rounded.StopCircle
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaAmbientBackdrop
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaProgressiveBottomVeil
import xyz.dreaminastudio.core.designsystem.DreaminaProgressiveTopBar
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
import xyz.dreaminastudio.core.designsystem.DreaminaShotTemplates
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.ShotTemplateItem
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.DirectorClarificationQuestion
import xyz.dreaminastudio.core.model.DirectorMessagePart
import xyz.dreaminastudio.core.model.DirectorMessageTextParser
import xyz.dreaminastudio.core.model.DirectorToolLabels
import xyz.dreaminastudio.core.model.DirectorUiMessage
import xyz.dreaminastudio.core.model.DirectorVideoMode
import xyz.dreaminastudio.core.model.ParsedProgressNotice
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.StudioActionView
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.network.DreaminaJson

@Composable
fun DirectorScreen(
    viewModel: DirectorViewModel,
    okHttpClient: OkHttpClient,
    onFillPrompt: (String) -> Unit,
    onOpenShotInCreate: (StudioPlanShot) -> Unit,
    onOpenRun: (String) -> Unit,
    modifier: Modifier = Modifier,
    onOpenAssets: (() -> Unit)? = null,
    onOpenInspiration: (() -> Unit)? = null,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val serverConfig by viewModel.serverConfig.collectAsStateWithLifecycle()
    val colors = DreaminaTheme.colors
    val scope = rememberCoroutineScope()
    val density = LocalDensity.current

    val drawerState = rememberDrawerState(DrawerValue.Closed)
    var showConversationsSheet by remember { mutableStateOf(false) }
    var showContextSheet by remember { mutableStateOf(false) }
    var previewImageUrl by remember { mutableStateOf<String?>(null) }

    val isFullscreenOverlayOpen = previewImageUrl != null ||
        showContextSheet ||
        uiState.editingShot != null ||
        uiState.takesSheet != null ||
        showConversationsSheet

    LaunchedEffect(drawerState.isOpen) {
        if (drawerState.isOpen) {
            viewModel.refreshConversations()
        }
    }

    BackHandler(enabled = drawerState.isOpen) {
        scope.launch { drawerState.close() }
    }

    LaunchedEffect(uiState.bannerMessage) {
        if (uiState.bannerMessage != null) {
            delay(3200L)
            viewModel.clearBanner()
        }
    }

    val listState = rememberLazyListState()
    val isNearBottom by remember {
        derivedStateOf {
            val info = listState.layoutInfo
            val lastVisible = info.visibleItemsInfo.lastOrNull()?.index ?: 0
            info.totalItemsCount <= 2 || lastVisible >= info.totalItemsCount - 2
        }
    }

    val lastMsgSignature = remember(uiState.messages, uiState.isStreaming, uiState.directorWorking) {
        val last = uiState.messages.lastOrNull()
        val lastLen = last?.parts?.sumOf { part ->
            when (part) {
                is DirectorMessagePart.Text -> part.text.length
                is DirectorMessagePart.Reasoning -> part.text.length
                is DirectorMessagePart.ToolCall -> part.state.length + (part.output?.toString()?.length ?: 0)
            }
        } ?: 0
        "${uiState.messages.size}:$lastLen:${uiState.isStreaming}:${uiState.directorWorking}"
    }

    LaunchedEffect(lastMsgSignature) {
        if (uiState.messages.isNotEmpty() && isNearBottom) {
            listState.animateScrollToItem((listState.layoutInfo.totalItemsCount - 1).coerceAtLeast(0))
        }
    }

    val pinnedPlanView = uiState.pinnedPlanActionId?.let { uiState.actionViews[it] }
        ?.takeIf { it.kind == "generation_plan" }

    var topChromeHeightPx by remember { mutableIntStateOf(0) }
    var bottomOverlayHeightPx by remember { mutableIntStateOf(0) }
    val topChromeHeightDp = with(density) { topChromeHeightPx.toDp() }
    val bottomOverlayHeightDp = with(density) { bottomOverlayHeightPx.toDp() }

    ModalNavigationDrawer(
        drawerState = drawerState,
        gesturesEnabled = !isFullscreenOverlayOpen,
        scrimColor = colors.scrimDark,
        drawerContent = {
            ModalDrawerSheet(
                drawerShape = RoundedCornerShape(topEnd = 26.dp, bottomEnd = 26.dp),
                drawerContainerColor = colors.glassSurfaceStrong,
                drawerContentColor = colors.ink,
                windowInsets = WindowInsets(0, 0, 0, 0),
                modifier = Modifier
                    .widthIn(max = 336.dp)
                    .fillMaxWidth(0.86f),
            ) {
                ConversationsDrawerContent(
                    conversations = uiState.conversations,
                    activeConversationId = uiState.conversationId,
                    isLoading = uiState.isLoadingConversations,
                    onSelect = viewModel::openConversation,
                    onNewConversation = viewModel::newConversation,
                    onTogglePin = viewModel::togglePinConversation,
                    onRename = viewModel::renameConversation,
                    onDelete = viewModel::deleteConversation,
                    onAfterAction = {
                        scope.launch { drawerState.close() }
                    },
                    modifier = Modifier
                        .fillMaxSize()
                        .statusBarsPadding()
                        .navigationBarsPadding()
                        .padding(bottom = LocalFloatingDockPadding.current)
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                )
            }
        },
    ) {
        Box(modifier = modifier.fillMaxSize()) {
            // Ambient Studio Backdrop
            DreaminaAmbientBackdrop(
                appearance = DreaminaTheme.appearance,
                modifier = Modifier.fillMaxSize(),
            )

            // Main Content Layer (scrolls cleanly beneath progressive top & bottom chrome)
            when {
                uiState.isLoadingConversation && uiState.messages.isEmpty() -> {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(top = topChromeHeightDp, bottom = bottomOverlayHeightDp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(24.dp),
                                strokeWidth = 2.4.dp,
                                color = colors.brand,
                            )
                            Text(
                                text = "正在加载对话…",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                        }
                    }
                }

                uiState.messages.isEmpty() -> {
                    DirectorWelcomeState(
                        topClearance = topChromeHeightDp + 10.dp,
                        bottomClearance = bottomOverlayHeightDp + 12.dp,
                        onSelectStarter = { text, mode ->
                            viewModel.applyStarter(text, mode)
                        },
                        onQuickSend = { text ->
                            viewModel.sendMessage(overrideText = text)
                        },
                    )
                }

                else -> {
                    LazyColumn(
                        state = listState,
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(
                            start = 14.dp,
                            end = 14.dp,
                            top = topChromeHeightDp + 12.dp,
                            bottom = bottomOverlayHeightDp + 14.dp,
                        ),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        items(
                            items = uiState.messages,
                            key = { it.id },
                        ) { message ->
                            DirectorMessageItem(
                                message = message,
                                serverConfig = serverConfig,
                                actionViews = uiState.actionViews,
                                busyActionIds = uiState.busyActionIds,
                                actionErrors = uiState.actionErrors,
                                onFillPrompt = onFillPrompt,
                                onOpenShotInCreate = onOpenShotInCreate,
                                onOpenRun = onOpenRun,
                                onApproveAction = viewModel::approveAction,
                                onDismissAction = viewModel::dismissAction,
                                onToggleAutopilot = viewModel::toggleAutopilot,
                                onEditShot = viewModel::openShotEditor,
                                onOpenTakes = viewModel::openShotTakes,
                                onPreviewImage = { previewImageUrl = it },
                            )
                        }

                        if (uiState.isStreaming && shouldShowTypingIndicator(uiState.messages)) {
                            item(key = "streaming-typing") {
                                DirectorTypingIndicator(label = "AI 导演正在构思…")
                            }
                        }

                        if (uiState.directorWorking && !uiState.isStreaming) {
                            item(key = "director-working") {
                                DirectorTypingIndicator(label = "AI 导演正在根据生成结果处理…")
                            }
                        }

                        if (!uiState.errorMessage.isNullOrBlank()) {
                            item(key = "stream-error") {
                                DirectorErrorCard(
                                    message = uiState.errorMessage!!,
                                    onDismiss = viewModel::clearError,
                                )
                            }
                        }
                    }
                }
            }

            // Scroll to bottom floating pill
            AnimatedVisibility(
                visible = uiState.messages.isNotEmpty() && !isNearBottom,
                enter = fadeIn() + slideInVertically { it / 2 },
                exit = fadeOut() + slideOutVertically { it / 2 },
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(end = 16.dp, bottom = bottomOverlayHeightDp + 8.dp),
            ) {
                Surface(
                    onClick = {
                        scope.launch {
                            listState.animateScrollToItem((listState.layoutInfo.totalItemsCount - 1).coerceAtLeast(0))
                        }
                    },
                    modifier = Modifier
                        .tactilePress()
                        .shadow(8.dp, CircleShape, clip = false),
                    shape = CircleShape,
                    color = colors.glassSurfaceStrong,
                    border = BorderStroke(
                        1.dp,
                        Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
                    ),
                ) {
                    Box(
                        modifier = Modifier.size(38.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.ArrowDownward,
                            contentDescription = "回到底部",
                            tint = colors.ink,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
            }

            // Bottom Progressive Veil + Floating Glass Island Composer
            Box(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .onSizeChanged { bottomOverlayHeightPx = it.height },
            ) {
                DreaminaProgressiveBottomVeil(
                    modifier = Modifier.matchParentSize(),
                )
                DirectorComposer(
                    draftInput = uiState.draftInput,
                    attachments = uiState.attachments,
                    isStreaming = uiState.isStreaming,
                    directorWorking = uiState.directorWorking,
                    canSend = uiState.canSend,
                    reasoningEffort = uiState.reasoningEffort,
                    videoMode = uiState.videoMode,
                    modelChoice = uiState.modelChoice,
                    modelAvailability = uiState.modelAvailability,
                    contextUsage = uiState.contextUsage,
                    activeClarification = uiState.activeClarification,
                    onDraftChange = viewModel::updateDraftInput,
                    onSend = { viewModel.sendMessage() },
                    onStopStreaming = viewModel::stopStreaming,
                    onSelectClarification = viewModel::selectClarificationOption,
                    onUploadUris = viewModel::uploadAttachments,
                    onRemoveAttachment = viewModel::removeAttachment,
                    onRetryAttachment = viewModel::retryAttachmentUpload,
                    onReasoningChange = viewModel::setReasoningEffort,
                    onVideoModeChange = viewModel::setVideoMode,
                    onModelChoiceChange = viewModel::setModelChoice,
                    onOpenContextSheet = { showContextSheet = true },
                    modifier = Modifier.padding(top = 24.dp),
                )
            }

            // Progressive Blur Top Chrome + Pinned Plan Strip
            Column(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .onSizeChanged { topChromeHeightPx = it.height },
            ) {
                DirectorTopBar(
                    conversationTitle = uiState.conversationTitle,
                    directorWorking = uiState.directorWorking,
                    isFollowing = uiState.isFollowing,
                    isStoppingRetries = uiState.isStoppingRetries,
                    onOpenDrawer = {
                        scope.launch {
                            viewModel.refreshConversations()
                            drawerState.open()
                        }
                    },
                    onNewConversation = viewModel::newConversation,
                    onStopRetries = viewModel::stopConversationRetries,
                    onOpenAssets = onOpenAssets,
                    onOpenInspiration = onOpenInspiration,
                )

                AnimatedVisibility(
                    visible = pinnedPlanView != null && uiState.messages.isNotEmpty(),
                    enter = fadeIn() + expandVertically(),
                    exit = fadeOut() + shrinkVertically(),
                ) {
                    pinnedPlanView?.let { plan ->
                        val planMsgIndex = remember(uiState.messages, plan.actionId) {
                            uiState.messages.indexOfFirst { msg ->
                                msg.parts.any { part ->
                                    part is DirectorMessagePart.ToolCall &&
                                        (part.output as? JsonObject)?.get("actionId")?.let { el ->
                                            (el as? JsonPrimitive)?.contentOrNull == plan.actionId
                                        } == true
                                }
                            }
                        }
                        PinnedPlanBanner(
                            plan = plan,
                            onJumpToPlan = {
                                if (planMsgIndex >= 0) {
                                    scope.launch {
                                        listState.animateScrollToItem(planMsgIndex)
                                    }
                                }
                            },
                        )
                    }
                }
            }

            // Floating Banner Feedback
            AnimatedVisibility(
                visible = uiState.bannerMessage != null,
                enter = fadeIn() + slideInVertically { -it / 2 },
                exit = fadeOut() + slideOutVertically { -it / 2 },
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .padding(top = topChromeHeightDp + 6.dp, start = 16.dp, end = 16.dp),
            ) {
                uiState.bannerMessage?.let { msg ->
                    DreaminaFloatingBanner(
                        message = msg,
                        onDismiss = viewModel::clearBanner,
                    )
                }
            }
        }
    }

    // Optional Legacy Conversations Sheet (kept wired if triggered)
    if (showConversationsSheet) {
        ConversationsBottomSheet(
            conversations = uiState.conversations,
            activeConversationId = uiState.conversationId,
            isLoading = uiState.isLoadingConversations,
            onSelect = viewModel::openConversation,
            onNewConversation = viewModel::newConversation,
            onTogglePin = viewModel::togglePinConversation,
            onRename = viewModel::renameConversation,
            onDelete = viewModel::deleteConversation,
            onDismiss = { showConversationsSheet = false },
        )
    }

    if (showContextSheet) {
        ContextBudgetSheet(
            contextUsage = uiState.contextUsage,
            draftInput = uiState.draftInput,
            onDismiss = { showContextSheet = false },
        )
    }

    uiState.editingShot?.let { target ->
        ShotEditorBottomSheet(
            shot = target.shot,
            busy = uiState.isSavingShot,
            error = uiState.shotEditorError,
            onSave = { payload ->
                viewModel.saveShotEdit(target.actionId, target.shot.index, payload)
            },
            onDismiss = viewModel::closeShotEditor,
        )
    }

    uiState.takesSheet?.let { target ->
        val viewStatus = uiState.actionViews[target.actionId]?.status
        val editable = viewStatus !in setOf("dismissed", "superseded", "failed")
        ShotTakesBottomSheet(
            shot = target.shot,
            editable = editable,
            busy = target.actionId in uiState.busyActionIds,
            takesQuote = uiState.takesQuote,
            takesQuoteKind = uiState.takesQuoteKind,
            isLoadingQuote = uiState.isLoadingTakesQuote,
            error = uiState.takesError,
            serverConfig = serverConfig,
            okHttpClient = okHttpClient,
            onQuote = { kind -> viewModel.quoteTake(target.actionId, target.shot.index, kind) },
            onDismissQuote = viewModel::dismissTakesQuote,
            onGenerate = { payload -> viewModel.generateTake(target.actionId, target.shot.index, payload) },
            onSelect = { runId -> viewModel.selectTake(target.actionId, target.shot.index, runId) },
            onDismiss = viewModel::closeShotTakes,
        )
    }

    if (previewImageUrl != null) {
        FullscreenImagePreviewDialog(
            url = previewImageUrl!!,
            onDismiss = { previewImageUrl = null },
        )
    }
}

@Composable
private fun DirectorTopBar(
    conversationTitle: String,
    directorWorking: Boolean,
    isFollowing: Boolean,
    isStoppingRetries: Boolean,
    onOpenDrawer: () -> Unit,
    onNewConversation: () -> Unit,
    onStopRetries: () -> Unit,
    onOpenAssets: (() -> Unit)? = null,
    onOpenInspiration: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    val statusTop = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()

    DreaminaProgressiveTopBar(
        contentPadding = PaddingValues(
            start = 14.dp,
            end = 14.dp,
            top = statusTop + 10.dp,
            bottom = 12.dp,
        ),
    ) {
        // Left: Hamburger/Menu frosted pill + current conversation title
        Surface(
            onClick = onOpenDrawer,
            modifier = Modifier
                .weight(1f, fill = false)
                .tactilePress(),
            shape = CircleShape,
            color = colors.glassSurfaceStrong,
            border = BorderStroke(
                width = 1.dp,
                brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
            ),
        ) {
            Row(
                modifier = Modifier.padding(start = 6.dp, end = 12.dp, top = 5.dp, bottom = 5.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Surface(
                    modifier = Modifier.size(26.dp),
                    shape = CircleShape,
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.lineSoft),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Rounded.Menu,
                            contentDescription = "打开对话列表",
                            tint = colors.ink,
                            modifier = Modifier.size(15.dp),
                        )
                    }
                }
                Text(
                    text = conversationTitle.ifBlank { "新对话" },
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
            }
        }

        Spacer(modifier = Modifier.width(8.dp))
        Spacer(modifier = Modifier.weight(1f, fill = true))

        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(7.dp),
        ) {
            if (directorWorking || isFollowing) {
                LiveFollowingPill(
                    directorWorking = directorWorking,
                    stopping = isStoppingRetries,
                    onStopRetries = onStopRetries,
                )
            }

            if (onOpenInspiration != null) {
                TopBarGlassIconPill(
                    icon = Icons.Outlined.Explore,
                    contentDescription = "找灵感",
                    onClick = onOpenInspiration,
                )
            }

            if (onOpenAssets != null) {
                TopBarGlassIconPill(
                    icon = Icons.Outlined.Collections,
                    contentDescription = "资产库",
                    onClick = onOpenAssets,
                )
            }

            TopBarGlassIconPill(
                icon = Icons.Outlined.AddComment,
                contentDescription = "新对话",
                onClick = onNewConversation,
            )
        }
    }
}

@Composable
private fun TopBarGlassIconPill(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    contentDescription: String,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier
            .size(36.dp)
            .tactilePress(),
        shape = CircleShape,
        color = colors.glassSurfaceStrong,
        border = BorderStroke(
            width = 1.dp,
            brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
        ),
    ) {
        Box(contentAlignment = Alignment.Center) {
            Icon(
                imageVector = icon,
                contentDescription = contentDescription,
                tint = colors.ink,
                modifier = Modifier.size(18.dp),
            )
        }
    }
}

@Composable
private fun LiveFollowingPill(
    directorWorking: Boolean,
    stopping: Boolean,
    onStopRetries: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val infiniteTransition = rememberInfiniteTransition(label = "liveFollowPulse")
    val pulseAlpha by infiniteTransition.animateFloat(
        initialValue = 0.45f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(900, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "pulseAlpha",
    )

    val statusText = when {
        stopping -> "正在停止…"
        directorWorking -> "处理中 · 停止"
        else -> "跟进中 · 停止"
    }

    Surface(
        onClick = onStopRetries,
        enabled = !stopping,
        modifier = Modifier.tactilePress(enabled = !stopping),
        shape = CircleShape,
        color = colors.warmSoft.copy(alpha = 0.92f),
        border = BorderStroke(1.dp, colors.warmLine),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 9.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(7.dp)
                    .alpha(pulseAlpha)
                    .clip(CircleShape)
                    .background(colors.warm),
            )
            DreaminaShimmerText(
                text = statusText,
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                baseColor = colors.warmInk,
                highlightColor = colors.ink,
                active = !stopping,
            )
            Icon(
                imageVector = Icons.Rounded.StopCircle,
                contentDescription = null,
                tint = colors.warmInk,
                modifier = Modifier.size(14.dp),
            )
        }
    }
}

@Composable
private fun PinnedPlanBanner(
    plan: StudioActionView,
    onJumpToPlan: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val statusText = when (plan.status) {
        "pending" -> "待确认"
        "running" -> "生成中"
        "partial" -> "已暂停"
        "completed" -> "已完成"
        "failed" -> "失败"
        "dismissed" -> "已取消"
        else -> plan.status
    }
    val tone = when (plan.status) {
        "pending", "partial" -> BadgeTone.Warm
        "running" -> BadgeTone.Brand
        "completed" -> BadgeTone.Success
        "failed" -> BadgeTone.Danger
        else -> BadgeTone.Neutral
    }

    DreaminaGlassCard(
        onClick = onJumpToPlan,
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 14.dp, vertical = 2.dp),
        shape = RoundedCornerShape(14.dp),
        containerColor = colors.glassSurfaceStrong,
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Icon(
                imageVector = Icons.Outlined.MovieCreation,
                contentDescription = null,
                tint = colors.brandInk,
                modifier = Modifier.size(16.dp),
            )
            Text(
                text = plan.title.ifBlank { "最新制作方案" },
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (plan.status == "running") {
                DreaminaShimmerText(
                    text = statusText,
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                    baseColor = colors.brandInk,
                    highlightColor = colors.ink,
                    active = true,
                )
            } else {
                DreaminaStatusBadge(text = statusText, tone = tone)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DirectorWelcomeState(
    topClearance: androidx.compose.ui.unit.Dp,
    bottomClearance: androidx.compose.ui.unit.Dp,
    onSelectStarter: (String, DirectorVideoMode?) -> Unit,
    onQuickSend: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val templateRows = remember { DreaminaShotTemplates.chunked(2) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(
                start = 18.dp,
                end = 18.dp,
                top = topClearance,
                bottom = bottomClearance,
            ),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        // Editorial Studio Hero
        Surface(
            shape = CircleShape,
            color = colors.glassSurfaceStrong,
            border = BorderStroke(
                1.dp,
                Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
            ),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.AutoAwesome,
                    contentDescription = null,
                    tint = colors.brandInk,
                    modifier = Modifier.size(15.dp),
                )
                Text(
                    text = "AI 导演工作室",
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.brandInk,
                )
            }
        }

        Spacer(modifier = Modifier.height(14.dp))

        Text(
            text = "你想拍什么？",
            style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.SemiBold),
            color = colors.ink,
            textAlign = TextAlign.Center,
        )
        Spacer(modifier = Modifier.height(6.dp))
        Text(
            text = "挑一个视觉模板开拍，或写下你的分镜灵感与参考图",
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
            textAlign = TextAlign.Center,
        )

        Spacer(modifier = Modifier.height(20.dp))

        // 2x2 Visual Shot Template Starter Cards
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            templateRows.forEach { rowItems ->
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    rowItems.forEach { template ->
                        ShotTemplateStarterCard(
                            template = template,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                val mode = if (template.id == "product") {
                                    DirectorVideoMode.FRAMES2VIDEO
                                } else {
                                    null
                                }
                                onSelectStarter(
                                    "请按「${template.title}」质感设计分镜：${template.prompt}",
                                    mode,
                                )
                            },
                        )
                    }
                    if (rowItems.size == 1) {
                        Spacer(modifier = Modifier.weight(1f))
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(18.dp))

        // Quick workflow & query pills
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            QuickQueryPill(
                icon = Icons.Outlined.MovieCreation,
                label = "从想法拆分镜",
                onClick = {
                    onSelectStarter(
                        "我想拍一支关于江南水乡的短片，请按我的预设设计分镜。",
                        null,
                    )
                },
            )
            QuickQueryPill(
                icon = Icons.Outlined.Image,
                label = "参考图首尾帧",
                onClick = {
                    onSelectStarter(
                        "我想用产品参考图拍一支广告，请为每个镜头设计首帧和尾帧。",
                        DirectorVideoMode.FRAMES2VIDEO,
                    )
                },
            )
            QuickQueryPill(
                icon = Icons.Rounded.Payments,
                label = "查积分",
                onClick = { onQuickSend("我还有多少积分？最近都花在哪了？") },
            )
            QuickQueryPill(
                icon = Icons.Rounded.Schedule,
                label = "查任务进度",
                onClick = { onQuickSend("我最近的生成任务进度怎么样？") },
            )
        }
    }
}

@Composable
private fun ShotTemplateStarterCard(
    template: ShotTemplateItem,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val cardShape = RoundedCornerShape(18.dp)
    Surface(
        onClick = onClick,
        modifier = modifier
            .aspectRatio(1.22f)
            .tactilePress(),
        shape = cardShape,
        color = colors.glassSurface,
        border = BorderStroke(
            width = 1.dp,
            brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
        ),
        shadowElevation = if (colors.isDark) 0.dp else 4.dp,
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            Image(
                painter = painterResource(id = template.imageRes),
                contentDescription = template.title,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )

            // Smooth dark gradient into frosted bottom caption
            Box(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .background(
                        Brush.verticalGradient(
                            0.0f to Color.Transparent,
                            0.35f to Color.Black.copy(alpha = 0.42f),
                            1.0f to Color.Black.copy(alpha = 0.78f),
                        ),
                    )
                    .padding(horizontal = 11.dp, vertical = 10.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(1.dp)) {
                    Text(
                        text = template.title,
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = Color.White,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = template.subtitle,
                        style = MaterialTheme.typography.labelSmall,
                        color = Color.White.copy(alpha = 0.78f),
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
private fun QuickQueryPill(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier.tactilePress(),
        shape = CircleShape,
        color = colors.glassSurfaceStrong,
        border = BorderStroke(
            width = 1.dp,
            brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = colors.muted,
                modifier = Modifier.size(14.dp),
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = colors.ink,
            )
        }
    }
}

@Composable
private fun DirectorMessageItem(
    message: DirectorUiMessage,
    serverConfig: ServerConfig,
    actionViews: Map<String, StudioActionView>,
    busyActionIds: Set<String>,
    actionErrors: Map<String, String>,
    onFillPrompt: (String) -> Unit,
    onOpenShotInCreate: (StudioPlanShot) -> Unit,
    onOpenRun: (String) -> Unit,
    onApproveAction: (String, xyz.dreaminastudio.core.model.ActionApprovalPayload) -> Unit,
    onDismissAction: (String) -> Unit,
    onToggleAutopilot: (String, Boolean) -> Unit,
    onEditShot: (String, StudioPlanShot) -> Unit,
    onOpenTakes: (String, StudioPlanShot) -> Unit,
    onPreviewImage: (String) -> Unit,
) {
    if (message.role == "user") {
        val rawText = message.parts
            .filterIsInstance<DirectorMessagePart.Text>()
            .joinToString("\n") { it.text }
        val notice = remember(rawText) { DirectorMessageTextParser.parseNotice(rawText) }
        if (notice != null) {
            NoticeMessageCard(notice = notice)
            return
        }
        val parsed = remember(rawText) { DirectorMessageTextParser.splitAttachments(rawText) }
        val refIds = remember(message.referenceIds, parsed.references) {
            (message.referenceIds + parsed.references.map { it.id }).distinct()
        }
        UserMessageBubble(
            text = parsed.text,
            referenceIds = refIds,
            serverConfig = serverConfig,
            onPreviewImage = onPreviewImage,
        )
        return
    }

    if (message.role != "assistant") return

    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        message.parts.forEach { part ->
            when (part) {
                is DirectorMessagePart.Reasoning -> {
                    if (part.text.isNotBlank() || part.isStreaming) {
                        ReasoningAccordion(
                            text = part.text,
                            isStreaming = part.isStreaming,
                        )
                    }
                }

                is DirectorMessagePart.Text -> {
                    if (part.text.isNotBlank()) {
                        DirectorMarkdownText(
                            markdown = part.text,
                            onFillPrompt = onFillPrompt,
                        )
                    }
                }

                is DirectorMessagePart.ToolCall -> {
                    val clarification = remember(part) {
                        DirectorClarificationQuestion.fromToolCall(part)
                    }
                    if (clarification != null) {
                        ClarificationPromptBubble(question = clarification.question)
                    } else {
                        val decodedAction = remember(part) {
                            decodeActionToolOutput(part)
                        }
                        if (decodedAction != null) {
                            val liveView = actionViews[decodedAction.actionId] ?: decodedAction
                            DirectorActionCard(
                                view = liveView,
                                serverConfig = serverConfig,
                                busy = liveView.actionId in busyActionIds,
                                error = actionErrors[liveView.actionId],
                                onApprove = { payload -> onApproveAction(liveView.actionId, payload) },
                                onDismiss = { onDismissAction(liveView.actionId) },
                                onToggleAutopilot = { enabled -> onToggleAutopilot(liveView.actionId, enabled) },
                                onEditShot = { shot -> onEditShot(liveView.actionId, shot) },
                                onOpenTakes = { shot -> onOpenTakes(liveView.actionId, shot) },
                                onOpenRun = onOpenRun,
                                onOpenShotInCreate = onOpenShotInCreate,
                            )
                        } else {
                            ToolStepPill(
                                part = part,
                                onOpenRun = onOpenRun,
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun UserMessageBubble(
    text: String,
    referenceIds: List<String>,
    serverConfig: ServerConfig,
    onPreviewImage: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current

    Box(
        modifier = Modifier.fillMaxWidth(),
        contentAlignment = Alignment.CenterEnd,
    ) {
        Surface(
            modifier = Modifier.widthIn(max = 310.dp),
            shape = RoundedCornerShape(
                topStart = 18.dp,
                topEnd = 18.dp,
                bottomStart = 18.dp,
                bottomEnd = 4.dp,
            ),
            color = if (colors.isDark) colors.brandSoft else colors.glassSurfaceStrong,
            border = BorderStroke(
                width = 1.dp,
                brush = if (colors.isDark) {
                    Brush.verticalGradient(listOf(colors.brandLine, colors.brand.copy(alpha = 0.35f)))
                } else {
                    Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder))
                },
            ),
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (referenceIds.isNotEmpty()) {
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        items(referenceIds, key = { it }) { id ->
                            val thumbUrl = remember(id, serverConfig) {
                                serverConfig.resolveUrl("/agent/uploads/$id/thumb")
                            }
                            val fullUrl = remember(id, serverConfig) {
                                serverConfig.resolveUrl("/agent/uploads/$id")
                            }
                            val req = remember(context, thumbUrl) {
                                ImageRequest.Builder(context)
                                    .data(thumbUrl)
                                    .crossfade(true)
                                    .build()
                            }
                            Surface(
                                modifier = Modifier
                                    .size(56.dp)
                                    .tactilePress()
                                    .clickable { if (fullUrl.isNotBlank()) onPreviewImage(fullUrl) },
                                shape = RoundedCornerShape(10.dp),
                                color = colors.surfaceSubtle,
                                border = BorderStroke(1.dp, colors.line),
                            ) {
                                SubcomposeAsyncImage(
                                    model = req,
                                    contentDescription = "参考素材",
                                    contentScale = ContentScale.Crop,
                                    modifier = Modifier.fillMaxSize(),
                                    loading = { DreaminaShimmerBox(modifier = Modifier.fillMaxSize()) },
                                    error = {
                                        Box(contentAlignment = Alignment.Center) {
                                            Icon(
                                                imageVector = Icons.Outlined.Image,
                                                contentDescription = null,
                                                tint = colors.muted,
                                                modifier = Modifier.size(20.dp),
                                            )
                                        }
                                    },
                                )
                            }
                        }
                    }
                }

                if (text.isNotBlank()) {
                    Text(
                        text = text,
                        style = MaterialTheme.typography.bodyLarge,
                        color = colors.ink,
                    )
                }
            }
        }
    }
}

@Composable
private fun NoticeMessageCard(notice: ParsedProgressNotice) {
    val colors = DreaminaTheme.colors
    DreaminaGlassCard(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        containerColor = colors.glassSurface,
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
    ) {
        Row(
            verticalAlignment = Alignment.Top,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Surface(
                modifier = Modifier.size(26.dp),
                shape = CircleShape,
                color = colors.warmSoft,
                border = BorderStroke(1.dp, colors.warmLine),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Rounded.NotificationsNone,
                        contentDescription = null,
                        tint = colors.warmInk,
                        modifier = Modifier.size(14.dp),
                    )
                }
            }
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(3.dp),
            ) {
                Text(
                    text = notice.title,
                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.ink,
                )
                notice.lines.forEach { line ->
                    Text(
                        text = line.removePrefix("- ").trimStart(),
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
            }
        }
    }
}

@Composable
private fun ReasoningAccordion(
    text: String,
    isStreaming: Boolean,
) {
    val colors = DreaminaTheme.colors
    var expanded by remember { mutableStateOf(false) }

    val infiniteTransition = rememberInfiniteTransition(label = "reasoningPulse")
    val pulseAlpha by infiniteTransition.animateFloat(
        initialValue = 0.42f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(750, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "reasoningPulseAlpha",
    )

    val capsuleShape = RoundedCornerShape(14.dp)
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = capsuleShape,
        color = colors.glassSurface,
        border = BorderStroke(
            width = 1.dp,
            brush = if (isStreaming) {
                Brush.verticalGradient(listOf(colors.brandLine, colors.brand.copy(alpha = 0.35f)))
            } else {
                Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder))
            },
        ),
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(enabled = text.isNotBlank()) { expanded = !expanded }
                    .padding(horizontal = 12.dp, vertical = 9.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (isStreaming) {
                    Icon(
                        imageVector = Icons.Rounded.Psychology,
                        contentDescription = null,
                        tint = colors.brand,
                        modifier = Modifier
                            .size(16.dp)
                            .alpha(pulseAlpha),
                    )
                    DreaminaShimmerText(
                        text = "正在深度构思…",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        baseColor = colors.brandInk,
                        highlightColor = colors.ink,
                        active = true,
                        modifier = Modifier.weight(1f),
                    )
                } else {
                    Icon(
                        imageVector = Icons.Rounded.Psychology,
                        contentDescription = null,
                        tint = colors.muted,
                        modifier = Modifier.size(15.dp),
                    )
                    Text(
                        text = if (expanded) "思考过程 · 点击收起" else "思考过程 · 点击展开",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                        color = colors.muted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                }

                if (text.isNotBlank()) {
                    Icon(
                        imageVector = if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
                        contentDescription = if (expanded) "收起思考过程" else "展开思考过程",
                        tint = colors.muted,
                        modifier = Modifier.size(17.dp),
                    )
                }
            }

            AnimatedVisibility(
                visible = expanded && text.isNotBlank(),
                enter = fadeIn() + expandVertically(),
                exit = fadeOut() + shrinkVertically(),
            ) {
                Column {
                    HorizontalDivider(thickness = 0.75.dp, color = colors.lineSoft)
                    Text(
                        text = text,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
            }
        }
    }
}

@Composable
private fun ClarificationPromptBubble(question: String) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Icon(
            imageVector = Icons.AutoMirrored.Rounded.HelpOutline,
            contentDescription = null,
            tint = colors.warmInk,
            modifier = Modifier.size(16.dp),
        )
        Text(
            text = question,
            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
            color = colors.ink,
        )
    }
}

@Composable
private fun ToolStepPill(
    part: DirectorMessagePart.ToolCall,
    onOpenRun: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val label = DirectorToolLabels.labelFor(part.toolName)
    val outputObj = part.output as? JsonObject
    val outputError = (outputObj?.get("error") as? JsonPrimitive)?.contentOrNull
    val failed = part.state == "output-error" || !outputError.isNullOrBlank()
    val running = part.state == "input-streaming" || part.state == "input-available"
    val errorDetail = outputError ?: part.errorText

    val runsList = remember(part.toolName, outputObj, failed) {
        if (failed || outputObj == null) {
            emptyList()
        } else {
            when (part.toolName) {
                "list_my_runs" -> (outputObj["runs"] as? JsonArray)
                    ?.mapNotNull { it as? JsonObject }
                    ?.take(5)
                    .orEmpty()
                "get_run_status" -> listOf(outputObj)
                else -> emptyList()
            }
        }
    }

    val hasExpandableDetails = runsList.isNotEmpty() || !errorDetail.isNullOrBlank()
    var expanded by remember(part.toolCallId, running, failed) {
        mutableStateOf(false)
    }

    val pillShape = RoundedCornerShape(14.dp)
    val borderBrush = when {
        failed -> Brush.verticalGradient(listOf(colors.dangerLine, colors.danger.copy(alpha = 0.35f)))
        running -> Brush.verticalGradient(listOf(colors.brandLine, colors.brand.copy(alpha = 0.35f)))
        else -> Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder))
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = pillShape,
        color = colors.glassSurface,
        border = BorderStroke(1.dp, borderBrush),
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .then(
                        if (hasExpandableDetails) {
                            Modifier.clickable { expanded = !expanded }
                        } else {
                            Modifier
                        },
                    )
                    .padding(horizontal = 12.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                when {
                    running -> {
                        CircularProgressIndicator(
                            modifier = Modifier.size(13.dp),
                            strokeWidth = 1.8.dp,
                            color = colors.brand,
                        )
                        DreaminaShimmerText(
                            text = "$label…",
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            baseColor = colors.brandInk,
                            highlightColor = colors.ink,
                            active = true,
                            modifier = Modifier.weight(1f),
                        )
                    }

                    failed -> {
                        Icon(
                            imageVector = Icons.Rounded.WarningAmber,
                            contentDescription = null,
                            tint = colors.dangerInk,
                            modifier = Modifier.size(15.dp),
                        )
                        Text(
                            text = "${label}失败",
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = colors.dangerInk,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                    }

                    else -> {
                        Icon(
                            imageVector = Icons.Rounded.CheckCircleOutline,
                            contentDescription = null,
                            tint = colors.success,
                            modifier = Modifier.size(15.dp),
                        )
                        val completedText = if (runsList.isNotEmpty()) {
                            "$label · ${runsList.size} 个任务"
                        } else {
                            label
                        }
                        Text(
                            text = completedText,
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                            color = colors.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }

                if (hasExpandableDetails) {
                    Icon(
                        imageVector = if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
                        contentDescription = if (expanded) "收起详情" else "查看详情",
                        tint = colors.muted,
                        modifier = Modifier.size(16.dp),
                    )
                }
            }

            AnimatedVisibility(
                visible = expanded && hasExpandableDetails,
                enter = fadeIn() + expandVertically(),
                exit = fadeOut() + shrinkVertically(),
            ) {
                Column(
                    modifier = Modifier.padding(start = 12.dp, end = 12.dp, bottom = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    HorizontalDivider(thickness = 0.75.dp, color = colors.lineSoft)

                    if (failed && !errorDetail.isNullOrBlank()) {
                        Text(
                            text = errorDetail,
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.dangerInk,
                        )
                    }

                    runsList.forEach { runObj ->
                        val runId = (runObj["id"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        val idea = (runObj["idea"] as? JsonPrimitive)?.contentOrNull.orEmpty().ifBlank { "未命名任务" }
                        val taskLabel = (runObj["taskLabel"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        val status = (runObj["status"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        val progress = (runObj["progress"] as? JsonPrimitive)?.intOrNull
                        val statusLabel = RUN_STATUS_LABELS[status] ?: status
                        val detail = listOfNotNull(
                            taskLabel.takeIf { it.isNotBlank() },
                            statusLabel.takeIf { it.isNotBlank() },
                            if (status == "generating" && progress != null) "$progress%" else null,
                        ).joinToString(" · ")

                        if (runId.isNotBlank()) {
                            Surface(
                                onClick = { onOpenRun(runId) },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .tactilePress(),
                                shape = RoundedCornerShape(10.dp),
                                color = colors.surfaceElevated,
                                border = BorderStroke(1.dp, colors.line),
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(
                                            text = idea,
                                            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                                            color = colors.ink,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                        if (detail.isNotBlank()) {
                                            Text(
                                                text = detail,
                                                style = MaterialTheme.typography.labelSmall,
                                                color = colors.muted,
                                            )
                                        }
                                    }
                                    Icon(
                                        imageVector = Icons.AutoMirrored.Rounded.OpenInNew,
                                        contentDescription = "打开任务",
                                        tint = colors.brandInk,
                                        modifier = Modifier.size(15.dp),
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun DirectorTypingIndicator(label: String) {
    val colors = DreaminaTheme.colors
    val infiniteTransition = rememberInfiniteTransition(label = "typingDots")
    val alpha by infiniteTransition.animateFloat(
        initialValue = 0.35f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(700, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "typingAlpha",
    )

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        CircularProgressIndicator(
            modifier = Modifier
                .size(14.dp)
                .alpha(alpha),
            strokeWidth = 2.dp,
            color = colors.brand,
        )
        DreaminaShimmerText(
            text = label,
            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
            baseColor = colors.muted,
            highlightColor = colors.ink,
            active = true,
        )
    }
}

@Composable
private fun DirectorErrorCard(
    message: String,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        color = colors.dangerSoft,
        border = BorderStroke(1.dp, colors.dangerLine),
    ) {
        Row(
            modifier = Modifier.padding(start = 12.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.WarningAmber,
                contentDescription = null,
                tint = colors.dangerInk,
                modifier = Modifier.size(16.dp),
            )
            Text(
                text = message,
                style = MaterialTheme.typography.bodySmall,
                color = colors.dangerInk,
                modifier = Modifier.weight(1f),
            )
            IconButton(
                onClick = onDismiss,
                modifier = Modifier.size(28.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "关闭错误提示",
                    tint = colors.dangerInk,
                    modifier = Modifier.size(15.dp),
                )
            }
        }
    }
}

private fun decodeActionToolOutput(part: DirectorMessagePart.ToolCall): StudioActionView? {
    if (part.state != "output-available" || !DirectorToolLabels.isActionTool(part.toolName)) return null
    val obj = part.output as? JsonObject ?: return null
    val errorVal = (obj["error"] as? JsonPrimitive)?.contentOrNull
    if (!errorVal.isNullOrBlank()) return null
    val decoded = runCatching {
        DreaminaJson.instance.decodeFromJsonElement(StudioActionView.serializer(), obj)
    }.getOrNull() ?: return null
    return decoded.takeIf { it.actionId.isNotBlank() }
}

private fun shouldShowTypingIndicator(messages: List<DirectorUiMessage>): Boolean {
    val last = messages.lastOrNull() ?: return true
    if (last.role != "assistant") return true
    return last.parts.none { part ->
        when (part) {
            is DirectorMessagePart.Text -> part.text.isNotBlank()
            is DirectorMessagePart.Reasoning -> part.text.isNotBlank() || part.isStreaming
            is DirectorMessagePart.ToolCall -> true
        }
    }
}

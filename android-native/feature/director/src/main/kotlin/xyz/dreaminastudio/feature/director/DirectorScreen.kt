package xyz.dreaminastudio.feature.director

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.StartOffset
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
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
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
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.NotificationsNone
import androidx.compose.material.icons.rounded.Payments
import androidx.compose.material.icons.rounded.Psychology
import androidx.compose.material.icons.rounded.Schedule
import androidx.compose.material.icons.rounded.StopCircle
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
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
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
import xyz.dreaminastudio.core.designsystem.DreaminaShotTemplates
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.ShotTemplateItem
import xyz.dreaminastudio.core.designsystem.studioEntrance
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
    LifecycleResumeEffect(viewModel) {
        viewModel.setForeground(true)
        onPauseOrDispose { viewModel.setForeground(false) }
    }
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
        ?.takeIf { !uiState.isLoadingConversation && it.kind == "generation_plan" }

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
                drawerContainerColor = colors.surfaceElevated,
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
                    onNewConversation = viewModel::requestNewConversation,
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
            // Keep custom wallpapers visible behind a neutral reading surface.
            DreaminaAmbientBackdrop(
                appearance = DreaminaTheme.appearance,
                modifier = Modifier.fillMaxSize(),
            )
            Box(Modifier.fillMaxSize().background(colors.bg.copy(alpha = 0.68f)))

            when {
                uiState.isLoadingConversation -> {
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
                            start = 18.dp,
                            end = 18.dp,
                            top = topChromeHeightDp + 12.dp,
                            bottom = bottomOverlayHeightDp + 14.dp,
                        ),
                        verticalArrangement = Arrangement.spacedBy(20.dp),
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
                    modifier = Modifier.tactilePress(),
                    shape = CircleShape,
                    color = colors.surfaceElevated,
                    shadowElevation = 3.dp,
                ) {
                    Box(
                        modifier = Modifier.size(48.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.ArrowDownward,
                            contentDescription = "回到底部",
                            tint = colors.ink,
                            modifier = Modifier.size(22.dp),
                        )
                    }
                }
            }

            Box(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .background(colors.bg)
                    .onSizeChanged { bottomOverlayHeightPx = it.height },
            ) {
                Column {
                    if (uiState.heldDraft != null && !uiState.isStreaming) {
                        HeldDraftRow(
                            hasDraft = uiState.draftInput.isNotEmpty() || uiState.attachments.isNotEmpty(),
                            onSwap = viewModel::swapHeldDraft,
                            onDiscard = viewModel::discardHeldDraft,
                        )
                    }
                    DirectorComposer(
                        conversationId = uiState.conversationId,
                        executionMode = uiState.executionMode,
                        canChangeExecutionMode = uiState.canChangeExecutionMode,
                        onExecutionModeChange = remember(viewModel) { viewModel::setExecutionMode },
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
                    )
                }
            }

            Column(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .background(colors.bg)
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
                    onNewConversation = viewModel::requestNewConversation,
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
            onNewConversation = viewModel::requestNewConversation,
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

    uiState.pendingSwitch?.let { pending ->
        val destination = pending.detail?.title?.takeIf { it.isNotBlank() } ?: "新对话"
        AlertDialog(
            onDismissRequest = { viewModel.finishSwitch(false) },
            containerColor = colors.surfaceOpaque,
            title = { Text("切换到「$destination」？") },
            text = { Text("切换将放弃当前未发送的文字和附件，并停止正在进行的上传。") },
            confirmButton = {
                TextButton(onClick = { viewModel.finishSwitch(true) }) { Text("放弃草稿并切换", color = colors.danger) }
            },
            dismissButton = {
                TextButton(onClick = { viewModel.finishSwitch(false) }) { Text("保留草稿") }
            },
        )
    }

    uiState.takesSheet?.let { target ->
        val viewStatus = uiState.actionViews[target.actionId]?.status
        val editable = !target.shot.awaitingSettlement && viewStatus !in setOf("dismissed", "superseded", "failed")
        ShotTakesBottomSheet(
            shot = target.shot,
            editable = editable,
            busy = target.actionId in uiState.busyActionIds,
            takesQuote = uiState.takesQuote,
            isLoadingQuote = uiState.isLoadingTakesQuote,
            error = uiState.takesError,
            serverConfig = serverConfig,
            okHttpClient = okHttpClient,
            onQuote = { kind -> viewModel.quoteTake(target, kind) },
            onDismissQuote = viewModel::dismissTakesQuote,
            onGenerate = { payload -> viewModel.generateTake(target, payload) },
            onSelect = { runId -> viewModel.selectTake(target, runId) },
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
    BoxWithConstraints(Modifier.fillMaxWidth().statusBarsPadding()) {
        val compact = maxWidth < 310.dp || LocalDensity.current.fontScale > 1.35f
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 6.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                modifier = Modifier
                    .weight(1f)
                    .clickable(onClickLabel = "打开对话列表", onClick = onOpenDrawer)
                    .heightIn(min = 48.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    imageVector = Icons.Rounded.Menu,
                    contentDescription = "打开对话列表",
                    tint = colors.ink,
                    modifier = Modifier.padding(horizontal = 12.dp).size(24.dp),
                )
                Text(
                    text = conversationTitle.takeUnless { it.isBlank() || it == "新对话" } ?: "AI 导演",
                    style = MaterialTheme.typography.headlineMedium,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (compact && onOpenInspiration != null && onOpenAssets != null) {
                var expanded by remember { mutableStateOf(false) }
                Box {
                    IconButton(onClick = { expanded = true }) {
                        Icon(Icons.Rounded.MoreVert, "更多工具", tint = colors.ink)
                    }
                    DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                        DropdownMenuItem(
                            text = { Text("找灵感") },
                            leadingIcon = { Icon(Icons.Outlined.Explore, null) },
                            onClick = { expanded = false; onOpenInspiration() },
                        )
                        DropdownMenuItem(
                            text = { Text("资产库") },
                            leadingIcon = { Icon(Icons.Outlined.Collections, null) },
                            onClick = { expanded = false; onOpenAssets() },
                        )
                    }
                }
            } else {
                if (onOpenInspiration != null) {
                    IconButton(onClick = onOpenInspiration) {
                        Icon(Icons.Outlined.Explore, "找灵感", tint = colors.ink)
                    }
                }
                if (onOpenAssets != null) {
                    IconButton(onClick = onOpenAssets) {
                        Icon(Icons.Outlined.Collections, "资产库", tint = colors.ink)
                    }
                }
            }
            IconButton(onClick = onNewConversation) {
                Icon(Icons.Outlined.AddComment, "新对话", tint = colors.ink)
            }
        }
    }
    if (directorWorking || isFollowing) {
        val motion = DreaminaTheme.appearance.enableMotionEffects
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .studioEntrance()
                .clickable(enabled = !isStoppingRetries, onClickLabel = "停止跟进", onClick = onStopRetries)
                .heightIn(min = 48.dp)
                .padding(horizontal = 18.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (motion) {
                CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp, color = colors.brand)
            } else {
                Icon(Icons.Rounded.Schedule, null, modifier = Modifier.size(16.dp), tint = colors.brand)
            }
            Text(
                text = when {
                    isStoppingRetries -> "正在停止…"
                    directorWorking -> "正在处理任务"
                    else -> "正在跟进任务"
                },
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
                modifier = Modifier.weight(1f),
            )
            if (!isStoppingRetries) {
                Icon(Icons.Rounded.StopCircle, null, modifier = Modifier.size(20.dp), tint = colors.ink)
                Text("停止", style = MaterialTheme.typography.labelLarge, color = colors.ink)
            }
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

    Surface(
        onClick = onJumpToPlan,
        modifier = Modifier.fillMaxWidth(),
        color = colors.surface,
    ) {
        Row(
            modifier = Modifier.heightIn(min = 48.dp).padding(horizontal = 18.dp, vertical = 6.dp),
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

@Composable
private fun DirectorWelcomeState(
    topClearance: androidx.compose.ui.unit.Dp,
    bottomClearance: androidx.compose.ui.unit.Dp,
    onSelectStarter: (String, DirectorVideoMode?) -> Unit,
    onQuickSend: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val largeText = LocalDensity.current.fontScale > 1.35f
    val columns = if (largeText) 1 else 2
    val templateRows = remember(columns) { DreaminaShotTemplates.chunked(columns) }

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
        verticalArrangement = Arrangement.Center,
    ) {
        Text(
            text = "你想拍什么？",
            modifier = Modifier.studioEntrance(),
            style = MaterialTheme.typography.headlineSmall,
            color = colors.ink,
        )

        Spacer(modifier = Modifier.height(16.dp))

        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            templateRows.forEachIndexed { row, rowItems ->
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    rowItems.forEachIndexed { column, template ->
                        val index = row * columns + column
                        ShotTemplateStarterCard(
                            template = template,
                            modifier = Modifier.weight(1f).studioEntrance(delayMillis = 32 + index * 28),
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
                    if (rowItems.size < columns) {
                        Spacer(modifier = Modifier.weight(1f))
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(16.dp))
        val shortcuts = listOf<Pair<String, () -> Unit>>(
            "从想法拆分镜" to {
                onSelectStarter("我想拍一支关于江南水乡的短片，请按我的预设设计分镜。", null)
            },
            "参考图首尾帧" to {
                onSelectStarter("我想用产品参考图拍一支广告，请为每个镜头设计首帧和尾帧。", DirectorVideoMode.FRAMES2VIDEO)
            },
            "查积分" to { onQuickSend("我还有多少积分？最近都花在哪了？") },
            "查任务进度" to { onQuickSend("我最近的生成任务进度怎么样？") },
        )
        val icons = listOf(Icons.Outlined.MovieCreation, Icons.Outlined.Image, Icons.Rounded.Payments, Icons.Rounded.Schedule)
        shortcuts.indices.chunked(columns).forEach { indices ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                indices.forEach { index ->
                    val (label, action) = shortcuts[index]
                    Row(
                        modifier = Modifier.weight(1f)
                            .studioEntrance(delayMillis = 32 + DreaminaShotTemplates.size * 28 + index * 18)
                            .clickable(onClick = action)
                            .heightIn(min = 48.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(icons[index], null, tint = colors.muted, modifier = Modifier.size(20.dp))
                        Text(label, style = MaterialTheme.typography.labelLarge, color = colors.ink)
                    }
                }
            }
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
    val largeText = LocalDensity.current.fontScale > 1.35f
    Surface(
        onClick = onClick,
        modifier = modifier.tactilePress(),
        shape = MaterialTheme.shapes.medium,
        color = colors.surfaceSubtle,
    ) {
        Box(modifier = Modifier.fillMaxWidth().heightIn(min = if (largeText) 148.dp else 112.dp)) {
            Image(
                painter = painterResource(id = template.imageRes),
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.matchParentSize(),
            )

            Box(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .background(
                        Brush.verticalGradient(
                            0.0f to Color.Transparent,
                            0.35f to colors.cinemaBg.copy(alpha = 0.66f),
                            1.0f to colors.cinemaBg.copy(alpha = 0.88f),
                        ),
                    )
                    .padding(start = 12.dp, end = 12.dp, top = 24.dp, bottom = 10.dp),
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
                        color = Color.White.copy(alpha = 0.9f),
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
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
    onToggleAutopilot: (String, Boolean, Double) -> Unit,
    onEditShot: (String, StudioPlanShot, Double) -> Unit,
    onOpenTakes: (String, StudioPlanShot, Double) -> Unit,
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
                                onToggleAutopilot = { enabled -> onToggleAutopilot(liveView.actionId, enabled, liveView.updatedAt) },
                                onEditShot = { shot -> onEditShot(liveView.actionId, shot, liveView.updatedAt) },
                                onOpenTakes = { shot -> onOpenTakes(liveView.actionId, shot, liveView.updatedAt) },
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
            modifier = Modifier.padding(start = 28.dp).widthIn(max = 440.dp),
            shape = RoundedCornerShape(
                topStart = 18.dp,
                topEnd = 18.dp,
                bottomStart = 18.dp,
                bottomEnd = 4.dp,
            ),
            color = colors.brandSoft,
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
                        color = colors.brandInk,
                    )
                }
            }
        }
    }
}

@Composable
private fun NoticeMessageCard(notice: ParsedProgressNotice) {
    val colors = DreaminaTheme.colors
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.medium,
        color = colors.surface,
    ) {
        Row(
            modifier = Modifier.padding(12.dp),
            verticalAlignment = Alignment.Top,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(Icons.Rounded.NotificationsNone, null, tint = colors.muted, modifier = Modifier.size(20.dp))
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

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.medium,
        color = if (expanded) colors.surface else Color.Transparent,
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(enabled = text.isNotBlank()) { expanded = !expanded }
                    .heightIn(min = 48.dp)
                    .padding(horizontal = if (expanded) 12.dp else 0.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (isStreaming) {
                    Icon(
                        imageVector = Icons.Rounded.Psychology,
                        contentDescription = null,
                        tint = colors.brand,
                        modifier = Modifier.size(20.dp),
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
                        modifier = Modifier.size(20.dp),
                    )
                    Text(
                        text = "思考过程",
                        style = MaterialTheme.typography.bodySmall,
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

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.medium,
        color = when {
            failed -> colors.dangerSoft
            hasExpandableDetails -> colors.surface
            else -> Color.Transparent
        },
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
                    .heightIn(min = if (hasExpandableDetails) 48.dp else 28.dp)
                    .padding(horizontal = if (hasExpandableDetails || failed) 12.dp else 0.dp, vertical = 4.dp),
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
                                color = Color.Transparent,
                            ) {
                                Row(
                                    modifier = Modifier.heightIn(min = 48.dp).padding(vertical = 8.dp),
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
    val motion = DreaminaTheme.appearance.enableMotionEffects

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        val wave = if (motion) rememberInfiniteTransition(label = "typingDots") else null
        Row(horizontalArrangement = Arrangement.spacedBy(3.dp)) {
            repeat(3) { index ->
                val phase = wave?.animateFloat(
                    initialValue = 0f,
                    targetValue = 1f,
                    animationSpec = infiniteRepeatable(
                        animation = tween(480, easing = FastOutSlowInEasing),
                        repeatMode = RepeatMode.Reverse,
                        initialStartOffset = StartOffset(index * 130),
                    ),
                    label = "typingDot$index",
                )
                Box(
                    Modifier.size(4.dp).graphicsLayer {
                        val lift = phase?.value ?: 0f
                        alpha = if (motion) 0.42f + 0.58f * lift else 1f
                        translationY = -3.dp.toPx() * lift
                    }.background(colors.brand, CircleShape),
                )
            }
        }
        DreaminaShimmerText(
            text = label,
            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
            baseColor = colors.muted,
            highlightColor = colors.ink,
            active = motion,
        )
    }
}

@Composable
private fun HeldDraftRow(hasDraft: Boolean, onSwap: () -> Unit, onDiscard: () -> Unit) {
    val colors = DreaminaTheme.colors
    Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
        Text(
            text = "上一条消息没有收到完整回复，已为你保留。",
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
        )
        Row {
            TextButton(onClick = onSwap) { Text(if (hasDraft) "与当前草稿互换" else "放回输入框") }
            TextButton(onClick = onDiscard) { Text("不再保留") }
        }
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
            ) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "关闭错误提示",
                    tint = colors.dangerInk,
                    modifier = Modifier.size(20.dp),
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

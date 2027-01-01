package xyz.dreaminastudio.feature.director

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
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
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
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
import xyz.dreaminastudio.core.designsystem.DreaminaShotTemplates
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioShell
import xyz.dreaminastudio.core.designsystem.StudioBarAction
import xyz.dreaminastudio.core.designsystem.StudioBarTitle
import xyz.dreaminastudio.core.designsystem.StudioDialog
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioInnerPill
import xyz.dreaminastudio.core.designsystem.StudioLogo
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuButton
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.StudioPage
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioSplitActions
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
    onOpenAssets: () -> Unit,
    onOpenInspiration: () -> Unit,
    modifier: Modifier = Modifier,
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
    val shell = LocalStudioShell.current
    val imeVisible = WindowInsets.ime.getBottom(density) > 0

    var showContextSheet by remember { mutableStateOf(false) }
    var previewImageUrl by remember { mutableStateOf<String?>(null) }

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

    StudioPage(
        modifier = modifier,
        leading = { StudioMenuButton() },
        center = {
            StudioBarTitle(
                uiState.conversationTitle.takeUnless { it.isBlank() || it == "新对话" } ?: "AI 导演",
                start = true,
            )
        },
        trailing = {
            var menuOpen by remember { mutableStateOf(false) }
            Box {
                StudioSplitActions(
                    listOf(
                        StudioBarAction(StudioIcons.NewChat, "新建对话", onClick = viewModel::requestNewConversation),
                        StudioBarAction(StudioIcons.MoreHoriz, "更多") { menuOpen = true },
                    ),
                )
                StudioMenu(menuOpen, { menuOpen = false }) {
                    StudioMenuItem("找灵感", { menuOpen = false; onOpenInspiration() }, icon = StudioIcons.Lightbulb)
                    StudioMenuItem("资产库", { menuOpen = false; onOpenAssets() }, icon = StudioIcons.Collections)
                    StudioMenuItem("上下文占用", { menuOpen = false; showContextSheet = true }, icon = StudioIcons.Gauge)
                }
            }
        },
    ) {
        Column(Modifier.fillMaxSize().navigationBarsPadding().imePadding()) {
            if (uiState.directorWorking || uiState.isFollowing) {
                FollowingRow(uiState.directorWorking, uiState.isStoppingRetries, viewModel::stopConversationRetries)
            }
            if (pinnedPlanView != null && uiState.messages.isNotEmpty()) {
                val planIndex = remember(uiState.messages, pinnedPlanView.actionId) {
                    uiState.messages.indexOfFirst { msg ->
                        msg.parts.any { part ->
                            part is DirectorMessagePart.ToolCall &&
                                ((part.output as? JsonObject)?.get("actionId") as? JsonPrimitive)?.contentOrNull == pinnedPlanView.actionId
                        }
                    }
                }
                PinnedPlanBanner(
                    plan = pinnedPlanView,
                    onJumpToPlan = { if (planIndex >= 0) scope.launch { listState.animateScrollToItem(planIndex) } },
                )
            }

            Box(Modifier.weight(1f).fillMaxWidth()) {
                when {
                    uiState.isLoadingConversation -> CircularProgressIndicator(
                        modifier = Modifier.align(Alignment.Center).size(22.dp),
                        strokeWidth = 2.dp,
                        color = colors.muted,
                    )

                    uiState.messages.isEmpty() -> DirectorWelcomeState(
                        onSelectStarter = viewModel::applyStarter,
                        onQuickSend = { viewModel.sendMessage(overrideText = it) },
                    )

                    else -> LazyColumn(
                        state = listState,
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 28.dp),
                        verticalArrangement = Arrangement.spacedBy(24.dp),
                    ) {
                        items(items = uiState.messages, key = { it.id }) { message ->
                            DirectorMessageItem(
                                message = message,
                                settled = !uiState.isStreaming || message.id != uiState.messages.last().id,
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
                            item(key = "streaming-typing") { DirectorTypingIndicator(label = "正在构思…") }
                        }
                        if (uiState.directorWorking && !uiState.isStreaming) {
                            item(key = "director-working") { DirectorTypingIndicator(label = "正在根据生成结果处理…") }
                        }
                        if (!uiState.errorMessage.isNullOrBlank()) {
                            item(key = "stream-error") {
                                StudioNote(uiState.errorMessage!!, tone = BadgeTone.Danger, onClose = viewModel::clearError)
                            }
                        }
                    }
                }

                // The conversation fades out just above the input box.
                if (!colors.overWallpaper && uiState.messages.isNotEmpty()) {
                    Box(
                        Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(24.dp)
                            .background(Brush.verticalGradient(listOf(colors.surface.copy(alpha = 0f), colors.surface))),
                    )
                }

                androidx.compose.animation.AnimatedVisibility(
                    visible = uiState.messages.isNotEmpty() && !isNearBottom,
                    enter = fadeIn(),
                    exit = fadeOut(),
                    modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 8.dp),
                ) {
                    StudioRoundButton(
                        StudioIcons.ArrowDown, "回到底部",
                        {
                            scope.launch {
                                listState.animateScrollToItem((listState.layoutInfo.totalItemsCount - 1).coerceAtLeast(0))
                            }
                        },
                        container = colors.surfaceElevated, outlined = true, size = 40.dp, iconSize = 18.dp,
                    )
                }

                androidx.compose.animation.AnimatedVisibility(
                    visible = uiState.bannerMessage != null,
                    enter = fadeIn() + slideInVertically { -it / 2 },
                    exit = fadeOut() + slideOutVertically { -it / 2 },
                    modifier = Modifier.align(Alignment.TopCenter).padding(top = 12.dp, start = 16.dp, end = 16.dp),
                ) {
                    uiState.bannerMessage?.let { DreaminaFloatingBanner(message = it, onDismiss = viewModel::clearBanner) }
                }
            }

            if (uiState.messages.isEmpty() && !uiState.errorMessage.isNullOrBlank()) {
                StudioNote(
                    uiState.errorMessage!!, modifier = Modifier.padding(start = 16.dp, end = 16.dp, bottom = 10.dp),
                    tone = BadgeTone.Danger, onClose = viewModel::clearError,
                )
            }
            if (uiState.heldDraft != null && !uiState.isStreaming) {
                StudioNote(
                    "上一条没有收到完整回复，已为你保留。",
                    modifier = Modifier.padding(start = 16.dp, end = 16.dp, bottom = 10.dp),
                    actionLabel = if (uiState.draftInput.isNotEmpty() || uiState.attachments.isNotEmpty()) "互换" else "放回",
                    onAction = viewModel::swapHeldDraft,
                    onClose = viewModel::discardHeldDraft,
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
                onOpenAssets = onOpenAssets,
            )
            if (imeVisible) {
                Spacer(Modifier.height(16.dp))
            } else {
                Box(Modifier.padding(top = 16.dp, bottom = 5.dp)) { shell.tabBar() }
            }
        }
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
        StudioDialog(
            title = "切换到「$destination」？",
            text = "还没发送的文字和附件会被放弃，正在进行的上传也会停止。",
            onDismissRequest = { viewModel.finishSwitch(false) },
            dismissText = "保留草稿",
            confirmText = "放弃并切换",
            danger = true,
            onConfirm = { viewModel.finishSwitch(true) },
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

/** Shows that work goes on after the reply, with a way to stop it. */
@Composable
private fun FollowingRow(working: Boolean, stopping: Boolean, onStop: () -> Unit) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth().padding(start = 20.dp, end = 10.dp, top = 6.dp).heightIn(min = 44.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 1.8.dp, color = colors.muted)
        Text(
            text = when {
                stopping -> "正在停止…"
                working -> "正在处理任务"
                else -> "正在跟进任务"
            },
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
            modifier = Modifier.padding(start = 10.dp).weight(1f),
        )
        if (!stopping) {
            Text(
                "停止",
                modifier = Modifier.clip(CircleShape).clickable(onClickLabel = "停止跟进", onClick = onStop)
                    .padding(horizontal = 12.dp, vertical = 9.dp),
                style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                color = colors.ink,
            )
        }
    }
}

/** The open plan stays in reach while the conversation moves on. */
@Composable
private fun PinnedPlanBanner(plan: StudioActionView, onJumpToPlan: () -> Unit) {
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
    Row(
        modifier = Modifier
            .padding(start = 12.dp, end = 12.dp, top = 12.dp)
            .fillMaxWidth()
            .clip(MaterialTheme.shapes.medium)
            .background(colors.surfaceSoft)
            .clickable(onClickLabel = "跳到方案", onClick = onJumpToPlan)
            .height(44.dp)
            .padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = plan.title.ifBlank { "最新制作方案" },
            style = MaterialTheme.typography.bodyMedium,
            color = colors.ink,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        Text(
            statusText, modifier = Modifier.padding(start = 12.dp), style = MaterialTheme.typography.bodySmall,
            color = if (plan.status == "failed") colors.dangerInk else colors.muted,
        )
        Icon(StudioIcons.ChevronRight, contentDescription = null, modifier = Modifier.padding(start = 4.dp).size(16.dp), tint = colors.muted)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DirectorWelcomeState(
    onSelectStarter: (String, DirectorVideoMode?) -> Unit,
    onQuickSend: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val starters: List<Pair<String, () -> Unit>> = listOf<Pair<String, () -> Unit>>(
        "从想法拆分镜" to { onSelectStarter("我想拍一支关于江南水乡的短片，请按我的预设设计分镜。", null) },
        "参考图首尾帧" to {
            onSelectStarter("我想用产品参考图拍一支广告，请为每个镜头设计首帧和尾帧。", DirectorVideoMode.FRAMES2VIDEO)
        },
        "查积分" to { onQuickSend("我还有多少积分？最近都花在哪了？") },
        "查任务进度" to { onQuickSend("我最近的生成任务进度怎么样？") },
    ) + DreaminaShotTemplates.map { template ->
        template.title to {
            onSelectStarter(
                "请按「${template.title}」质感设计分镜：${template.prompt}",
                DirectorVideoMode.FRAMES2VIDEO.takeIf { template.id == "product" },
            )
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize().padding(horizontal = 24.dp), contentAlignment = Alignment.Center) {
        val roomy = maxHeight > 330.dp
        val showStarters = maxHeight > 210.dp
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            if (roomy) {
                StudioLogo(size = 44.dp)
                Spacer(Modifier.height(16.dp))
            }
            Text(
                "你想拍什么？",
                style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Normal),
                color = colors.ink,
            )
            if (showStarters) {
                FlowRow(
                    modifier = Modifier.padding(top = 20.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    starters.forEach { (label, action) -> StudioInnerPill(label, action) }
                }
            }
        }
    }
}

@Composable
private fun DirectorMessageItem(
    message: DirectorUiMessage,
    settled: Boolean,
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
        val reply = message.parts.filterIsInstance<DirectorMessagePart.Text>().joinToString("\n\n") { it.text }.trim()
        if (settled && reply.isNotEmpty()) CopyReplyButton(reply)
    }
}

@Composable
private fun CopyReplyButton(text: String) {
    val colors = DreaminaTheme.colors
    val clipboard = LocalClipboardManager.current
    var copied by remember { mutableStateOf(false) }
    LaunchedEffect(copied) {
        if (copied) {
            delay(1600L)
            copied = false
        }
    }
    Box(
        Modifier.offset(x = (-9).dp).size(36.dp).clip(CircleShape)
            .clickable {
                clipboard.setText(AnnotatedString(text))
                copied = true
            }
            .semantics { contentDescription = if (copied) "已复制" else "复制回复" },
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            if (copied) StudioIcons.Check else StudioIcons.ContentCopy, contentDescription = null,
            modifier = Modifier.size(18.dp), tint = colors.muted,
        )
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
            modifier = Modifier.padding(start = 48.dp).widthIn(max = 440.dp),
            shape = RoundedCornerShape(24.dp),
            color = colors.bubble,
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 11.5.dp),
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
                                                imageVector = StudioIcons.Image,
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
    Column(
        modifier = Modifier.fillMaxWidth().background(colors.surfaceSoft, MaterialTheme.shapes.medium)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Text(notice.title, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium), color = colors.ink)
        notice.lines.forEach { line ->
            Text(line.removePrefix("- ").trimStart(), style = MaterialTheme.typography.bodySmall, color = colors.muted)
        }
    }
}

/** A grey line that opens when tapped. */
@Composable
private fun QuietDisclosure(
    label: String,
    expandable: Boolean,
    busy: Boolean = false,
    color: Color = DreaminaTheme.colors.muted,
    content: @Composable () -> Unit,
) {
    val colors = DreaminaTheme.colors
    var expanded by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .clip(MaterialTheme.shapes.small)
                .clickable(enabled = expandable, onClickLabel = if (expanded) "收起" else "展开") { expanded = !expanded }
                .heightIn(min = 32.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (busy) {
                DreaminaShimmerText(
                    text = label, style = MaterialTheme.typography.bodyMedium,
                    baseColor = colors.muted, highlightColor = colors.ink, active = true,
                )
            } else {
                Text(label, style = MaterialTheme.typography.bodyMedium, color = color, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (expandable) {
                Icon(
                    if (expanded) StudioIcons.ExpandLess else StudioIcons.ExpandMore, contentDescription = null,
                    tint = colors.muted, modifier = Modifier.padding(start = 4.dp).size(16.dp),
                )
            }
        }
        AnimatedVisibility(visible = expanded && expandable, enter = fadeIn() + expandVertically(), exit = fadeOut() + shrinkVertically()) {
            Box(
                Modifier.padding(top = 4.dp).fillMaxWidth().background(colors.surfaceSoft, MaterialTheme.shapes.medium)
                    .padding(horizontal = 14.dp, vertical = 11.dp),
            ) { content() }
        }
    }
}

@Composable
private fun ReasoningAccordion(text: String, isStreaming: Boolean) {
    QuietDisclosure(
        label = if (isStreaming) "正在思考…" else "思考过程",
        expandable = text.isNotBlank(),
        busy = isStreaming,
    ) { Text(text, style = MaterialTheme.typography.bodySmall, color = DreaminaTheme.colors.muted) }
}

@Composable
private fun ClarificationPromptBubble(question: String) {
    Text(question, style = MaterialTheme.typography.bodyLarge, color = DreaminaTheme.colors.ink)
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
    QuietDisclosure(
        label = when {
            running -> "$label…"
            failed -> "${label}失败"
            runsList.isNotEmpty() -> "$label · ${runsList.size} 个任务"
            else -> label
        },
        expandable = hasExpandableDetails && !running,
        busy = running,
        color = if (failed) colors.dangerInk else colors.muted,
    ) {
        Column {
            if (failed && !errorDetail.isNullOrBlank()) {
                Text(errorDetail, style = MaterialTheme.typography.bodySmall, color = colors.dangerInk)
            }
            runsList.forEach { runObj ->
                val runId = (runObj["id"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                val idea = (runObj["idea"] as? JsonPrimitive)?.contentOrNull.orEmpty().ifBlank { "未命名任务" }
                val taskLabel = (runObj["taskLabel"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                val status = (runObj["status"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                val progress = (runObj["progress"] as? JsonPrimitive)?.intOrNull
                val detail = listOfNotNull(
                    taskLabel.takeIf { it.isNotBlank() },
                    (RUN_STATUS_LABELS[status] ?: status).takeIf { it.isNotBlank() },
                    if (status == "generating" && progress != null) "$progress%" else null,
                ).joinToString(" · ")
                if (runId.isNotBlank()) {
                    Row(
                        Modifier.fillMaxWidth().clickable(onClickLabel = "打开任务") { onOpenRun(runId) }.heightIn(min = 48.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(
                                idea, style = MaterialTheme.typography.bodyMedium, color = colors.ink,
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                            )
                            if (detail.isNotBlank()) Text(detail, style = MaterialTheme.typography.bodySmall, color = colors.muted)
                        }
                        Icon(StudioIcons.ChevronRight, contentDescription = null, tint = colors.muted, modifier = Modifier.size(18.dp))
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
                    }.background(colors.muted, CircleShape),
                )
            }
        }
        DreaminaShimmerText(
            text = label,
            style = MaterialTheme.typography.bodyMedium,
            baseColor = colors.muted,
            highlightColor = colors.ink,
            active = motion,
        )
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

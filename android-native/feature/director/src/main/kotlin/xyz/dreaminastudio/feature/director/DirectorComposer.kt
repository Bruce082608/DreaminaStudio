package xyz.dreaminastudio.feature.director

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioFill
import xyz.dreaminastudio.core.designsystem.StudioComposerFrame
import xyz.dreaminastudio.core.designsystem.StudioDialog
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioInnerButton
import xyz.dreaminastudio.core.designsystem.StudioInnerPill
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuDivider
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioSectionTitle
import xyz.dreaminastudio.core.designsystem.StudioStepSlider
import xyz.dreaminastudio.core.model.DirectorClarificationQuestion
import xyz.dreaminastudio.core.model.DirectorContextUsage
import xyz.dreaminastudio.core.model.DirectorExecutionMode
import xyz.dreaminastudio.core.model.DirectorModelAvailability
import xyz.dreaminastudio.core.model.DirectorModelChoice
import xyz.dreaminastudio.core.model.DirectorReasoningEffort
import xyz.dreaminastudio.core.model.DirectorVideoMode
import xyz.dreaminastudio.core.model.StudioContextEstimator
import xyz.dreaminastudio.core.model.UploadedReferenceItem

@Composable
fun DirectorComposer(
    conversationId: String,
    executionMode: DirectorExecutionMode,
    canChangeExecutionMode: Boolean,
    onExecutionModeChange: (String, DirectorExecutionMode) -> Unit,
    draftInput: String,
    attachments: List<UploadedReferenceItem>,
    isStreaming: Boolean,
    directorWorking: Boolean,
    canSend: Boolean,
    reasoningEffort: DirectorReasoningEffort,
    videoMode: DirectorVideoMode,
    modelChoice: DirectorModelChoice,
    modelAvailability: DirectorModelAvailability,
    contextUsage: DirectorContextUsage?,
    activeClarification: DirectorClarificationQuestion?,
    onDraftChange: (String) -> Unit,
    onSend: () -> Unit,
    onStopStreaming: () -> Unit,
    onSelectClarification: (String) -> Unit,
    onUploadUris: (List<Uri>, String?) -> Unit,
    onRemoveAttachment: (String) -> Unit,
    onRetryAttachment: (String) -> Unit,
    onReasoningChange: (DirectorReasoningEffort) -> Unit,
    onVideoModeChange: (DirectorVideoMode) -> Unit,
    onModelChoiceChange: (DirectorModelChoice) -> Unit,
    onOpenContextSheet: () -> Unit,
    onOpenAssets: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val haptic = LocalHapticFeedback.current
    val density = LocalDensity.current
    val imeVisible = WindowInsets.ime.getBottom(density) > 0

    var addOpen by remember { mutableStateOf(false) }
    var settingsOpen by remember { mutableStateOf(false) }
    // The question is bound to the login's ViewModel. Never carry it across a
    // login or a conversation, even if both services reuse the chat ID.
    var modeSheetOpen by remember(conversationId, onExecutionModeChange) { mutableStateOf(false) }
    var writing by remember { mutableStateOf(false) }

    val imagePicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = DirectorViewModel.MAX_ATTACHMENTS),
    ) { uris ->
        if (uris.isNotEmpty()) onUploadUris(uris, "image")
    }

    val videoPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = DirectorViewModel.MAX_ATTACHMENTS),
    ) { uris ->
        if (uris.isNotEmpty()) onUploadUris(uris, "video")
    }

    val audioPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenMultipleDocuments(),
    ) { uris ->
        if (uris.isNotEmpty()) onUploadUris(uris, "audio")
    }

    val computedContext = remember(contextUsage, draftInput) {
        StudioContextEstimator.computeComposerContext(contextUsage, draftInput)
    }
    val remainingChars = DirectorViewModel.MAX_MESSAGE_CHARS - draftInput.length
    val showCharCount = draftInput.length >= (DirectorViewModel.MAX_MESSAGE_CHARS * 0.8).toInt()
    val canAttach = attachments.size < DirectorViewModel.MAX_ATTACHMENTS && !isStreaming
    val expanded = writing || draftInput.isNotEmpty() || attachments.isNotEmpty()
    val auto = executionMode == DirectorExecutionMode.AUTO

    Column(
        modifier = modifier.fillMaxWidth().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (activeClarification != null) {
            ClarificationOptions(
                question = activeClarification,
                enabled = !isStreaming,
                maxHeight = if (imeVisible) 150.dp else 300.dp,
                onSelect = { option ->
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    onSelectClarification(option)
                },
            )
        }
        if (showCharCount) {
            Text(
                text = if (remainingChars < 0) {
                    "超出 ${-remainingChars} 字，最多 ${DirectorViewModel.MAX_MESSAGE_CHARS} 字"
                } else {
                    "${draftInput.length} / ${DirectorViewModel.MAX_MESSAGE_CHARS}"
                },
                modifier = Modifier.fillMaxWidth(),
                textAlign = TextAlign.Center,
                style = MaterialTheme.typography.bodySmall,
                color = if (remainingChars < 0) colors.dangerInk else colors.muted,
            )
        }
        // The spending mode stays in view whether or not the box is open.
        val modePill: @Composable () -> Unit = {
            StudioInnerPill(
                text = if (auto) "全托管" else "先确认",
                onClick = { modeSheetOpen = true },
                description = if (auto) "全托管，可自动扣积分" else "生成前先确认积分",
                strong = auto,
            )
        }
        StudioComposerFrame(
            expanded = expanded,
            header = if (attachments.isEmpty()) {
                null
            } else {
                {
                    LazyRow(
                        contentPadding = PaddingValues(start = 12.dp, end = 12.dp, top = 12.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        items(attachments, key = { it.localKey }) { item ->
                            ComposerAttachmentTile(
                                item = item,
                                modifier = if (motion) Modifier.animateItem() else Modifier,
                                onRemove = { onRemoveAttachment(item.localKey) },
                                onRetry = { onRetryAttachment(item.localKey) },
                            )
                        }
                    }
                }
            },
            leading = {
                Box {
                    StudioInnerButton(StudioIcons.Add, "添加素材", { addOpen = true })
                    StudioMenu(addOpen, { addOpen = false }, offset = DpOffset(2.dp, (-15).dp)) {
                        StudioMenuItem(
                            "图片",
                            {
                                addOpen = false
                                imagePicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                            },
                            icon = StudioIcons.Image, enabled = canAttach,
                            note = if (attachments.isEmpty()) null else "${attachments.size}/${DirectorViewModel.MAX_ATTACHMENTS}",
                        )
                        StudioMenuItem(
                            "视频",
                            {
                                addOpen = false
                                videoPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly))
                            },
                            icon = StudioIcons.Videocam, enabled = canAttach,
                        )
                        StudioMenuItem(
                            "音频",
                            {
                                addOpen = false
                                audioPicker.launch(arrayOf("audio/*"))
                            },
                            icon = StudioIcons.Audiotrack, enabled = canAttach,
                        )
                        StudioMenuItem("资产库", { addOpen = false; onOpenAssets() }, icon = StudioIcons.Collections)
                        StudioMenuDivider()
                        StudioMenuItem("导演设置", { addOpen = false; settingsOpen = true }, icon = StudioIcons.Tune)
                    }
                }
            },
            field = {
                BasicTextField(
                    value = draftInput,
                    onValueChange = onDraftChange,
                    modifier = Modifier
                        .fillMaxWidth()
                        .onFocusChanged { writing = it.isFocused }
                        .semantics { contentDescription = "给 AI 导演发消息" },
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = colors.ink),
                    cursorBrush = SolidColor(colors.ink),
                    maxLines = if (imeVisible && density.fontScale > 1.3f) 3 else 6,
                    decorationBox = { innerField ->
                        Box {
                            if (draftInput.isEmpty()) {
                                Text(
                                    text = when {
                                        activeClarification != null -> "或直接回答"
                                        videoMode == DirectorVideoMode.FRAMES2VIDEO -> "描述首尾帧和运镜"
                                        else -> "描述你想拍的画面"
                                    },
                                    style = MaterialTheme.typography.bodyLarge,
                                    color = colors.faint,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            innerField()
                        }
                    },
                )
            },
            pills = {
                modePill()
                StudioInnerButton(StudioIcons.Tune, "导演设置", { settingsOpen = true })
            },
            trailing = {
                if (expanded) {
                    computedContext?.let { usage ->
                        val warn = usage.omittedTurns > 0 || usage.percent >= 85.0
                        Text(
                            "${usage.percent.toInt()}%",
                            modifier = Modifier.clip(CircleShape).clickable(onClick = onOpenContextSheet)
                                .semantics { contentDescription = "上下文用量 ${usage.percent.toInt()}%" }
                                .padding(horizontal = 6.dp, vertical = 8.dp),
                            style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                            color = if (warn) colors.warmInk else colors.muted,
                        )
                    }
                } else {
                    modePill()
                }
                if (isStreaming) {
                    StudioInnerButton(StudioIcons.StopFilled, "停止回复", onStopStreaming, primary = true)
                } else {
                    StudioInnerButton(
                        StudioIcons.ArrowUp, "发送",
                        {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            onSend()
                        },
                        enabled = canSend, primary = true,
                    )
                }
            },
        )
    }

    if (settingsOpen) {
        DirectorSettingsSheet(
            reasoningEffort = reasoningEffort,
            videoMode = videoMode,
            modelChoice = modelChoice,
            modelAvailability = modelAvailability,
            enabled = !isStreaming && !directorWorking,
            contextPercent = computedContext?.percent?.toInt(),
            onReasoningChange = onReasoningChange,
            onVideoModeChange = onVideoModeChange,
            onModelChoiceChange = onModelChoiceChange,
            onOpenContextSheet = { settingsOpen = false; onOpenContextSheet() },
            onDismiss = { settingsOpen = false },
        )
    }
    if (modeSheetOpen) {
        ExecutionModeSheet(
            mode = executionMode,
            enabled = canChangeExecutionMode,
            onSelect = { onExecutionModeChange(conversationId, it) },
            onDismiss = { modeSheetOpen = false },
        )
    }
}

/** How the director thinks and plans, in the shape of the model sheet. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DirectorSettingsSheet(
    reasoningEffort: DirectorReasoningEffort,
    videoMode: DirectorVideoMode,
    modelChoice: DirectorModelChoice,
    modelAvailability: DirectorModelAvailability,
    enabled: Boolean,
    contextPercent: Int?,
    onReasoningChange: (DirectorReasoningEffort) -> Unit,
    onVideoModeChange: (DirectorVideoMode) -> Unit,
    onModelChoiceChange: (DirectorModelChoice) -> Unit,
    onOpenContextSheet: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "导演设置") {
        Column(Modifier.heightIn(max = 640.dp).verticalScroll(rememberScrollState())) {
            SettingsHeading("分镜方式")
            StudioGroup {
                DirectorVideoMode.entries.forEach { mode ->
                    row(
                        mode.label, subtitle = mode.description, selected = mode == videoMode, enabled = enabled,
                        onClick = { onVideoModeChange(mode) },
                    )
                }
            }
            SettingsHeading("思考深度", reasoningEffort.description)
            StudioStepSlider(
                DirectorReasoningEffort.entries.toList(), reasoningEffort, { it.label },
                { if (enabled) onReasoningChange(it) },
            )
            SettingsHeading("对话模型")
            StudioGroup {
                DirectorModelChoice.entries.forEach { choice ->
                    val locked = choice == DirectorModelChoice.UNCENSORED && !modelAvailability.uncensoredEligible
                    row(
                        choice.label,
                        subtitle = when {
                            choice == DirectorModelChoice.NORMAL -> "默认模型，适合日常创作"
                            locked -> "充值到 Plus 档及以上可用"
                            else -> "对话限制更少"
                        },
                        badge = if (locked) "Plus" else null,
                        selected = choice == modelChoice, enabled = enabled,
                        onClick = { onModelChoiceChange(choice) },
                    )
                }
            }
            Spacer(Modifier.height(20.dp))
            StudioGroup {
                row("上下文占用", value = contextPercent?.let { "$it%" } ?: "暂无", onClick = onOpenContextSheet)
            }
            if (!enabled) {
                Text(
                    "回复或任务进行中，结束后才能改。", modifier = Modifier.padding(start = 13.dp, top = 9.dp),
                    style = MaterialTheme.typography.bodySmall, color = colors.muted,
                )
            }
        }
    }
}

@Composable
private fun SettingsHeading(text: String, note: String? = null) {
    StudioSectionTitle(text, Modifier.padding(start = 13.dp, end = 13.dp)) {
        if (note != null) Text(note, style = MaterialTheme.typography.bodySmall, color = DreaminaTheme.colors.muted, maxLines = 1)
    }
}

/** Who approves the spending: the person each time, or the director by itself. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ExecutionModeSheet(
    mode: DirectorExecutionMode,
    enabled: Boolean,
    onSelect: (DirectorExecutionMode) -> Unit,
    onDismiss: () -> Unit,
) {
    var asking by remember { mutableStateOf(false) }
    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "生成确认") {
        StudioGroup {
            row(
                "先确认", subtitle = "每次生成前，先给你看方案和积分", selected = mode == DirectorExecutionMode.CONFIRM,
                enabled = enabled,
                onClick = {
                    onSelect(DirectorExecutionMode.CONFIRM)
                    onDismiss()
                },
            )
            row(
                "全托管", subtitle = "直接生成并自动扣积分，重试不限次", selected = mode == DirectorExecutionMode.AUTO,
                enabled = enabled,
                onClick = { if (mode == DirectorExecutionMode.AUTO) onDismiss() else asking = true },
            )
        }
        if (!enabled) {
            Text(
                "先发出第一条消息，或等当前回复结束，再来修改。",
                modifier = Modifier.padding(start = 13.dp, end = 13.dp, top = 9.dp),
                style = MaterialTheme.typography.bodySmall,
                color = DreaminaTheme.colors.muted,
            )
        }
    }
    if (asking) {
        StudioDialog(
            title = "为当前对话启用全托管？",
            text = "后续消息可直接生成作品并扣除积分。自动重试总次数不限，每次提交都可能消耗积分。" +
                "导演也可能按指令直接取消任务或删除内容。\n\n" +
                "切换对话后本机恢复确认模式。改回确认不会停止已开始的任务或重试。",
            onDismissRequest = { asking = false },
            dismissText = "保持确认",
            confirmText = "允许自动扣积分",
            onConfirm = {
                asking = false
                onSelect(DirectorExecutionMode.AUTO)
                onDismiss()
            },
        )
    }
}

@Composable
private fun ClarificationOptions(
    question: DirectorClarificationQuestion,
    enabled: Boolean,
    maxHeight: Dp,
    onSelect: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Column(Modifier.fillMaxWidth()) {
        Text(
            question.question, modifier = Modifier.padding(start = 4.dp, end = 4.dp, bottom = 8.dp),
            style = MaterialTheme.typography.bodyMedium, color = colors.muted,
        )
        CompositionLocalProvider(LocalStudioFill provides colors.surfaceSoft) {
            Column(Modifier.heightIn(max = maxHeight).verticalScroll(rememberScrollState())) {
                StudioGroup {
                    question.detailedOptions.forEach { option ->
                        row(
                            option.label, subtitle = option.detail.ifBlank { null }, enabled = enabled,
                            onClick = { onSelect(option.label) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ComposerAttachmentTile(
    item: UploadedReferenceItem,
    onRemove: () -> Unit,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val context = LocalContext.current
    val hasError = !item.error.isNullOrBlank()

    Box(modifier = modifier.size(width = 70.dp, height = 74.dp)) {
        Surface(
            modifier = Modifier
                .fillMaxSize()
                .padding(top = 4.dp, end = 4.dp),
            shape = RoundedCornerShape(12.dp),
            color = colors.surfaceSubtle,
            border = if (hasError) BorderStroke(1.dp, colors.danger) else null,
        ) {
            Box(contentAlignment = Alignment.Center) {
                if (item.mediaType == "image" && !item.localUriString.isNullOrBlank()) {
                    val req = remember(context, item.localUriString, motion) {
                        ImageRequest.Builder(context)
                            .data(Uri.parse(item.localUriString))
                            .crossfade(motion)
                            .build()
                    }
                    SubcomposeAsyncImage(
                        model = req,
                        contentDescription = item.name,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                } else {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.Center,
                        modifier = Modifier.padding(6.dp),
                    ) {
                        Icon(
                            imageVector = when (item.mediaType) {
                                "video" -> StudioIcons.Videocam
                                "audio" -> StudioIcons.Audiotrack
                                else -> StudioIcons.Image
                            },
                            contentDescription = null,
                            tint = colors.muted,
                            modifier = Modifier.size(20.dp),
                        )
                        Spacer(modifier = Modifier.height(2.dp))
                        Text(
                            text = item.name,
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }

                if (item.isUploading) {
                    val progress by animateFloatAsState(
                        targetValue = item.uploadProgress.coerceIn(0.08f, 1f),
                        animationSpec = if (motion) tween(160) else snap(),
                        label = "attachmentUploadProgress",
                    )
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .background(colors.scrimDark),
                        contentAlignment = Alignment.Center,
                    ) {
                        CircularProgressIndicator(
                            progress = { progress },
                            modifier = Modifier.size(24.dp),
                            strokeWidth = 2.4.dp,
                            color = Color.White,
                            trackColor = Color.White.copy(alpha = 0.3f),
                        )
                    }
                } else if (hasError) {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .background(colors.dangerSoft.copy(alpha = 0.88f))
                            .clickable(onClick = onRetry),
                        contentAlignment = Alignment.Center,
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Icon(
                                imageVector = StudioIcons.Refresh,
                                contentDescription = "重试上传",
                                tint = colors.dangerInk,
                                modifier = Modifier.size(18.dp),
                            )
                            Text(
                                text = "重试",
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.dangerInk,
                            )
                        }
                    }
                }
            }
        }

        // Remove button
        Surface(
            onClick = onRemove,
            modifier = Modifier
                .align(Alignment.TopEnd)
                .size(22.dp),
            shape = CircleShape,
            color = colors.ink,
            contentColor = colors.onInk,
        ) {
            Box(contentAlignment = Alignment.Center) {
                Icon(
                    imageVector = StudioIcons.Close,
                    contentDescription = "移除 ${item.name}",
                    modifier = Modifier.size(13.dp),
                )
            }
        }
    }
}


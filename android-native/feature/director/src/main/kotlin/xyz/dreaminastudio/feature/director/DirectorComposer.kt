package xyz.dreaminastudio.feature.director

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.automirrored.rounded.HelpOutline
import androidx.compose.material.icons.outlined.Audiotrack
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.VideoFile
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.MovieCreation
import androidx.compose.material.icons.rounded.Psychology
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Shield
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.studioEntrance
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.DirectorClarificationQuestion
import xyz.dreaminastudio.core.model.DirectorContextUsage
import xyz.dreaminastudio.core.model.DirectorExecutionMode
import xyz.dreaminastudio.core.model.DirectorModelAvailability
import xyz.dreaminastudio.core.model.DirectorModelChoice
import xyz.dreaminastudio.core.model.DirectorReasoningEffort
import xyz.dreaminastudio.core.model.DirectorVideoMode
import xyz.dreaminastudio.core.model.StudioContextEstimator
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import java.util.Locale

@OptIn(
    ExperimentalLayoutApi::class,
    ExperimentalMaterial3Api::class,
    ExperimentalFoundationApi::class,
)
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
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val haptic = LocalHapticFeedback.current
    val density = LocalDensity.current
    val dockPadding = LocalFloatingDockPadding.current
    val imeBottomPx = WindowInsets.ime.getBottom(density)
    val closedDockExtra = with(density) {
        (dockPadding.roundToPx() - imeBottomPx).coerceAtLeast(0).toDp()
    }

    var showAttachmentPickerSheet by remember { mutableStateOf(false) }
    var showQuickToolbar by remember { mutableStateOf(false) }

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
    val controlsEnabled = !isStreaming && !directorWorking

    Box(
        modifier = modifier
            .fillMaxWidth()
            .padding(bottom = closedDockExtra)
            .imePadding(),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            // Bound supplementary content before reserving space for the input.
            Column(
                modifier = Modifier
                    .weight(1f, fill = false)
                    .heightIn(max = if (imeBottomPx > 0) 128.dp else 208.dp)
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (activeClarification != null) {
                    ClarificationChipsCard(
                        question = activeClarification,
                        enabled = !isStreaming,
                        onSelect = { option ->
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            onSelectClarification(option)
                        },
                    )
                }
                if (attachments.isNotEmpty()) {
                    LazyRow(
                        modifier = Modifier.studioEntrance(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        items(attachments, key = { it.localKey }) { item ->
                            ComposerAttachmentTile(
                                item = item,
                                modifier = if (motion) Modifier.animateItem(
                                    fadeInSpec = tween(160),
                                    placementSpec = tween(220),
                                    fadeOutSpec = tween(120),
                                ) else Modifier,
                                onRemove = { onRemoveAttachment(item.localKey) },
                                onRetry = { onRetryAttachment(item.localKey) },
                            )
                        }
                    }
                }
            }
            // Keep the spending mode visible even when the settings row scrolls.
            ExecutionModeControl(conversationId, executionMode, canChangeExecutionMode, onExecutionModeChange)
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    showQuickToolbar = true
                }) {
                    Icon(Icons.Rounded.Tune, "快捷调参", tint = colors.ink, modifier = Modifier.size(22.dp))
                }
                Row(
                    modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState()),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    ReasoningEffortPill(
                        current = reasoningEffort,
                        enabled = controlsEnabled,
                        onSelect = onReasoningChange,
                    )
                    VideoModePill(
                        current = videoMode,
                        enabled = controlsEnabled,
                        onSelect = onVideoModeChange,
                    )
                    ModelChoicePill(
                        current = modelChoice,
                        availability = modelAvailability,
                        enabled = controlsEnabled,
                        onSelect = onModelChoiceChange,
                    )
                }
                ContextUsagePill(
                    percent = computedContext?.percent,
                    omittedTurns = computedContext?.omittedTurns ?: 0,
                    onClick = onOpenContextSheet,
                )
            }

            var focused by remember { mutableStateOf(false) }
            val outline by animateColorAsState(
                targetValue = if (focused) colors.brandLine else colors.line,
                animationSpec = if (motion) tween(180) else snap(),
                label = "composerOutline",
            )
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = MaterialTheme.shapes.extraLarge,
                color = colors.surfaceElevated,
                border = BorderStroke(1.dp, outline),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(6.dp),
                    verticalAlignment = Alignment.Bottom,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    val canAttach = attachments.size < DirectorViewModel.MAX_ATTACHMENTS && !isStreaming
                    IconButton(onClick = { showAttachmentPickerSheet = true }, enabled = canAttach) {
                        val rotation by animateFloatAsState(
                            targetValue = if (motion && showAttachmentPickerSheet) 45f else 0f,
                            animationSpec = if (motion) tween(220) else snap(),
                            label = "attachmentPickerRotation",
                        )
                        Icon(
                            imageVector = Icons.Rounded.Add,
                            contentDescription = "添加参考素材",
                            tint = if (canAttach) colors.ink else colors.faint,
                            modifier = Modifier.graphicsLayer { rotationZ = rotation },
                        )
                    }

                    BasicTextField(
                        value = draftInput,
                        onValueChange = onDraftChange,
                        modifier = Modifier
                            .weight(1f)
                            .onFocusChanged { focused = it.isFocused }
                            .semantics { contentDescription = "给 AI 导演发消息" },
                        textStyle = MaterialTheme.typography.bodyLarge.copy(color = colors.ink),
                        cursorBrush = SolidColor(colors.brand),
                        maxLines = if (imeBottomPx > 0 && density.fontScale > 1.3f) 3 else 5,
                        decorationBox = { innerField ->
                            Box(
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp, max = 148.dp).padding(vertical = 10.dp),
                                contentAlignment = Alignment.CenterStart,
                            ) {
                                if (draftInput.isEmpty()) {
                                    Text(
                                        text = when {
                                            activeClarification != null -> "或直接回答…"
                                            videoMode == DirectorVideoMode.FRAMES2VIDEO -> "描述首尾帧和运镜…"
                                            else -> "描述你想拍的画面…"
                                        },
                                        style = MaterialTheme.typography.bodyLarge,
                                        color = colors.muted,
                                        maxLines = 2,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                                innerField()
                            }
                        },
                    )

                    // Morphing Send / Stop button with tap-to-send & long-press-for-quick-toolbar
                    val buttonActive = isStreaming || canSend
                    val btnBg by animateColorAsState(
                        targetValue = when {
                            isStreaming -> colors.ink
                            canSend -> colors.brand
                            else -> colors.surfaceSubtle
                        },
                        animationSpec = if (motion) tween(180) else snap(),
                        label = "sendBtnBg",
                    )
                    val btnFg by animateColorAsState(
                        targetValue = when {
                            isStreaming -> colors.onInk
                            canSend -> colors.onBrand
                            else -> colors.faint
                        },
                        animationSpec = if (motion) tween(180) else snap(),
                        label = "sendBtnFg",
                    )
                    val sendInteraction = remember { MutableInteractionSource() }
                    val iconScale by animateFloatAsState(
                        targetValue = if (motion && !buttonActive) 0.88f else 1f,
                        animationSpec = if (motion) tween(200) else snap(),
                        label = "sendReadyScale",
                    )

                    Box(
                        modifier = Modifier
                            .size(48.dp)
                            .semantics { contentDescription = if (isStreaming) "停止回复" else "发送" }
                            .tactilePress(enabled = true, interactionSource = sendInteraction)
                            .clip(CircleShape)
                            .background(btnBg)
                            .combinedClickable(
                                interactionSource = sendInteraction,
                                indication = ripple(bounded = true),
                                role = Role.Button,
                                onClickLabel = if (isStreaming) "停止回复" else "发送",
                                onLongClickLabel = "展开快捷导演调参",
                                onClick = {
                                    if (buttonActive) {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                        if (isStreaming) onStopStreaming() else onSend()
                                    }
                                },
                                onLongClick = {
                                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                    showQuickToolbar = !showQuickToolbar
                                },
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        val icon: @Composable (Boolean) -> Unit = { streaming ->
                            Icon(
                                imageVector = if (streaming) Icons.Rounded.Stop else Icons.Rounded.ArrowUpward,
                                contentDescription = null,
                                tint = btnFg,
                                modifier = Modifier.size(24.dp).graphicsLayer {
                                    scaleX = iconScale
                                    scaleY = iconScale
                                },
                            )
                        }
                        if (motion) {
                            AnimatedContent(
                                targetState = isStreaming,
                                contentAlignment = Alignment.Center,
                                transitionSpec = {
                                    (fadeIn(tween(150, 40)) + scaleIn(tween(200), initialScale = 0.65f)) togetherWith
                                        (fadeOut(tween(100)) + scaleOut(tween(120), targetScale = 0.7f))
                                },
                                label = "sendStopIcon",
                            ) { streaming -> icon(streaming) }
                        } else {
                            icon(isStreaming)
                        }
                    }
                }
            }

            if (showCharCount) {
                Text(
                    text = if (remainingChars < 0) {
                        "已超出 ${-remainingChars} 字（上限 ${DirectorViewModel.MAX_MESSAGE_CHARS} 字）"
                    } else {
                        "${draftInput.length} / ${DirectorViewModel.MAX_MESSAGE_CHARS}"
                    },
                    style = MaterialTheme.typography.labelSmall,
                    color = if (remainingChars < 0) colors.dangerInk else colors.muted,
                    modifier = Modifier.padding(horizontal = 6.dp),
                )
            }
        }
    }

    if (showQuickToolbar) {
        DreaminaBottomSheet(
            onDismissRequest = { showQuickToolbar = false },
            title = "导演设置",
        ) {
            QuickDirectorToolbar(
                reasoningEffort = reasoningEffort,
                videoMode = videoMode,
                modelChoice = modelChoice,
                modelAvailability = modelAvailability,
                enabled = controlsEnabled,
                onReasoningChange = onReasoningChange,
                onVideoModeChange = onVideoModeChange,
                onModelChoiceChange = onModelChoiceChange,
            )
        }
    }

    if (showAttachmentPickerSheet) {
        DreaminaBottomSheet(
            onDismissRequest = { showAttachmentPickerSheet = false },
            title = "添加参考素材",
            subtitle = "已选 ${attachments.size} / ${DirectorViewModel.MAX_ATTACHMENTS}",
        ) {
            Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                AttachmentPickerOptionRow(
                    icon = Icons.Outlined.Image,
                    delayMillis = 0,
                    title = "选择参考图片",
                    subtitle = "角色形象、场景风格或首尾帧参考图",
                    onClick = {
                        showAttachmentPickerSheet = false
                        imagePicker.launch(
                            PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                        )
                    },
                )
                AttachmentPickerOptionRow(
                    icon = Icons.Outlined.VideoFile,
                    delayMillis = 40,
                    title = "选择参考视频",
                    subtitle = "运镜、动作节奏或剪辑参考片段",
                    onClick = {
                        showAttachmentPickerSheet = false
                        videoPicker.launch(
                            PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly),
                        )
                    },
                )
                AttachmentPickerOptionRow(
                    icon = Icons.Outlined.Audiotrack,
                    delayMillis = 80,
                    title = "选择参考音频",
                    subtitle = "配乐、人声或音效素材",
                    onClick = {
                        showAttachmentPickerSheet = false
                        audioPicker.launch(arrayOf("audio/*"))
                    },
                )
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun QuickDirectorToolbar(
    reasoningEffort: DirectorReasoningEffort,
    videoMode: DirectorVideoMode,
    modelChoice: DirectorModelChoice,
    modelAvailability: DirectorModelAvailability,
    enabled: Boolean,
    onReasoningChange: (DirectorReasoningEffort) -> Unit,
    onVideoModeChange: (DirectorVideoMode) -> Unit,
    onModelChoiceChange: (DirectorModelChoice) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Column(
        modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("思考深度 · ${reasoningEffort.description}", style = MaterialTheme.typography.bodyMedium, color = colors.muted)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            DirectorReasoningEffort.entries.forEach { effort ->
                DreaminaSelectablePill(
                    selected = reasoningEffort == effort,
                    label = effort.label,
                    enabled = enabled,
                    onClick = { onReasoningChange(effort) },
                )
            }
        }
        Text("分镜模式 · ${videoMode.description}", style = MaterialTheme.typography.bodyMedium, color = colors.muted)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            DirectorVideoMode.entries.forEach { mode ->
                DreaminaSelectablePill(
                    selected = videoMode == mode,
                    label = mode.label,
                    enabled = enabled,
                    onClick = { onVideoModeChange(mode) },
                )
            }
        }
        Text("对话模型", style = MaterialTheme.typography.bodyMedium, color = colors.muted)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            DirectorModelChoice.entries.forEach { choice ->
                val locked = choice == DirectorModelChoice.UNCENSORED && !modelAvailability.uncensoredEligible
                DreaminaSelectablePill(
                    selected = choice == modelChoice,
                    label = if (locked) "${choice.label} (Plus)" else choice.label,
                    enabled = enabled,
                    onClick = { onModelChoiceChange(choice) },
                    leadingContent = {
                        Icon(
                            imageVector = if (locked) Icons.Outlined.Lock else Icons.Rounded.Shield,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    },
                )
            }
        }
    }
}

@Composable
private fun AttachmentPickerOptionRow(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    delayMillis: Int,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier
            .fillMaxWidth()
            .studioEntrance(delayMillis = delayMillis)
            .tactilePress(),
        shape = MaterialTheme.shapes.medium,
        color = Color.Transparent,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 4.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Icon(icon, null, tint = colors.ink, modifier = Modifier.size(24.dp))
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
                )
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ClarificationChipsCard(
    question: DirectorClarificationQuestion,
    enabled: Boolean,
    onSelect: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        modifier = Modifier.fillMaxWidth().studioEntrance(),
        shape = MaterialTheme.shapes.large,
        color = colors.surface,
    ) {
        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.HelpOutline,
                    contentDescription = null,
                    tint = colors.brandInk,
                    modifier = Modifier.size(16.dp),
                )
                Text(
                    text = question.question,
                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.ink,
                )
            }

            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                question.detailedOptions.forEach { opt ->
                    Surface(
                        onClick = { onSelect(opt.label) },
                        enabled = enabled,
                        modifier = Modifier.tactilePress(enabled = enabled),
                        shape = RoundedCornerShape(12.dp),
                        color = colors.surfaceSubtle,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Column(modifier = Modifier.weight(1f, fill = false)) {
                                Text(
                                    text = opt.label,
                                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                    color = colors.ink,
                                )
                                if (opt.detail.isNotBlank()) {
                                    Text(
                                        text = opt.detail,
                                        style = MaterialTheme.typography.labelSmall,
                                        color = colors.muted,
                                    )
                                }
                            }
                            Icon(
                                imageVector = Icons.AutoMirrored.Rounded.ArrowForward,
                                contentDescription = null,
                                tint = colors.brandInk,
                                modifier = Modifier.size(14.dp),
                            )
                        }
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
                                "video" -> Icons.Rounded.Videocam
                                "audio" -> Icons.Rounded.GraphicEq
                                else -> Icons.Outlined.Image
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
                            color = colors.warm,
                            trackColor = colors.surface.copy(alpha = 0.25f),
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
                                imageVector = Icons.Rounded.Refresh,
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
                .size(26.dp),
            shape = CircleShape,
            color = colors.ink,
            contentColor = colors.onInk,
        ) {
            Box(contentAlignment = Alignment.Center) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "移除 ${item.name}",
                    modifier = Modifier.size(16.dp),
                )
            }
        }
    }
}

@Composable
private fun ExecutionModeControl(
    conversationId: String,
    mode: DirectorExecutionMode,
    enabled: Boolean,
    onSelect: (String, DirectorExecutionMode) -> Unit,
) {
    val auto = mode == DirectorExecutionMode.AUTO
    // The callback is bound to the login's ViewModel. Never carry an open
    // consent dialog across a login, even if both services reuse the chat ID.
    var asking by remember(conversationId, mode, enabled, onSelect) { mutableStateOf(false) }
    Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(
            text = if (auto) "全托管 · 可自动扣积分，重试不限次" else "确认 · 生成前先确认积分",
            modifier = Modifier.weight(1f),
            color = if (auto) DreaminaTheme.colors.dangerInk else DreaminaTheme.colors.ink,
            style = MaterialTheme.typography.labelMedium,
        )
        TextButton(
            enabled = enabled,
            onClick = {
                if (auto) onSelect(conversationId, DirectorExecutionMode.CONFIRM) else asking = true
            },
        ) {
            Text(if (auto) "改为确认" else "启用全托管")
        }
    }
    if (asking) {
        AlertDialog(
            onDismissRequest = { asking = false },
            title = { Text("为当前对话启用全托管？") },
            text = {
                Text(
                    "后续消息可直接生成作品并扣除积分。自动重试总次数不限，每次提交都可能消耗积分。" +
                        "导演也可能按指令直接取消任务或删除内容。\n\n" +
                        "切换对话后本机恢复确认模式。改回确认不会停止已开始的任务或重试。",
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    asking = false
                    onSelect(conversationId, DirectorExecutionMode.AUTO)
                }) { Text("允许自动扣积分") }
            },
            dismissButton = { TextButton(onClick = { asking = false }) { Text("保持确认") } },
        )
    }
}

@Composable
private fun ReasoningEffortPill(
    current: DirectorReasoningEffort,
    enabled: Boolean,
    onSelect: (DirectorReasoningEffort) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        CompactOptionPill(
            icon = Icons.Rounded.Psychology,
            label = current.label,
            highlighted = current != DirectorReasoningEffort.HIGH,
            enabled = enabled,
            onClick = { expanded = true },
        )
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = { expanded = false },
            containerColor = DreaminaTheme.colors.surfaceOpaque,
        ) {
            DirectorReasoningEffort.entries.forEach { effort ->
                val selected = effort == current
                DropdownMenuItem(
                    text = {
                        Column {
                            Text(
                                text = effort.label,
                                style = MaterialTheme.typography.labelLarge.copy(
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                ),
                            )
                            Text(
                                text = effort.description,
                                style = MaterialTheme.typography.labelSmall,
                                color = DreaminaTheme.colors.muted,
                            )
                        }
                    },
                    trailingIcon = if (selected) {
                        {
                            Icon(
                                imageVector = Icons.Rounded.Check,
                                contentDescription = null,
                                tint = DreaminaTheme.colors.brandInk,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                    } else {
                        null
                    },
                    onClick = {
                        expanded = false
                        onSelect(effort)
                    },
                )
            }
        }
    }
}

@Composable
private fun VideoModePill(
    current: DirectorVideoMode,
    enabled: Boolean,
    onSelect: (DirectorVideoMode) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        CompactOptionPill(
            icon = Icons.Rounded.MovieCreation,
            label = current.label,
            highlighted = current == DirectorVideoMode.FRAMES2VIDEO,
            enabled = enabled,
            onClick = { expanded = true },
        )
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = { expanded = false },
            containerColor = DreaminaTheme.colors.surfaceOpaque,
        ) {
            DirectorVideoMode.entries.forEach { mode ->
                val selected = mode == current
                DropdownMenuItem(
                    text = {
                        Column {
                            Text(
                                text = mode.label,
                                style = MaterialTheme.typography.labelLarge.copy(
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                ),
                            )
                            Text(
                                text = mode.description,
                                style = MaterialTheme.typography.labelSmall,
                                color = DreaminaTheme.colors.muted,
                            )
                        }
                    },
                    trailingIcon = if (selected) {
                        {
                            Icon(
                                imageVector = Icons.Rounded.Check,
                                contentDescription = null,
                                tint = DreaminaTheme.colors.brandInk,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                    } else {
                        null
                    },
                    onClick = {
                        expanded = false
                        onSelect(mode)
                    },
                )
            }
        }
    }
}

@Composable
private fun ModelChoicePill(
    current: DirectorModelChoice,
    availability: DirectorModelAvailability,
    enabled: Boolean,
    onSelect: (DirectorModelChoice) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        CompactOptionPill(
            icon = Icons.Rounded.Shield,
            label = current.label,
            highlighted = current == DirectorModelChoice.UNCENSORED,
            enabled = enabled,
            onClick = { expanded = true },
        )
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = { expanded = false },
            containerColor = DreaminaTheme.colors.surfaceOpaque,
        ) {
            DirectorModelChoice.entries.forEach { choice ->
                val selected = choice == current
                val locked = choice == DirectorModelChoice.UNCENSORED && !availability.uncensoredEligible
                DropdownMenuItem(
                    text = {
                        Column {
                            Text(
                                text = choice.label,
                                style = MaterialTheme.typography.labelLarge.copy(
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                ),
                            )
                            Text(
                                text = when {
                                    choice == DirectorModelChoice.NORMAL -> "默认模型，适合日常创作"
                                    locked -> "Plus 充值档位及以上可用"
                                    else -> "对话限制更少"
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = DreaminaTheme.colors.muted,
                            )
                        }
                    },
                    trailingIcon = {
                        when {
                            selected -> Icon(
                                imageVector = Icons.Rounded.Check,
                                contentDescription = null,
                                tint = DreaminaTheme.colors.brandInk,
                                modifier = Modifier.size(16.dp),
                            )
                            locked -> Icon(
                                imageVector = Icons.Outlined.Lock,
                                contentDescription = null,
                                tint = DreaminaTheme.colors.muted,
                                modifier = Modifier.size(15.dp),
                            )
                        }
                    },
                    onClick = {
                        expanded = false
                        onSelect(choice)
                    },
                )
            }
        }
    }
}

@Composable
private fun ContextUsagePill(
    percent: Double?,
    omittedTurns: Int,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val label = when {
        percent == null -> "上下文"
        omittedTurns > 0 -> "省略 · ${percent.toInt()}%"
        else -> "${String.format(Locale.US, "%.0f", percent)}%"
    }
    val warn = omittedTurns > 0 || (percent != null && percent >= 85.0)
    Surface(
        onClick = onClick,
        modifier = Modifier.tactilePress().semantics { contentDescription = "上下文用量：$label" },
        shape = MaterialTheme.shapes.medium,
        color = if (warn) colors.warmSoft else Color.Transparent,
    ) {
        Text(
            text = label,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 6.dp),
            style = MaterialTheme.typography.labelMedium.copy(
                fontWeight = FontWeight.Medium,
                fontFeatureSettings = "tnum",
            ),
            color = if (warn) colors.warmInk else colors.muted,
        )
    }
}

@Composable
private fun CompactOptionPill(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    highlighted: Boolean,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = Modifier.tactilePress(enabled = enabled),
        shape = MaterialTheme.shapes.medium,
        color = Color.Transparent,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = when (icon) {
                    Icons.Rounded.Psychology -> "思考深度"
                    Icons.Rounded.MovieCreation -> "分镜模式"
                    else -> "对话模型"
                },
                tint = if (highlighted) colors.brandInk else colors.muted,
                modifier = Modifier.size(17.dp),
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = when {
                    !enabled -> colors.faint
                    highlighted -> colors.brandInk
                    else -> colors.ink
                },
                maxLines = 1,
            )
            Icon(
                imageVector = Icons.Rounded.KeyboardArrowDown,
                contentDescription = null,
                tint = if (highlighted) colors.brandInk else colors.muted,
                modifier = Modifier.size(16.dp),
            )
        }
    }
}

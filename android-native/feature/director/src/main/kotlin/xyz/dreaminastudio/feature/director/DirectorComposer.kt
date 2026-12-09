package xyz.dreaminastudio.feature.director

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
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
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.DirectorClarificationQuestion
import xyz.dreaminastudio.core.model.DirectorContextUsage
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
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            // Interactive clarification question & options row docked above island
            AnimatedVisibility(
                visible = activeClarification != null,
                enter = fadeIn() + expandVertically(),
                exit = fadeOut() + shrinkVertically(),
            ) {
                activeClarification?.let { question ->
                    ClarificationChipsCard(
                        question = question,
                        enabled = !isStreaming,
                        onSelect = { option ->
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            onSelectClarification(option)
                        },
                    )
                }
            }

            // Up-to-9 attachment thumbnail strip docked above island
            AnimatedVisibility(
                visible = attachments.isNotEmpty(),
                enter = fadeIn() + expandVertically(),
                exit = fadeOut() + shrinkVertically(),
            ) {
                LazyRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    contentPadding = PaddingValues(horizontal = 2.dp),
                ) {
                    items(attachments, key = { it.localKey }) { item ->
                        ComposerAttachmentTile(
                            item = item,
                            onRemove = { onRemoveAttachment(item.localKey) },
                            onRetry = { onRetryAttachment(item.localKey) },
                        )
                    }
                }
            }

            // Spring-expandable DSH Go Quick Toolbar (long-press Send or tap Tune chip)
            AnimatedVisibility(
                visible = showQuickToolbar,
                enter = fadeIn(tween(160)) + expandVertically(
                    animationSpec = spring(dampingRatio = 0.78f, stiffness = 420f),
                ),
                exit = fadeOut(tween(120)) + shrinkVertically(
                    animationSpec = spring(dampingRatio = 0.86f, stiffness = 460f),
                ),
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
                    onClose = { showQuickToolbar = false },
                )
            }

            // Compact options pill row above the glass island
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                QuickTuneChip(
                    expanded = showQuickToolbar,
                    onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        showQuickToolbar = !showQuickToolbar
                    },
                )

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

                ContextUsagePill(
                    percent = computedContext?.percent,
                    omittedTurns = computedContext?.omittedTurns ?: 0,
                    onClick = onOpenContextSheet,
                )
            }

            // Floating Frosted Glass Island
            val islandShape = RoundedCornerShape(26.dp)
            DreaminaGlassCard(
                modifier = Modifier
                    .fillMaxWidth()
                    .shadow(
                        elevation = if (colors.isDark) 16.dp else 10.dp,
                        shape = islandShape,
                        ambientColor = Color.Black.copy(alpha = if (colors.isDark) 0.42f else 0.12f),
                        spotColor = colors.brand.copy(alpha = if (draftInput.isNotEmpty() || isStreaming) 0.24f else 0.12f),
                        clip = false,
                    ),
                shape = islandShape,
                containerColor = colors.glassSurfaceStrong,
                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 7.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.Bottom,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    // '+' Attachment button
                    val canAttach = attachments.size < DirectorViewModel.MAX_ATTACHMENTS && !isStreaming
                    Surface(
                        onClick = { showAttachmentPickerSheet = true },
                        enabled = canAttach,
                        modifier = Modifier
                            .size(38.dp)
                            .tactilePress(enabled = canAttach),
                        shape = CircleShape,
                        color = colors.surfaceSubtle,
                        border = BorderStroke(
                            width = 1.dp,
                            brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
                        ),
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(
                                imageVector = Icons.Rounded.Add,
                                contentDescription = "添加参考素材",
                                tint = if (canAttach) colors.ink else colors.faint,
                                modifier = Modifier.size(20.dp),
                            )
                        }
                    }

                    // Multiline input
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .heightIn(min = 38.dp, max = 132.dp)
                            .padding(vertical = 8.dp, horizontal = 4.dp),
                        contentAlignment = Alignment.CenterStart,
                    ) {
                        if (draftInput.isEmpty()) {
                            Text(
                                text = when {
                                    activeClarification != null -> "也可以直接写下你的答案…"
                                    videoMode == DirectorVideoMode.FRAMES2VIDEO -> "描述你想拍的视频，可附上首尾帧参考…"
                                    else -> "描述你想拍的视频，长按发送可调参…"
                                },
                                style = MaterialTheme.typography.bodyMedium,
                                color = colors.faint,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        BasicTextField(
                            value = draftInput,
                            onValueChange = onDraftChange,
                            modifier = Modifier.fillMaxWidth(),
                            textStyle = MaterialTheme.typography.bodyMedium.copy(color = colors.ink),
                            cursorBrush = SolidColor(colors.brand),
                            maxLines = 5,
                        )
                    }

                    // Morphing Send / Stop button with tap-to-send & long-press-for-quick-toolbar
                    val buttonActive = isStreaming || canSend
                    val btnBg by animateColorAsState(
                        targetValue = when {
                            isStreaming -> colors.ink
                            canSend -> colors.ink
                            else -> colors.surfaceSoft
                        },
                        animationSpec = tween(180),
                        label = "sendBtnBg",
                    )
                    val btnFg by animateColorAsState(
                        targetValue = if (buttonActive) colors.onInk else colors.faint,
                        animationSpec = tween(180),
                        label = "sendBtnFg",
                    )
                    val sendInteraction = remember { MutableInteractionSource() }

                    Box(
                        modifier = Modifier
                            .size(38.dp)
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
                        AnimatedContent(
                            targetState = isStreaming,
                            transitionSpec = { fadeIn(tween(150)) togetherWith fadeOut(tween(150)) },
                            label = "sendStopIcon",
                        ) { streaming ->
                            Icon(
                                imageVector = if (streaming) Icons.Rounded.Stop else Icons.Rounded.ArrowUpward,
                                contentDescription = if (streaming) "停止回复" else "发送",
                                tint = btnFg,
                                modifier = Modifier.size(18.dp),
                            )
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

    if (showAttachmentPickerSheet) {
        DreaminaBottomSheet(
            onDismissRequest = { showAttachmentPickerSheet = false },
            title = "添加参考素材",
            subtitle = "每条消息最多附带 ${DirectorViewModel.MAX_ATTACHMENTS} 个素材（已选 ${attachments.size} 个）",
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                AttachmentPickerOptionRow(
                    icon = Icons.Outlined.Image,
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
    onClose: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    DreaminaGlassCard(
        modifier = Modifier
            .fillMaxWidth()
            .shadow(
                elevation = if (colors.isDark) 12.dp else 8.dp,
                shape = RoundedCornerShape(20.dp),
                ambientColor = Color.Black.copy(alpha = if (colors.isDark) 0.35f else 0.10f),
                spotColor = colors.brand.copy(alpha = 0.16f),
                clip = false,
            ),
        shape = RoundedCornerShape(20.dp),
        containerColor = colors.glassSurfaceStrong,
        contentPadding = PaddingValues(12.dp),
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Tune,
                        contentDescription = null,
                        tint = colors.brandInk,
                        modifier = Modifier.size(15.dp),
                    )
                    Text(
                        text = "快捷导演调参",
                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.ink,
                    )
                    Text(
                        text = "· 长按发送随时切换",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }
                Box(
                    modifier = Modifier
                        .size(24.dp)
                        .clip(CircleShape)
                        .background(colors.surfaceSubtle)
                        .clickable(onClick = onClose),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Close,
                        contentDescription = "收起快捷栏",
                        tint = colors.muted,
                        modifier = Modifier.size(14.dp),
                    )
                }
            }

            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = "思考深度 · ${reasoningEffort.description}",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                )
                DreaminaSegmentedControl(
                    options = DirectorReasoningEffort.entries,
                    selected = reasoningEffort,
                    label = { it.label },
                    onSelect = { if (enabled) onReasoningChange(it) },
                )
            }

            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = "视频分镜模式 · ${videoMode.description}",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                )
                DreaminaSegmentedControl(
                    options = DirectorVideoMode.entries,
                    selected = videoMode,
                    label = { it.label },
                    onSelect = { if (enabled) onVideoModeChange(it) },
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = "对话模型",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                )
                Spacer(modifier = Modifier.weight(1f))
                DirectorModelChoice.entries.forEach { choice ->
                    val selected = choice == modelChoice
                    val locked = choice == DirectorModelChoice.UNCENSORED && !modelAvailability.uncensoredEligible
                    DreaminaSelectablePill(
                        selected = selected,
                        label = if (locked) "${choice.label} (Plus)" else choice.label,
                        enabled = enabled,
                        onClick = { onModelChoiceChange(choice) },
                        leadingContent = {
                            Icon(
                                imageVector = if (locked) Icons.Outlined.Lock else Icons.Rounded.Shield,
                                contentDescription = null,
                                modifier = Modifier.size(13.dp),
                            )
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun QuickTuneChip(
    expanded: Boolean,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier.tactilePress(),
        shape = CircleShape,
        color = if (expanded) colors.brandSoft else colors.glassSurface,
        border = BorderStroke(
            width = 1.dp,
            brush = if (expanded) {
                Brush.verticalGradient(listOf(colors.brandLine, colors.brand.copy(alpha = 0.45f)))
            } else {
                Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder))
            },
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 9.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.Tune,
                contentDescription = "快捷调参",
                tint = if (expanded) colors.brandInk else colors.muted,
                modifier = Modifier.size(13.dp),
            )
            Text(
                text = "调参",
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                color = if (expanded) colors.brandInk else colors.ink,
                maxLines = 1,
            )
        }
    }
}

@Composable
private fun AttachmentPickerOptionRow(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier
            .fillMaxWidth()
            .tactilePress(),
        shape = RoundedCornerShape(14.dp),
        color = colors.surfaceSubtle,
        border = BorderStroke(1.dp, colors.line),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Surface(
                modifier = Modifier.size(40.dp),
                shape = RoundedCornerShape(10.dp),
                color = colors.brandSoft,
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = icon,
                        contentDescription = null,
                        tint = colors.brandInk,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.labelSmall,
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
    DreaminaGlassCard(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        containerColor = colors.warmSoft.copy(alpha = if (colors.isDark) 0.72f else 0.86f),
        contentPadding = PaddingValues(12.dp),
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(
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
                        color = colors.glassSurfaceStrong,
                        border = BorderStroke(1.dp, colors.warmLine),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Column {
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
                                tint = colors.warmInk,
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
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val hasError = !item.error.isNullOrBlank()

    Box(modifier = Modifier.size(width = 70.dp, height = 74.dp)) {
        Surface(
            modifier = Modifier
                .fillMaxSize()
                .padding(top = 4.dp, end = 4.dp),
            shape = RoundedCornerShape(12.dp),
            color = colors.surfaceSubtle,
            border = BorderStroke(1.dp, if (hasError) colors.danger else colors.glassBorder),
        ) {
            Box(contentAlignment = Alignment.Center) {
                if (item.mediaType == "image" && !item.localUriString.isNullOrBlank()) {
                    val req = remember(context, item.localUriString) {
                        ImageRequest.Builder(context)
                            .data(Uri.parse(item.localUriString))
                            .crossfade(true)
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
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .background(colors.scrimDark),
                        contentAlignment = Alignment.Center,
                    ) {
                        CircularProgressIndicator(
                            progress = { item.uploadProgress.coerceIn(0.08f, 1f) },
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
                .size(20.dp),
            shape = CircleShape,
            color = colors.ink,
            contentColor = colors.onInk,
        ) {
            Box(contentAlignment = Alignment.Center) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "移除 ${item.name}",
                    modifier = Modifier.size(12.dp),
                )
            }
        }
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
        omittedTurns > 0 -> "已省略 · ${percent.toInt()}%"
        else -> "${String.format(Locale.US, "%.0f", percent)}%"
    }
    val warn = omittedTurns > 0 || (percent != null && percent >= 85.0)
    Surface(
        onClick = onClick,
        modifier = Modifier.tactilePress(),
        shape = CircleShape,
        color = if (warn) colors.warmSoft else colors.glassSurface,
        border = BorderStroke(
            width = 1.dp,
            brush = if (warn) {
                Brush.verticalGradient(listOf(colors.warmLine, colors.warm.copy(alpha = 0.35f)))
            } else {
                Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder))
            },
        ),
    ) {
        Text(
            text = label,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
            style = MaterialTheme.typography.labelSmall.copy(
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
        shape = CircleShape,
        color = if (highlighted) colors.brandSoft else colors.glassSurface,
        border = BorderStroke(
            width = 1.dp,
            brush = if (highlighted) {
                Brush.verticalGradient(listOf(colors.brandLine, colors.brand.copy(alpha = 0.45f)))
            } else {
                Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder))
            },
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 9.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = if (highlighted) colors.brandInk else colors.muted,
                modifier = Modifier.size(13.dp),
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                color = if (highlighted) colors.brandInk else colors.ink,
                maxLines = 1,
            )
            Icon(
                imageVector = Icons.Rounded.KeyboardArrowDown,
                contentDescription = null,
                tint = if (highlighted) colors.brandInk else colors.muted,
                modifier = Modifier.size(13.dp),
            )
        }
    }
}

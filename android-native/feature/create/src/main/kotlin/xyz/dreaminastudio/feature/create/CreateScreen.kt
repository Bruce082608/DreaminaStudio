package xyz.dreaminastudio.feature.create

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AspectRatio
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.HighQuality
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.Toll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import xyz.dreaminastudio.core.designsystem.studioEntrance
import xyz.dreaminastudio.core.designsystem.studioPulse
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaProviderIcon
import xyz.dreaminastudio.core.designsystem.DreaminaRatioIcon
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaShotTemplates
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.ShotTemplateItem
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.MediaKind

private enum class ActiveParamSheet {
    MODEL,
    RATIO,
    RESOLUTION,
    DURATION,
    GENERATE_NUM,
    FOLDER,
}

@Composable
fun CreateScreen(
    viewModel: CreateViewModel,
    onNavigateToTasks: () -> Unit,
    modifier: Modifier = Modifier,
    onOpenAssets: (() -> Unit)? = null,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val colors = DreaminaTheme.colors

    var activeSheet by remember { mutableStateOf<ActiveParamSheet?>(null) }
    var pendingFrameIsFirst by remember { mutableStateOf(true) }

    LaunchedEffect(uiState.bannerMessage) {
        if (!uiState.bannerMessage.isNullOrBlank()) {
            delay(3200L)
            viewModel.dismissBanner()
        }
    }

    val singleImageLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickVisualMedia(),
    ) { uri ->
        if (uri != null) {
            if (uiState.draft.taskType == AgentTaskType.FRAMES2VIDEO.raw) {
                viewModel.uploadFrameUri(uri, isFirstFrame = pendingFrameIsFirst)
            } else {
                viewModel.uploadUris(listOf(uri), expectedKind = "image")
            }
        }
    }

    val multiImageLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = 30),
    ) { uris ->
        if (uris.isNotEmpty()) {
            viewModel.uploadUris(uris, expectedKind = "image")
        }
    }

    val singleVideoLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickVisualMedia(),
    ) { uri ->
        if (uri != null) {
            viewModel.uploadUris(listOf(uri), expectedKind = "video")
        }
    }

    val multiVideoLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = 10),
    ) { uris ->
        if (uris.isNotEmpty()) {
            viewModel.uploadUris(uris, expectedKind = "video")
        }
    }

    val audioLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenMultipleDocuments(),
    ) { uris ->
        if (uris.isNotEmpty()) {
            viewModel.uploadUris(uris, expectedKind = "audio")
        }
    }

    val contract = uiState.contractState.contract
    val taskType = uiState.draft.taskType
    val effectiveModel = uiState.draft.model.ifEmpty {
        contract.defaultTaskModels[taskType].orEmpty()
    }
    val limits = remember(contract, taskType, effectiveModel) {
        CreationEngine.getReferenceLimits(contract, taskType, effectiveModel)
    }
    val allowedModels = remember(contract, taskType, uiState.isAdmin) {
        CreationEngine.getTaskModels(contract, taskType)
            .filter { CreationEngine.isModelVisibleTo(contract, it, uiState.isAdmin) }
    }
    val allowedRatios = remember(contract, taskType, effectiveModel) {
        CreationEngine.getTaskRatios(contract, taskType, effectiveModel)
    }
    val allowedResolutions = remember(contract, taskType, effectiveModel) {
        CreationEngine.getTaskResolutions(contract, taskType, effectiveModel)
    }
    val durationRange = remember(contract, taskType, effectiveModel) {
        CreationEngine.getTaskDurationRange(contract, taskType, effectiveModel)
    }
    val generateNumRange = remember(contract, effectiveModel) {
        CreationEngine.getGenerateNumRange(contract, effectiveModel)
    }
    val customSizeAllowed = taskType in setOf(
        AgentTaskType.TEXT2IMAGE.raw,
        AgentTaskType.IMAGE2IMAGE.raw,
    ) && !CreationEngine.isNovelModel(contract, effectiveModel)

    val showReferenceSection = taskType !in setOf(
        AgentTaskType.TEXT2VIDEO.raw,
        AgentTaskType.TEXT2IMAGE.raw,
    )
    val usePerSegmentPrompts = taskType == AgentTaskType.MULTIFRAME2VIDEO.raw &&
        uiState.imageRefs.size >= 3
    val showPromptCard = taskType != AgentTaskType.IMAGE_UPSCALE.raw && !usePerSegmentPrompts

    val mentionChips = remember(taskType, uiState.imageRefs, uiState.videoRefs, uiState.audioRefs) {
        if (taskType != AgentTaskType.MULTIMODAL2VIDEO.raw) {
            emptyList()
        } else {
            buildList {
                uiState.imageRefs.forEachIndexed { idx, item ->
                    add(
                        MentionChipItem(
                            tag = CreateDraftReducer.buildMentionTag("image", idx + 1),
                            mediaType = "image",
                            name = item.name,
                        ),
                    )
                }
                uiState.videoRefs.forEachIndexed { idx, item ->
                    add(
                        MentionChipItem(
                            tag = CreateDraftReducer.buildMentionTag("video", idx + 1),
                            mediaType = "video",
                            name = item.name,
                        ),
                    )
                }
                uiState.audioRefs.forEachIndexed { idx, item ->
                    add(
                        MentionChipItem(
                            tag = CreateDraftReducer.buildMentionTag("audio", idx + 1),
                            mediaType = "audio",
                            name = item.name,
                        ),
                    )
                }
            }
        }
    }

    val density = LocalDensity.current
    val haptic = LocalHapticFeedback.current
    val floatingDockPadding = LocalFloatingDockPadding.current
    val imeVisible = WindowInsets.ime.getBottom(density) > 0
    Box(
        modifier = modifier
            .fillMaxSize()
            .imePadding(),
    ) {
        Column(
            modifier = Modifier.fillMaxSize().padding(bottom = floatingDockPadding),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Column(
                modifier = Modifier.widthIn(max = 720.dp).fillMaxWidth().weight(1f)
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                StudioHeaderRow(
                    creditBalance = uiState.creditBalance,
                    selectedFolderLabel = uiState.selectedFolderLabel,
                    onOpenFolders = {
                        viewModel.refreshFolders()
                        activeSheet = ActiveParamSheet.FOLDER
                    },
                    onOpenAssets = onOpenAssets,
                )

                DreaminaSegmentedControl(
                    options = listOf(MediaKind.VIDEO, MediaKind.IMAGE),
                    selected = uiState.mediaKind,
                    label = { kind ->
                        if (kind == MediaKind.VIDEO) "视频创作" else "图像创作"
                    },
                    onSelect = viewModel::selectMediaKind,
                    icon = { kind ->
                        Icon(
                            imageVector = if (kind == MediaKind.VIDEO) {
                                Icons.Outlined.Videocam
                            } else {
                                Icons.Outlined.Image
                            },
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    },
                )

                val tasks = CreateDraftReducer.tasksForMediaKind(uiState.mediaKind)
                FlowRow(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    tasks.forEach { task ->
                        val active = task.raw == taskType
                        val ms = if (DreaminaTheme.appearance.enableMotionEffects) 190 else 0
                        val fill by animateColorAsState(
                            if (active) colors.ink else colors.ink.copy(alpha = 0f), tween(ms), label = "taskFill",
                        )
                        val ink by animateColorAsState(
                            if (active) colors.onInk else colors.muted, tween(ms), label = "taskLabel",
                        )
                        Surface(
                            selected = active,
                            modifier = Modifier.tactilePress(),
                            onClick = { viewModel.selectTaskType(task.raw) },
                            shape = RoundedCornerShape(10.dp),
                            color = fill,
                        ) {
                            Text(
                                task.label,
                                modifier = Modifier.padding(horizontal = 7.dp, vertical = 10.dp),
                                style = MaterialTheme.typography.bodySmall,
                                fontWeight = if (active) FontWeight.SemiBold else FontWeight.Medium,
                                color = ink,
                            )
                        }
                    }
                }

                val revealMs = if (DreaminaTheme.appearance.enableMotionEffects) 260 else 0
                AnimatedVisibility(
                    visible = showReferenceSection,
                    enter = expandVertically(tween(revealMs), expandFrom = Alignment.Top) + fadeIn(tween(revealMs)),
                    exit = shrinkVertically(tween(revealMs), shrinkTowards = Alignment.Top) + fadeOut(tween(revealMs / 2)),
                ) {
                    ReferenceMediaSection(
                        taskType = taskType,
                        limits = limits,
                        imageRefs = uiState.imageRefs,
                        videoRefs = uiState.videoRefs,
                        audioRefs = uiState.audioRefs,
                        firstFrameRef = uiState.firstFrameRef,
                        lastFrameRef = uiState.lastFrameRef,
                        transitionPrompts = uiState.draft.transitionPrompts,
                        transitionDurations = uiState.draft.transitionDurations,
                        onPickSingleImage = {
                            singleImageLauncher.launch(
                                PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                            )
                        },
                        onPickMultipleImages = { remaining ->
                            if (remaining <= 1) {
                                singleImageLauncher.launch(
                                    PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                                )
                            } else {
                                multiImageLauncher.launch(
                                    PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                                )
                            }
                        },
                        onPickFirstFrame = {
                            pendingFrameIsFirst = true
                            singleImageLauncher.launch(
                                PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                            )
                        },
                        onPickLastFrame = {
                            pendingFrameIsFirst = false
                            singleImageLauncher.launch(
                                PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                            )
                        },
                        onSwapFrames = viewModel::swapFrames,
                        onPickVideos = { remaining ->
                            if (remaining <= 1) {
                                singleVideoLauncher.launch(
                                    PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly),
                                )
                            } else {
                                multiVideoLauncher.launch(
                                    PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly),
                                )
                            }
                        },
                        onPickAudios = {
                            audioLauncher.launch(arrayOf("audio/*"))
                        },
                        onRemoveReference = viewModel::removeReference,
                        onRetryUpload = viewModel::retryUpload,
                        onMoveMultiframe = viewModel::moveMultiframeImage,
                        onUpdateTransitionPrompt = viewModel::updateTransitionPrompt,
                        onUpdateTransitionDuration = viewModel::updateTransitionDuration,
                        onInsertMention = viewModel::insertMention,
                    )
                }

                if (showPromptCard) {
                    MentionPromptCard(
                        prompt = uiState.draft.prompt,
                        taskType = taskType,
                        onPromptChange = viewModel::updatePrompt,
                        mentionChips = mentionChips,
                    )
                }

                AnimatedVisibility(
                    visible = showPromptCard && uiState.draft.prompt.isBlank(),
                    enter = fadeIn(tween(revealMs)) + expandVertically(tween(revealMs)),
                    exit = fadeOut(tween(revealMs / 2)) + shrinkVertically(tween(revealMs)),
                ) {
                    ShotTemplateStrip(
                        templates = DreaminaShotTemplates,
                        onSelectTemplate = { item ->
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            viewModel.updatePrompt(item.prompt)
                        },
                    )
                }

                if (!uiState.submitError.isNullOrBlank()) {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(16.dp),
                        color = colors.dangerSoft,
                        border = BorderStroke(1.dp, colors.dangerLine),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 14.dp, vertical = 11.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.ErrorOutline,
                                contentDescription = null,
                                modifier = Modifier.size(18.dp),
                                tint = colors.dangerInk,
                            )
                            Text(
                                text = uiState.submitError.orEmpty(),
                                modifier = Modifier.weight(1f),
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.dangerInk,
                            )
                            Surface(
                                onClick = viewModel::dismissSubmitError,
                                shape = CircleShape,
                                color = colors.danger.copy(alpha = 0.12f),
                            ) {
                                Icon(
                                    imageVector = Icons.Rounded.Close,
                                    contentDescription = "关闭提示",
                                    modifier = Modifier
                                        .padding(4.dp)
                                        .size(14.dp),
                                    tint = colors.dangerInk,
                                )
                            }
                        }
                    }
                }

                // Keep all output settings reachable on narrow screens without sideways scrolling.
                FlowRow(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (allowedModels.isNotEmpty()) {
                        val providerKey = CreationEngine.modelProvider(contract, effectiveModel)
                        val providerLabel = CreationEngine.modelProviderGroups
                            .firstOrNull { it.key == providerKey }?.label ?: "即梦"
                        val modelLabel = CreationEngine.modelMenuLabel(contract, taskType, effectiveModel)
                        ParamDockPill(
                            modifier = Modifier.fillMaxWidth(),
                            leadingContent = {
                                DreaminaProviderIcon(
                                    provider = resolveProviderIconKey(providerKey),
                                    size = 15.dp,
                                )
                            },
                            badgeText = providerLabel,
                            label = modelLabel,
                            highlighted = true,
                            onClick = { activeSheet = ActiveParamSheet.MODEL },
                        )
                    }

                    if (allowedRatios.isNotEmpty()) {
                        val isCustomSize = customSizeAllowed &&
                            uiState.draft.width != null && uiState.draft.height != null
                        ParamDockPill(
                            modifier = Modifier.weight(1f),
                            leadingContent = {
                                if (isCustomSize) {
                                    Icon(
                                        imageVector = Icons.Outlined.AspectRatio,
                                        contentDescription = null,
                                        modifier = Modifier.size(15.dp),
                                        tint = colors.ink,
                                    )
                                } else {
                                    DreaminaRatioIcon(
                                        ratio = uiState.draft.ratio.ifEmpty { "16:9" },
                                        color = colors.ink,
                                        size = 15.dp,
                                    )
                                }
                            },
                            label = if (isCustomSize) {
                                "${uiState.draft.width}×${uiState.draft.height}"
                            } else {
                                uiState.draft.ratio.ifEmpty { "画幅" }
                            },
                            onClick = { activeSheet = ActiveParamSheet.RATIO },
                        )
                    }

                    if (allowedResolutions.isNotEmpty()) {
                        ParamDockPill(
                            modifier = Modifier.weight(1f),
                            leadingIcon = Icons.Outlined.HighQuality,
                            label = uiState.draft.resolution.uppercase().ifEmpty { "分辨率" },
                            onClick = { activeSheet = ActiveParamSheet.RESOLUTION },
                        )
                    }

                    if (durationRange != null) {
                        ParamDockPill(
                            modifier = Modifier.weight(1f),
                            leadingIcon = Icons.Outlined.Schedule,
                            label = "${uiState.draft.duration ?: 5}s",
                            onClick = { activeSheet = ActiveParamSheet.DURATION },
                        )
                    } else if (taskType == AgentTaskType.MULTIFRAME2VIDEO.raw &&
                        uiState.draft.transitionDurations.isNotEmpty()
                    ) {
                        val totalSec = uiState.draft.transitionDurations.sum().roundToInt()
                        ParamDockPill(
                            modifier = Modifier.weight(1f),
                            leadingIcon = Icons.Outlined.Schedule,
                            label = "总 ${totalSec}s",
                            onClick = {},
                            enabled = false,
                        )
                    }

                    if (taskType in setOf(
                            AgentTaskType.TEXT2IMAGE.raw,
                            AgentTaskType.IMAGE2IMAGE.raw,
                        )
                    ) {
                        ParamDockPill(
                            modifier = Modifier.weight(1f),
                            leadingIcon = Icons.Outlined.Collections,
                            label = "${uiState.draft.generateNum} 张",
                            onClick = { activeSheet = ActiveParamSheet.GENERATE_NUM },
                        )
                    }
                }
            }

            Column(
                modifier = Modifier.fillMaxWidth().background(colors.dockBg.copy(alpha = 0.98f)),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                HorizontalDivider(color = colors.lineSoft)
                Row(
                    modifier = Modifier
                        .widthIn(max = 720.dp).fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = if (imeVisible) 6.dp else 12.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .padding(end = 12.dp),
                    ) {
                        if (uiState.validationError.isEmpty()) {
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(
                                    text = if (uiState.estimatedCredits != null) {
                                        "预计 ${uiState.estimatedCredits} 积分"
                                    } else {
                                        "暂无报价"
                                    },
                                    style = MaterialTheme.typography.titleSmall.copy(
                                        fontWeight = FontWeight.SemiBold,
                                    ),
                                    color = colors.ink,
                                )
                                if (!uiState.creditYuanText.isNullOrBlank()) {
                                    Text(
                                        text = uiState.creditYuanText.orEmpty(),
                                        style = MaterialTheme.typography.labelMedium,
                                        color = colors.goldWarm,
                                    )
                                }
                            }
                            val insufficient = uiState.estimatedCredits != null &&
                                uiState.creditBalance < (uiState.estimatedCredits ?: 0)
                            Text(
                                text = if (insufficient) {
                                    "当前积分不足（剩余 ${uiState.creditBalance}）"
                                } else {
                                    "${CreationEngine.taskLabel(taskType)} · ${uiState.selectedFolderLabel}"
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = if (insufficient) colors.danger else colors.muted,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        } else {
                            Text(
                                text = uiState.validationError,
                                style = MaterialTheme.typography.labelMedium.copy(
                                    fontWeight = FontWeight.Medium,
                                ),
                                color = if (uiState.isUploadingAny) colors.brandInk else colors.muted,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }

                    DreaminaPrimaryButton(
                        text = when {
                            uiState.isSubmitting -> "提交中…"
                            uiState.isUploadingAny -> "上传中…"
                            else -> "立即生成"
                        },
                        onClick = viewModel::submit,
                        enabled = uiState.canSubmit,
                        modifier = Modifier.studioPulse(uiState.canSubmit),
                        loading = uiState.isSubmitting,
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Rounded.AutoAwesome,
                                contentDescription = null,
                                modifier = Modifier.size(17.dp),
                            )
                        },
                    )
                }
            }
        }

        // Floating Submission Success Banner
        AnimatedVisibility(
            visible = uiState.successRunId != null,
            enter = slideInVertically(initialOffsetY = { -it }) + fadeIn(),
            exit = slideOutVertically(targetOffsetY = { -it }) + fadeOut(),
            modifier = Modifier
                .align(Alignment.TopCenter)
                .padding(horizontal = 16.dp, vertical = 14.dp),
        ) {
            DreaminaFloatingBanner(
                message = "已提交生成",
                actionLabel = "查看进度 →",
                onAction = {
                    viewModel.dismissSuccessBanner()
                    onNavigateToTasks()
                },
                onDismiss = viewModel::dismissSuccessBanner,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Rounded.CheckCircle,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                },
            )
        }

        // Floating Handoff / Status Banner
        AnimatedVisibility(
            visible = uiState.successRunId == null && !uiState.bannerMessage.isNullOrBlank(),
            enter = slideInVertically(initialOffsetY = { -it }) + fadeIn(),
            exit = slideOutVertically(targetOffsetY = { -it }) + fadeOut(),
            modifier = Modifier
                .align(Alignment.TopCenter)
                .padding(horizontal = 16.dp, vertical = 14.dp),
        ) {
            DreaminaFloatingBanner(
                message = uiState.bannerMessage.orEmpty(),
                onDismiss = viewModel::dismissBanner,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Rounded.CheckCircle,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                },
            )
        }
    }

    // Bottom Parameter Sheets
    when (activeSheet) {
        ActiveParamSheet.MODEL -> {
            ModelChannelPickerSheet(
                contract = contract,
                availability = uiState.contractState.availability,
                taskType = taskType,
                selectedModel = effectiveModel,
                isAdmin = uiState.isAdmin,
                onSelectModel = viewModel::selectModel,
                onDismiss = { activeSheet = null },
            )
        }

        ActiveParamSheet.RATIO -> {
            RatioPickerSheet(
                allowedRatios = allowedRatios,
                selectedRatio = uiState.draft.ratio,
                customSizeAllowed = customSizeAllowed,
                customSizeLimit = contract.customSizeLimits[uiState.draft.resolution],
                currentWidth = uiState.draft.width,
                currentHeight = uiState.draft.height,
                resolution = uiState.draft.resolution,
                onSelectRatio = viewModel::selectRatio,
                onApplyCustomSize = { w, h -> viewModel.setCustomSize(w, h) },
                onClearCustomSize = viewModel::clearCustomSize,
                onDismiss = { activeSheet = null },
            )
        }

        ActiveParamSheet.RESOLUTION -> {
            ResolutionPickerSheet(
                allowedResolutions = allowedResolutions,
                selectedResolution = uiState.draft.resolution,
                onSelectResolution = viewModel::selectResolution,
                onDismiss = { activeSheet = null },
            )
        }

        ActiveParamSheet.DURATION -> {
            val range = durationRange ?: 4..15
            DurationPickerSheet(
                durationRange = range,
                currentDuration = uiState.draft.duration ?: range.first,
                onSelectDuration = viewModel::updateDuration,
                onDismiss = { activeSheet = null },
            )
        }

        ActiveParamSheet.GENERATE_NUM -> {
            GenerateNumPickerSheet(
                range = generateNumRange,
                currentNum = uiState.draft.generateNum,
                onSelectNum = viewModel::updateGenerateNum,
                onDismiss = { activeSheet = null },
            )
        }

        ActiveParamSheet.FOLDER -> {
            FolderPickerSheet(
                folders = uiState.folders,
                selectedFolderKey = uiState.draft.folderKey,
                unfiledKey = uiState.unfiledKey,
                isLoading = uiState.isLoadingFolders,
                isCreating = uiState.isCreatingFolder,
                folderError = uiState.folderError,
                onSelectFolder = viewModel::selectFolder,
                onCreateFolder = viewModel::createFolder,
                onRefresh = viewModel::refreshFolders,
                onDismiss = { activeSheet = null },
            )
        }

        null -> Unit
    }
}

@Composable
private fun StudioHeaderRow(
    creditBalance: Int,
    selectedFolderLabel: String,
    onOpenFolders: () -> Unit,
    onOpenAssets: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("创作", style = MaterialTheme.typography.headlineMedium, color = colors.ink)
        Surface(
            onClick = onOpenFolders,
            modifier = Modifier.weight(1f),
            color = Color.Transparent,
            shape = RoundedCornerShape(10.dp),
        ) {
            androidx.compose.foundation.layout.BoxWithConstraints {
                val compact = maxWidth < 108.dp
                Row(
                    modifier = Modifier.padding(horizontal = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Icon(
                        Icons.Outlined.Folder,
                        if (compact) "选择文件夹，当前为$selectedFolderLabel" else "选择文件夹",
                        Modifier.size(if (compact) 22.dp else 18.dp),
                        tint = colors.muted,
                    )
                    if (!compact) {
                        Text(
                            selectedFolderLabel, modifier = Modifier.weight(1f, fill = false),
                            style = MaterialTheme.typography.bodySmall, color = colors.muted,
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                        )
                        Icon(Icons.Rounded.KeyboardArrowDown, null, Modifier.size(16.dp), tint = colors.muted)
                    }
                }
            }
        }
        if (onOpenAssets != null) {
            IconButton(onClick = onOpenAssets) {
                Icon(Icons.Outlined.Collections, "资产库", tint = colors.ink)
            }
        }
        Icon(Icons.Rounded.Toll, "积分余额", Modifier.size(18.dp), tint = colors.goldWarm)
        Text("$creditBalance", style = MaterialTheme.typography.titleSmall, color = colors.ink)
    }
}

@Composable
private fun ShotTemplateStrip(
    templates: List<ShotTemplateItem>,
    onSelectTemplate: (ShotTemplateItem) -> Unit,
    modifier: Modifier = Modifier,
) {
    if (templates.isEmpty()) return
    val colors = DreaminaTheme.colors

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("灵感模板", style = MaterialTheme.typography.titleMedium, color = colors.ink)
            Text(
                text = "${templates.size} 款",
                style = MaterialTheme.typography.labelMedium,
                color = colors.muted,
            )
        }

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            templates.forEachIndexed { index, item ->
                ShotTemplateCard(
                    delayMillis = 40 + 50 * index,
                    item = item,
                    onClick = { onSelectTemplate(item) },
                )
            }
        }
    }
}

@Composable
private fun ShotTemplateCard(
    delayMillis: Int,
    item: ShotTemplateItem,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val cardShape = RoundedCornerShape(14.dp)

    Surface(
        onClick = onClick,
        modifier = Modifier
            .width(150.dp)
            .height(138.dp)
            .studioEntrance(delayMillis)
            .tactilePress(),
        shape = cardShape,
        color = colors.surfaceSubtle,
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            Image(
                painter = painterResource(id = item.imageRes),
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )

            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.verticalGradient(
                            0.0f to Color.Transparent,
                            0.33f to Color.Transparent,
                            1f to Color(0xE009090B),
                        ),
                    ),
            )

            Column(Modifier.align(Alignment.BottomStart).padding(12.dp)) {
                Text(item.title, style = MaterialTheme.typography.titleSmall, color = Color.White)
                Text(
                    item.subtitle, style = MaterialTheme.typography.labelSmall,
                    color = Color.White.copy(alpha = 0.9f),
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun ParamDockPill(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    leadingIcon: androidx.compose.ui.graphics.vector.ImageVector? = null,
    leadingContent: (@Composable () -> Unit)? = null,
    badgeText: String? = null,
    highlighted: Boolean = false,
    enabled: Boolean = true,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.tactilePress(enabled = enabled),
        shape = RoundedCornerShape(12.dp),
        color = if (highlighted) colors.glassSurfaceStrong else colors.surface,
    ) {
        Row(
            modifier = Modifier.heightIn(min = 44.dp).padding(horizontal = 10.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            if (leadingContent != null) {
                leadingContent()
            } else if (leadingIcon != null) {
                Icon(
                    imageVector = leadingIcon,
                    contentDescription = null,
                    modifier = Modifier.size(14.dp),
                    tint = if (highlighted) colors.brandInk else colors.muted,
                )
            }
            if (!badgeText.isNullOrBlank()) {
                Text(badgeText, style = MaterialTheme.typography.bodySmall, color = colors.muted)
            }
            Text(
                text = label,
                modifier = (if (highlighted) Modifier.weight(1f) else Modifier).studioPulse(label),
                style = MaterialTheme.typography.titleSmall.copy(
                    fontWeight = if (highlighted) FontWeight.SemiBold else FontWeight.Medium,
                ),
                color = if (highlighted) colors.brandInk else colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (enabled) {
                Icon(
                    imageVector = Icons.Rounded.KeyboardArrowDown,
                    contentDescription = null,
                    modifier = Modifier.size(14.dp),
                    tint = if (highlighted) colors.brandInk else colors.muted,
                )
            }
        }
    }
}

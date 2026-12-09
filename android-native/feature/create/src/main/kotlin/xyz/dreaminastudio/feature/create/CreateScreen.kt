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
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.material.icons.outlined.AutoAwesome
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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.DreaminaAmbientBackdrop
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaProgressiveBottomVeil
import xyz.dreaminastudio.core.designsystem.DreaminaProgressiveTopBar
import xyz.dreaminastudio.core.designsystem.DreaminaProviderIcon
import xyz.dreaminastudio.core.designsystem.DreaminaRatioIcon
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaShotTemplates
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.ShotTemplateItem
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.MediaKind
import kotlin.math.roundToInt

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
    val appearance = DreaminaTheme.appearance
    val floatingDockPadding = LocalFloatingDockPadding.current
    val imeVisible = WindowInsets.ime.getBottom(density) > 0
    val dockBottomClearance = if (imeVisible) 8.dp else floatingDockPadding + 10.dp

    var topBarHeightPx by remember { mutableIntStateOf(0) }
    var bottomDockHeightPx by remember { mutableIntStateOf(0) }
    val topBarHeightDp = if (topBarHeightPx > 0) {
        with(density) { topBarHeightPx.toDp() }
    } else {
        72.dp
    }
    val bottomDockHeightDp = if (bottomDockHeightPx > 0) {
        with(density) { bottomDockHeightPx.toDp() }
    } else {
        146.dp + dockBottomClearance
    }

    Box(
        modifier = modifier
            .fillMaxSize()
            .imePadding(),
    ) {
        DreaminaAmbientBackdrop(
            appearance = appearance,
            modifier = Modifier.fillMaxSize(),
        )

        // Scrollable Studio Workspace (scrolls seamlessly behind progressive top bar & floating dock)
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 18.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Spacer(modifier = Modifier.height(topBarHeightDp))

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
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                tasks.forEach { task ->
                    DreaminaSelectablePill(
                        selected = task.raw == taskType,
                        label = task.label,
                        onClick = { viewModel.selectTaskType(task.raw) },
                    )
                }
            }

            if (showReferenceSection) {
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
                enter = fadeIn() + expandVertically(),
                exit = fadeOut() + shrinkVertically(),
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

            Spacer(modifier = Modifier.height(bottomDockHeightDp + 12.dp))
        }

        // Progressive Frosted Top Header
        DreaminaProgressiveTopBar(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .onSizeChanged { topBarHeightPx = it.height },
            contentPadding = PaddingValues(start = 18.dp, end = 18.dp, top = 12.dp, bottom = 16.dp),
        ) {
            StudioHeaderRow(
                taskType = taskType,
                creditBalance = uiState.creditBalance,
                selectedFolderLabel = uiState.selectedFolderLabel,
                onOpenFolders = {
                    viewModel.refreshFolders()
                    activeSheet = ActiveParamSheet.FOLDER
                },
                onOpenAssets = onOpenAssets,
            )
        }

        // Floating Frosted Glass Parameter & CTA Island over Progressive Bottom Veil
        Box(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .onSizeChanged { bottomDockHeightPx = it.height },
        ) {
            DreaminaProgressiveBottomVeil(
                modifier = Modifier.matchParentSize(),
            )

            val islandShape = RoundedCornerShape(24.dp)
            DreaminaGlassCard(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(
                        start = 14.dp,
                        end = 14.dp,
                        top = 18.dp,
                        bottom = dockBottomClearance,
                    )
                    .shadow(
                        elevation = if (colors.isDark) 16.dp else 12.dp,
                        shape = islandShape,
                        ambientColor = Color.Black.copy(alpha = if (colors.isDark) 0.40f else 0.12f),
                        spotColor = colors.brand.copy(alpha = if (colors.isDark) 0.22f else 0.16f),
                        clip = false,
                    ),
                shape = islandShape,
                containerColor = colors.glassSurfaceStrong,
                contentPadding = PaddingValues(0.dp),
            ) {
                // Tactile Parameter Pills Row
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState())
                        .padding(horizontal = 12.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (allowedModels.isNotEmpty()) {
                        val providerKey = CreationEngine.modelProvider(contract, effectiveModel)
                        val providerLabel = CreationEngine.modelProviderGroups
                            .firstOrNull { it.key == providerKey }?.label ?: "即梦"
                        val modelLabel = CreationEngine.modelMenuLabel(contract, taskType, effectiveModel)
                        ParamDockPill(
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
                            leadingIcon = Icons.Outlined.HighQuality,
                            label = uiState.draft.resolution.uppercase().ifEmpty { "分辨率" },
                            onClick = { activeSheet = ActiveParamSheet.RESOLUTION },
                        )
                    }

                    if (durationRange != null) {
                        ParamDockPill(
                            leadingIcon = Icons.Outlined.Schedule,
                            label = "${uiState.draft.duration ?: 5}s",
                            onClick = { activeSheet = ActiveParamSheet.DURATION },
                        )
                    } else if (taskType == AgentTaskType.MULTIFRAME2VIDEO.raw &&
                        uiState.draft.transitionDurations.isNotEmpty()
                    ) {
                        val totalSec = uiState.draft.transitionDurations.sum().roundToInt()
                        ParamDockPill(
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
                            leadingIcon = Icons.Outlined.Collections,
                            label = "${uiState.draft.generateNum} 张",
                            onClick = { activeSheet = ActiveParamSheet.GENERATE_NUM },
                        )
                    }
                }

                HorizontalDivider(thickness = 0.6.dp, color = colors.lineSoft)

                // Hero Generate Row
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 14.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .padding(end = 12.dp),
                    ) {
                        if (uiState.validationError.isEmpty()) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Text(
                                    text = if (uiState.estimatedCredits != null) {
                                        "预计 ${uiState.estimatedCredits} 积分"
                                    } else {
                                        "配置就绪"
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
                                color = if (uiState.isUploadingAny) colors.brandInk else colors.warmInk,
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
    taskType: String,
    creditBalance: Int,
    selectedFolderLabel: String,
    onOpenFolders: () -> Unit,
    onOpenAssets: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    val frostedPillBorder = BorderStroke(
        width = 0.8.dp,
        brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
    )
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = "创作",
                style = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.SemiBold),
                color = colors.ink,
            )
            Text(
                text = CreateDraftReducer.taskShortDescription(taskType),
                style = MaterialTheme.typography.labelSmall,
                color = colors.muted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }

        Row(
            horizontalArrangement = Arrangement.spacedBy(7.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (onOpenAssets != null) {
                Surface(
                    onClick = onOpenAssets,
                    modifier = Modifier
                        .size(34.dp)
                        .tactilePress(),
                    shape = CircleShape,
                    color = colors.glassSurfaceStrong,
                    border = frostedPillBorder,
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Outlined.Collections,
                            contentDescription = "资产库",
                            modifier = Modifier.size(16.dp),
                            tint = colors.ink,
                        )
                    }
                }
            }
            Surface(
                onClick = onOpenFolders,
                modifier = Modifier.tactilePress(),
                shape = CircleShape,
                color = colors.glassSurfaceStrong,
                border = frostedPillBorder,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Folder,
                        contentDescription = "选择文件夹",
                        modifier = Modifier.size(14.dp),
                        tint = colors.muted,
                    )
                    Text(
                        text = selectedFolderLabel,
                        modifier = Modifier.widthIn(max = 96.dp),
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Icon(
                        imageVector = Icons.Rounded.KeyboardArrowDown,
                        contentDescription = null,
                        modifier = Modifier.size(14.dp),
                        tint = colors.muted,
                    )
                }
            }

            // Luminous Gold / Indigo Credit Balance Pill
            Box(
                modifier = Modifier
                    .clip(CircleShape)
                    .background(
                        Brush.horizontalGradient(
                            colors = listOf(
                                colors.goldSoft.copy(alpha = 0.95f),
                                colors.brandSoft.copy(alpha = 0.88f),
                            ),
                        ),
                    )
                    .border(
                        width = 0.9.dp,
                        brush = Brush.linearGradient(
                            colors = listOf(colors.warmLine, colors.brandLine),
                        ),
                        shape = CircleShape,
                    ),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Toll,
                        contentDescription = "积分余额",
                        modifier = Modifier.size(14.dp),
                        tint = colors.goldWarm,
                    )
                    Text(
                        text = "$creditBalance",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.warmInk,
                    )
                }
            }
        }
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
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.AutoAwesome,
                    contentDescription = null,
                    modifier = Modifier.size(14.dp),
                    tint = colors.brandInk,
                )
                Text(
                    text = "灵感拍摄模板",
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.muted,
                )
            }
            Text(
                text = "轻点填入提示词",
                style = MaterialTheme.typography.labelSmall,
                color = colors.faint,
            )
        }

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            templates.forEach { item ->
                ShotTemplateCard(
                    item = item,
                    onClick = { onSelectTemplate(item) },
                )
            }
        }
    }
}

@Composable
private fun ShotTemplateCard(
    item: ShotTemplateItem,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val cardShape = RoundedCornerShape(18.dp)

    Surface(
        onClick = onClick,
        modifier = Modifier
            .width(152.dp)
            .height(108.dp)
            .tactilePress(),
        shape = cardShape,
        color = colors.surfaceSubtle,
        shadowElevation = if (colors.isDark) 4.dp else 2.dp,
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            Image(
                painter = painterResource(id = item.imageRes),
                contentDescription = item.title,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )

            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.verticalGradient(
                            0.0f to Color.Transparent,
                            0.45f to Color.Transparent,
                            1.0f to Color(0xA609090B),
                        ),
                    ),
            )

            // Frosted bottom caption pill
            Surface(
                modifier = Modifier
                    .align(Alignment.BottomStart)
                    .fillMaxWidth()
                    .padding(7.dp),
                shape = RoundedCornerShape(12.dp),
                color = Color(0x9E141418),
                border = BorderStroke(0.6.dp, Color.White.copy(alpha = 0.24f)),
            ) {
                Column(
                    modifier = Modifier.padding(horizontal = 9.dp, vertical = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(1.dp),
                ) {
                    Text(
                        text = item.title,
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = Color.White,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = item.subtitle,
                        style = MaterialTheme.typography.labelSmall.copy(
                            color = Color.White.copy(alpha = 0.78f),
                        ),
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }

            // Ultra-thin specular inner highlight
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .border(
                        width = 0.6.dp,
                        brush = Brush.verticalGradient(
                            colors = listOf(colors.glassHighlight, Color.White.copy(alpha = 0.16f)),
                        ),
                        shape = cardShape,
                    ),
            )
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
        shape = CircleShape,
        color = if (highlighted) colors.brandSoft else colors.surfaceSubtle.copy(alpha = 0.85f),
        border = BorderStroke(
            width = 0.8.dp,
            color = if (highlighted) colors.brandLine else colors.glassBorder,
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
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
                Surface(
                    shape = CircleShape,
                    color = colors.brand.copy(alpha = 0.14f),
                ) {
                    Text(
                        text = badgeText,
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.dp),
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.brandInk,
                    )
                }
            }
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium.copy(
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

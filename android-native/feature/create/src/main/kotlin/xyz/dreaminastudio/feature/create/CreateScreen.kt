package xyz.dreaminastudio.feature.create

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.time.LocalTime
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioBarAction
import xyz.dreaminastudio.core.designsystem.StudioComposerFrame
import xyz.dreaminastudio.core.designsystem.StudioHomeRing
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioInnerButton
import xyz.dreaminastudio.core.designsystem.StudioInnerPill
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuButton
import xyz.dreaminastudio.core.designsystem.StudioMenuDivider
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioMorph
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.StudioPage
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.designsystem.StudioReveal
import xyz.dreaminastudio.core.designsystem.StudioSplitActions
import xyz.dreaminastudio.core.designsystem.StudioSwap
import xyz.dreaminastudio.core.designsystem.studioAboveTabBar
import xyz.dreaminastudio.core.designsystem.studioFadeOut
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.MediaKind

/** Sheets open on top of each other: closing a picker returns to the settings it came from. */
private enum class CreateSheet { SETTINGS, MODE, MODEL, RATIO, FOLDER, TEMPLATES }

@Composable
fun CreateScreen(
    viewModel: CreateViewModel,
    userName: String,
    onNavigateToTasks: () -> Unit,
    onOpenAssets: () -> Unit,
    onOpenInspiration: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val colors = DreaminaTheme.colors

    val sheets = remember { mutableStateListOf<CreateSheet>() }
    fun open(sheet: CreateSheet) {
        if (sheet == CreateSheet.FOLDER) viewModel.refreshFolders()
        if (sheet !in sheets) sheets += sheet
    }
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
                viewModel.makeRoomForImages(uiState, 1)
                viewModel.uploadUris(listOf(uri), expectedKind = "image")
            }
        }
    }

    val multiImageLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = 30),
    ) { uris ->
        if (uris.isNotEmpty()) {
            viewModel.makeRoomForImages(uiState, uris.size)
            viewModel.uploadUris(uris, expectedKind = "image")
        }
    }

    val singleVideoLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickVisualMedia(),
    ) { uri ->
        if (uri != null) {
            viewModel.makeRoomForMedia(uiState)
            viewModel.uploadUris(listOf(uri), expectedKind = "video")
        }
    }

    val multiVideoLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(maxItems = 10),
    ) { uris ->
        if (uris.isNotEmpty()) {
            viewModel.makeRoomForMedia(uiState)
            viewModel.uploadUris(uris, expectedKind = "video")
        }
    }

    val audioLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenMultipleDocuments(),
    ) { uris ->
        if (uris.isNotEmpty()) {
            viewModel.makeRoomForMedia(uiState)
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
                uiState.imageRefs.forEach { item ->
                    add(
                        MentionChipItem(
                            tag = "@" + item.imageRole,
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

    val imageOnly = PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)
    val videoOnly = PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly)
    val pickImages: (Int) -> Unit = { remaining ->
        if (remaining <= 1) singleImageLauncher.launch(imageOnly) else multiImageLauncher.launch(imageOnly)
    }
    val pickVideos: (Int) -> Unit = { remaining ->
        if (remaining <= 1) singleVideoLauncher.launch(videoOnly) else multiVideoLauncher.launch(videoOnly)
    }
    val pickFrame: (Boolean) -> Unit = { first ->
        pendingFrameIsFirst = first
        singleImageLauncher.launch(imageOnly)
    }

    val density = LocalDensity.current
    val haptic = LocalHapticFeedback.current
    val focus = LocalFocusManager.current
    val imeVisible = WindowInsets.ime.getBottom(density) > 0
    val promptState = rememberPromptFieldState(uiState.draft.prompt, viewModel::updatePrompt)
    var writing by remember { mutableStateOf(false) }
    val expanded = showPromptCard && (writing || uiState.draft.prompt.isNotBlank())

    val modeLabel = CreationEngine.taskLabel(taskType)
    val settingsLabel = listOfNotNull(
        when {
            allowedRatios.isEmpty() -> null
            customSizeAllowed && uiState.draft.width != null && uiState.draft.height != null ->
                "${uiState.draft.width}×${uiState.draft.height}"
            else -> uiState.draft.ratio.ifEmpty { null }
        },
        uiState.draft.resolution.uppercase().ifEmpty { null }.takeIf { allowedResolutions.isNotEmpty() },
        when {
            durationRange != null -> "${uiState.draft.duration ?: 5} 秒"
            taskType == AgentTaskType.MULTIFRAME2VIDEO.raw && uiState.draft.transitionDurations.isNotEmpty() ->
                "共 ${uiState.draft.transitionDurations.sum().roundToInt()} 秒"
            taskType == AgentTaskType.TEXT2IMAGE.raw || taskType == AgentTaskType.IMAGE2IMAGE.raw ->
                "${uiState.draft.generateNum} 张"
            else -> null
        },
    ).joinToString(" · ").ifBlank { "生成参数" }
    val costLabel = uiState.estimatedCredits?.let { "$it 积分" }

    val submit = {
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        focus.clearFocus()
        viewModel.submit()
    }

    Box(modifier.fillMaxSize()) {
        StudioPage(
            leading = { StudioMenuButton() },
            center = {
                // Centred where there is room; on a narrow phone it moves clear of the two buttons on the right.
                BoxWithConstraints(Modifier.matchParentSize()) {
                    val end = maxWidth - 100.dp
                    val width = minOf(148.dp, end - 52.dp)
                    DreaminaSegmentedControl(
                        options = listOf(MediaKind.VIDEO, MediaKind.IMAGE),
                        selected = uiState.mediaKind,
                        label = { if (it == MediaKind.VIDEO) "视频" else "图片" },
                        onSelect = viewModel::selectMediaKind,
                        modifier = Modifier.align(Alignment.CenterStart)
                            .offset(x = minOf((maxWidth - width) / 2, end - width)).width(width),
                    )
                }
            },
            trailing = {
                StudioSplitActions(
                    listOf(
                        StudioBarAction(StudioIcons.Folder, "存放到：${uiState.selectedFolderLabel}") { open(CreateSheet.FOLDER) },
                        StudioBarAction(StudioIcons.Lightbulb, "找灵感", onClick = onOpenInspiration),
                    ),
                )
            },
        ) {
            Column(
                Modifier.fillMaxSize().studioAboveTabBar(),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                val modePills: @Composable () -> Unit = {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        StudioInnerPill(modeLabel, { open(CreateSheet.MODE) }, description = "生成方式：$modeLabel", opensMenu = true)
                        StudioInnerPill(
                            settingsLabel, { open(CreateSheet.SETTINGS) }, Modifier.weight(1f, fill = false),
                            description = "生成参数：$settingsLabel", opensMenu = true,
                        )
                    }
                }
                StudioSwap(showReferenceSection, Modifier.weight(1f).widthIn(max = 720.dp).fillMaxWidth()) { withMaterial ->
                    if (withMaterial) {
                        Column(
                            Modifier.fillMaxSize().studioFadeOut(clear = 4.dp, fade = 16.dp).verticalScroll(rememberScrollState())
                                .padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 22.dp),
                            verticalArrangement = Arrangement.spacedBy(14.dp),
                        ) {
                            modePills()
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
                                onPickSingleImage = { singleImageLauncher.launch(imageOnly) },
                                onPickMultipleImages = pickImages,
                                onPickFirstFrame = { pickFrame(true) },
                                onPickLastFrame = { pickFrame(false) },
                                onSwapFrames = viewModel::swapFrames,
                                onPickVideos = pickVideos,
                                onPickAudios = { audioLauncher.launch(arrayOf("audio/*")) },
                                onRemoveReference = viewModel::removeReference,
                                onRetryUpload = viewModel::retryUpload,
                                onMoveMultiframe = viewModel::moveMultiframeImage,
                                onUpdateTransitionPrompt = viewModel::updateTransitionPrompt,
                                onUpdateTransitionDuration = viewModel::updateTransitionDuration,
                                onInsertMention = promptState::insert,
                            )
                        }
                    } else {
                        CreateHero(userName, resting = imeVisible, modePills)
                    }
                }

                Column(Modifier.widthIn(max = 720.dp).fillMaxWidth().padding(horizontal = 16.dp)) {
                    StudioReveal(uiState.submitError?.takeIf { it.isNotBlank() }) {
                        StudioNote(it, Modifier.padding(bottom = 10.dp), tone = BadgeTone.Danger, onClose = viewModel::dismissSubmitError)
                    }
                    val short = uiState.estimatedCredits?.let { uiState.creditBalance < it } == true
                    val hint = when {
                        uiState.validationError.isNotEmpty() && (showReferenceSection || uiState.draft.prompt.isNotBlank()) ->
                            uiState.validationError
                        short -> "积分不够，还剩 ${uiState.creditBalance}"
                        else -> null
                    }
                    StudioReveal(hint) {
                        Text(
                            it, modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp), textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.bodySmall,
                            color = if (short && uiState.validationError.isEmpty()) colors.dangerInk else colors.muted,
                            maxLines = 2, overflow = TextOverflow.Ellipsis,
                        )
                    }

                    val send: @Composable () -> Unit = {
                        StudioInnerButton(
                            StudioIcons.ArrowUp,
                            when {
                                uiState.isSubmitting -> "提交中"
                                uiState.isUploadingAny -> "上传中"
                                else -> "生成"
                            },
                            submit, enabled = uiState.canSubmit, primary = true,
                        )
                    }
                    StudioMorph(showPromptCard, contentAlignment = Alignment.BottomCenter) { written ->
                        if (written) {
                            StudioComposerFrame(
                                expanded = expanded,
                                header = if (mentionChips.isEmpty()) {
                                    null
                                } else {
                                    { MentionChips(mentionChips, promptState::insert, Modifier.padding(top = 10.dp)) }
                                },
                                leading = {
                                    AddMenu(
                                        showMedia = uiState.mediaKind == MediaKind.VIDEO,
                                        promptLength = uiState.draft.prompt.length,
                                        onPickImage = {
                                            when (taskType) {
                                                AgentTaskType.FRAMES2VIDEO.raw -> pickFrame(uiState.firstFrameRef == null)
                                                AgentTaskType.IMAGE2VIDEO.raw -> pickImages(1)
                                                else -> pickImages(30)
                                            }
                                        },
                                        onPickVideo = { pickVideos(10) },
                                        onPickAudio = { audioLauncher.launch(arrayOf("audio/*")) },
                                        onOpenAssets = onOpenAssets,
                                        onOpenTemplates = { open(CreateSheet.TEMPLATES) },
                                        onOpenModes = { open(CreateSheet.MODE) },
                                        onClearPrompt = promptState::clear,
                                    )
                                },
                                field = {
                                    PromptField(
                                        state = promptState,
                                        placeholder = promptPlaceholder(taskType),
                                        maxLines = if (imeVisible) 6 else 9,
                                        onFocusChange = { writing = it },
                                    )
                                },
                                before = {
                                    StudioInnerPill(
                                        CreationEngine.modelMenuLabel(contract, taskType, effectiveModel),
                                        { open(CreateSheet.MODEL) }, description = "选择模型",
                                    )
                                },
                                mover = { StudioInnerButton(StudioIcons.Tune, "生成参数", { open(CreateSheet.SETTINGS) }) },
                                extra = {
                                    if (costLabel != null && uiState.validationError.isEmpty()) {
                                        Text(costLabel, style = MaterialTheme.typography.bodySmall, color = colors.muted, maxLines = 1)
                                    }
                                },
                                send = send,
                            )
                        } else {
                            // Upscaling and multi-frame stories have no single prompt: show the price and one button.
                            StudioComposerFrame(
                                expanded = false,
                                leading = { StudioInnerButton(StudioIcons.Tune, "生成参数", { open(CreateSheet.SETTINGS) }) },
                                field = {
                                    Text(
                                        costLabel?.let { "预计 $it" } ?: "暂无报价",
                                        style = MaterialTheme.typography.bodyLarge, color = colors.muted, maxLines = 1,
                                    )
                                },
                                send = {
                                    StudioPillButton(
                                        when {
                                            uiState.isSubmitting -> "提交中…"
                                            uiState.isUploadingAny -> "上传中…"
                                            taskType == AgentTaskType.IMAGE_UPSCALE.raw -> "开始放大"
                                            else -> "开始生成"
                                        },
                                        submit, enabled = uiState.canSubmit, height = 36.dp,
                                    )
                                },
                            )
                        }
                    }
                }
            }

            CreateBanner(
                message = if (uiState.successRunId != null) "已提交" else uiState.bannerMessage,
                actionLabel = if (uiState.successRunId != null) "查看进度" else null,
                onAction = {
                    viewModel.dismissSuccessBanner()
                    onNavigateToTasks()
                },
                onDismiss = if (uiState.successRunId != null) viewModel::dismissSuccessBanner else viewModel::dismissBanner,
            )
        }
    }

    // A sheet opened from another one slides over it; closing it shows the first one again.
    sheets.toList().forEach { sheet ->
        key(sheet) {
            val close: () -> Unit = { sheets.remove(sheet) }
            when (sheet) {
                CreateSheet.SETTINGS -> GenerationSettingsSheet(
                    modeLabel = modeLabel,
                    modelLabel = if (allowedModels.isEmpty()) null else CreationEngine.modelMenuLabel(contract, taskType, effectiveModel),
                    ratioLabel = when {
                        allowedRatios.isEmpty() -> null
                        customSizeAllowed && uiState.draft.width != null && uiState.draft.height != null ->
                            "${uiState.draft.width} × ${uiState.draft.height}"
                        else -> uiState.draft.ratio.ifEmpty { "未选择" }
                    },
                    resolutions = allowedResolutions,
                    resolution = uiState.draft.resolution,
                    durationRange = durationRange,
                    duration = uiState.draft.duration ?: durationRange?.first ?: 5,
                    generateNumRange = generateNumRange.takeIf {
                        taskType == AgentTaskType.TEXT2IMAGE.raw || taskType == AgentTaskType.IMAGE2IMAGE.raw
                    },
                    generateNum = uiState.draft.generateNum,
                    folderLabel = uiState.selectedFolderLabel,
                    costLabel = listOfNotNull(costLabel, uiState.creditYuanText?.takeIf { it.isNotBlank() }).joinToString("  ").ifBlank { "暂无报价" },
                    balance = uiState.creditBalance,
                    onOpenMode = { open(CreateSheet.MODE) },
                    onOpenModel = { open(CreateSheet.MODEL) },
                    onOpenRatio = { open(CreateSheet.RATIO) },
                    onOpenFolder = { open(CreateSheet.FOLDER) },
                    onSelectResolution = viewModel::selectResolution,
                    onSelectDuration = viewModel::updateDuration,
                    onSelectNum = viewModel::updateGenerateNum,
                    onDismiss = close,
                )

                CreateSheet.MODE -> ModePickerSheet(
                    mediaKind = uiState.mediaKind,
                    selected = taskType,
                    onSelect = viewModel::selectTaskType,
                    onDismiss = close,
                )

                CreateSheet.MODEL -> ModelChannelPickerSheet(
                    contract = contract,
                    availability = uiState.contractState.availability,
                    taskType = taskType,
                    selectedModel = effectiveModel,
                    isAdmin = uiState.isAdmin,
                    onSelectModel = viewModel::selectModel,
                    onDismiss = close,
                )

                CreateSheet.RATIO -> RatioPickerSheet(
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
                    onDismiss = close,
                )

                CreateSheet.FOLDER -> FolderPickerSheet(
                    folders = uiState.folders,
                    selectedFolderKey = uiState.draft.folderKey,
                    unfiledKey = uiState.unfiledKey,
                    isLoading = uiState.isLoadingFolders,
                    isCreating = uiState.isCreatingFolder,
                    folderError = uiState.folderError,
                    onSelectFolder = viewModel::selectFolder,
                    onCreateFolder = viewModel::createFolder,
                    onRefresh = viewModel::refreshFolders,
                    onDismiss = close,
                )

                CreateSheet.TEMPLATES -> TemplatePickerSheet(
                    onSelect = { viewModel.updatePrompt(it.prompt) },
                    onDismiss = close,
                )
            }
        }
    }
}

/** A picture added to a text-only mode moves the draft to the mode that can use it. */
private fun CreateViewModel.makeRoomForImages(state: CreateUiState, count: Int) {
    when (state.draft.taskType) {
        AgentTaskType.TEXT2VIDEO.raw -> selectTaskType(
            if (count > 1) AgentTaskType.MULTIMODAL2VIDEO.raw else AgentTaskType.IMAGE2VIDEO.raw,
        )
        AgentTaskType.TEXT2IMAGE.raw -> selectTaskType(AgentTaskType.IMAGE2IMAGE.raw)
    }
}

private fun CreateViewModel.makeRoomForMedia(state: CreateUiState) {
    if (state.draft.taskType != AgentTaskType.MULTIMODAL2VIDEO.raw) selectTaskType(AgentTaskType.MULTIMODAL2VIDEO.raw)
}

/** The quiet middle of the page: the turning ring, greeting, and what is about to be made. */
@Composable
private fun CreateHero(userName: String, resting: Boolean, pills: @Composable () -> Unit) {
    val greeting = remember(userName) {
        val part = when (LocalTime.now().hour) {
            in 5..10 -> "早上好"
            in 11..12 -> "中午好"
            in 13..17 -> "下午好"
            in 18..23 -> "晚上好"
            else -> "夜深了"
        }
        if (userName.isBlank()) part else "$part，$userName"
    }
    BoxWithConstraints(Modifier.fillMaxSize().padding(horizontal = 24.dp), contentAlignment = Alignment.Center) {
        val roomy = maxHeight > 210.dp
        val showGreeting = maxHeight > 130.dp
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            StudioReveal(Unit.takeIf { roomy }) { Box(Modifier.padding(bottom = 16.dp)) { StudioHomeRing(size = 44.dp, turning = !resting) } }
            StudioReveal(Unit.takeIf { showGreeting }) {
                Text(
                    greeting, modifier = Modifier.padding(bottom = 18.dp),
                    style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Normal),
                    color = DreaminaTheme.colors.ink, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis,
                )
            }
            pills()
        }
    }
}

@Composable
private fun AddMenu(
    showMedia: Boolean,
    promptLength: Int,
    onPickImage: () -> Unit,
    onPickVideo: () -> Unit,
    onPickAudio: () -> Unit,
    onOpenAssets: () -> Unit,
    onOpenTemplates: () -> Unit,
    onOpenModes: () -> Unit,
    onClearPrompt: () -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    val run: (() -> Unit) -> () -> Unit = { action ->
        {
            open = false
            action()
        }
    }
    Box {
        StudioInnerButton(StudioIcons.Add, "添加素材", { open = true })
        StudioMenu(open, { open = false }, offset = DpOffset(2.dp, (-15).dp)) {
            StudioMenuItem("图片", run(onPickImage), icon = StudioIcons.Image)
            if (showMedia) {
                StudioMenuItem("视频", run(onPickVideo), icon = StudioIcons.Videocam)
                StudioMenuItem("音频", run(onPickAudio), icon = StudioIcons.Audiotrack)
            }
            StudioMenuItem("资产库", run(onOpenAssets), icon = StudioIcons.Collections)
            StudioMenuDivider()
            StudioMenuItem("灵感模板", run(onOpenTemplates), icon = StudioIcons.AutoAwesome)
            StudioMenuItem("生成方式", run(onOpenModes), icon = StudioIcons.Layers)
            if (promptLength > 0) {
                StudioMenuItem("清空文字", run(onClearPrompt), icon = StudioIcons.Close, note = "$promptLength 字")
            }
        }
    }
}

@Composable
private fun BoxScope.CreateBanner(message: String?, actionLabel: String?, onAction: () -> Unit, onDismiss: () -> Unit) {
    // The button stays with its message while the banner leaves.
    StudioReveal(
        message?.takeIf { it.isNotBlank() }?.let { it to actionLabel },
        modifier = Modifier.align(Alignment.TopCenter).padding(horizontal = 16.dp, vertical = 12.dp),
        enter = DreaminaTheme.motion.drop, exit = DreaminaTheme.motion.lift,
    ) { (text, action) -> DreaminaFloatingBanner(message = text, actionLabel = action, onAction = onAction, onDismiss = onDismiss) }
}

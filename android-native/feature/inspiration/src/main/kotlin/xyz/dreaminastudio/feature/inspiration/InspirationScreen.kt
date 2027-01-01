package xyz.dreaminastudio.feature.inspiration

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaCard
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioFill
import xyz.dreaminastudio.core.designsystem.StudioBarAction
import xyz.dreaminastudio.core.designsystem.StudioCheck
import xyz.dreaminastudio.core.designsystem.StudioDot
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIconButton
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioNavButton
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.StudioPage
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.designsystem.StudioReveal
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioSearchField
import xyz.dreaminastudio.core.designsystem.StudioSplitActions
import xyz.dreaminastudio.core.designsystem.quietClick
import xyz.dreaminastudio.core.designsystem.studioItem
import xyz.dreaminastudio.core.model.InspirationCandidate
import xyz.dreaminastudio.core.model.InspirationIdea
import xyz.dreaminastudio.core.model.InspirationInsight
import xyz.dreaminastudio.core.model.InspirationReportContent
import xyz.dreaminastudio.core.model.InspirationReportRecord
import xyz.dreaminastudio.core.model.InspirationSegment
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.UploadedReferenceItem

@Composable
fun InspirationScreen(
    viewModel: InspirationViewModel,
    onSendBriefToDirector: (briefText: String, assets: List<LibraryAsset>) -> Unit,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val serverConfig by viewModel.serverConfig.collectAsStateWithLifecycle()
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val motion = DreaminaTheme.motion

    LaunchedEffect(uiState.bannerMessage) {
        if (uiState.bannerMessage != null) {
            delay(3400L)
            viewModel.dismissBanner()
        }
    }

    val section = uiState.currentSection
    val openReport = uiState.selectedReport?.takeIf { section == InspirationSection.REPORTS }
    BackHandler(enabled = openReport != null) { viewModel.closeReportDetail() }

    StudioPage(
        modifier = modifier,
        bigTitle = if (openReport == null) "找灵感" else "拆解报告",
        leading = {
            StudioNavButton(back = if (openReport != null) viewModel::closeReportDetail else onBack)
        },
        trailing = {
            AnimatedVisibility(section == InspirationSection.REPORTS, enter = motion.pop, exit = motion.unpop) {
                StudioSplitActions(
                    buildList {
                        openReport?.sourceUrl?.takeIf { it.isNotBlank() }?.let { url ->
                            add(StudioBarAction(StudioIcons.OpenInNew, "打开原视频") { openExternalUrl(context, url) })
                        }
                        add(
                            StudioBarAction(
                                StudioIcons.Refresh, "刷新报告", enabled = !uiState.isLoadingReports, onClick = viewModel::refreshReports,
                            ),
                        )
                    },
                )
            }
        },
    ) {
        CompositionLocalProvider(LocalStudioFill provides colors.surfaceSoft) {
            Column(Modifier.fillMaxSize().imePadding()) {
                AnimatedVisibility(openReport == null, enter = motion.unfold, exit = motion.fold) {
                    DreaminaSegmentedControl(
                        options = InspirationSection.entries,
                        selected = section,
                        label = { it.label },
                        onSelect = viewModel::selectSection,
                        modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 16.dp).fillMaxWidth(),
                        icon = if (!uiState.hasPendingReports) null else {
                            { item ->
                                if (item == InspirationSection.REPORTS) {
                                    StudioDot(Modifier.semantics { contentDescription = "有报告生成中" })
                                }
                            }
                        },
                    )
                }
                val held = remember { mutableStateOf(openReport) }
                if (openReport != null) held.value = openReport
                val places = rememberSaveableStateHolder()
                AnimatedContent(
                    targetState = section to (openReport != null),
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    transitionSpec = {
                        if (initialState.first == targetState.first) motion.deeper(inwards = targetState.second)
                        else motion.sideways(forward = targetState.first > initialState.first)
                    },
                    label = "section",
                ) { (shown, inReport) -> places.SaveableStateProvider("$shown $inReport") {
                    when (shown) {
                        InspirationSection.SEARCH -> SearchSectionContent(
                            uiState = uiState,
                            onQueryChange = viewModel::updateSearchQuery,
                            onSearch = { viewModel.search() },
                            onSelectPreset = { preset -> viewModel.search(preset) },
                            onUseCandidate = viewModel::useCandidateForAnalysis,
                            onOpenCandidateUrl = { url -> openExternalUrl(context, url) },
                            onGoToAnalyze = { viewModel.selectSection(InspirationSection.ANALYZE) },
                        )

                        InspirationSection.ANALYZE -> AnalyzeSectionContent(
                            uiState = uiState,
                            onUpdateFields = viewModel::updateAnalyzeFields,
                            onPickLocalVideo = viewModel::uploadLocalVideo,
                            onClearLocalVideo = viewModel::clearUploadedVideo,
                            onOpenUrl = { url -> openExternalUrl(context, url) },
                            onSubmit = viewModel::submitReport,
                        )

                        InspirationSection.REPORTS -> if (!inReport) {
                            ReportsListView(
                                reports = uiState.reports,
                                isLoading = uiState.isLoadingReports,
                                errorMessage = uiState.reportsError,
                                onOpenReport = viewModel::openReport,
                                onGoToAnalyze = { viewModel.selectSection(InspirationSection.ANALYZE) },
                            )
                        } else held.value?.let { record ->
                            ReportDetailView(
                                record = record,
                                subTab = uiState.reportSubTab,
                                onSelectSubTab = viewModel::selectReportSubTab,
                                onGoToAnalyze = { viewModel.selectSection(InspirationSection.ANALYZE) },
                                onOpenBriefEditor = viewModel::openBriefEditor,
                            )
                        }
                    }
                } }
            }
        }

        StudioReveal(
            uiState.bannerMessage,
            modifier = Modifier.align(Alignment.BottomCenter).navigationBarsPadding().padding(horizontal = 20.dp, vertical = 16.dp),
            enter = motion.rise, exit = motion.sink,
        ) { DreaminaFloatingBanner(message = it, onDismiss = viewModel::dismissBanner) }
    }

    val briefIdea = uiState.selectedIdeaForBrief
    val briefDraft = uiState.briefDraft
    if (briefIdea != null && briefDraft != null) {
        DirectorBriefSheet(
            idea = briefIdea,
            draft = briefDraft,
            selectedAssets = uiState.selectedBriefAssets,
            assetRoleAnnotations = uiState.assetRoleAnnotations,
            libraryAssets = uiState.libraryAssets,
            serverConfig = serverConfig,
            isUploadingAsset = uiState.isUploadingAsset,
            assetError = uiState.briefAssetError,
            insights = uiState.selectedReport?.report?.insights.orEmpty(),
            sourceUrl = uiState.selectedReport?.sourceUrl.orEmpty(),
            onUpdateFields = viewModel::updateBriefFields,
            onToggleAsset = viewModel::toggleBriefAsset,
            onUpdateRoleAnnotation = viewModel::updateBriefRoleAnnotation,
            onUploadNewAssets = viewModel::uploadBriefAssetImages,
            onSubmitToDirector = { viewModel.submitBriefToDirector(onSendBriefToDirector) },
            onDismiss = viewModel::closeBriefEditor,
        )
    }
}

/** The scrolling body every section shares: 16dp margins and room for the system bar. */
@Composable
private fun SectionList(spacing: Dp = 12.dp, content: LazyListScope.() -> Unit) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(
            start = 16.dp, end = 16.dp, top = 14.dp,
            bottom = 32.dp + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding(),
        ),
        verticalArrangement = Arrangement.spacedBy(spacing),
        content = content,
    )
}

@Composable
private fun Heading(text: String, note: String? = null) {
    Column(Modifier.padding(start = 10.dp, end = 10.dp, top = 10.dp)) {
        Text(text, style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Normal), color = DreaminaTheme.colors.muted)
        if (!note.isNullOrBlank()) {
            Text(note, style = MaterialTheme.typography.bodySmall, color = DreaminaTheme.colors.faint)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SearchSectionContent(
    uiState: InspirationUiState,
    onQueryChange: (String) -> Unit,
    onSearch: () -> Unit,
    onSelectPreset: (String) -> Unit,
    onUseCandidate: (InspirationCandidate) -> Unit,
    onOpenCandidateUrl: (String) -> Unit,
    onGoToAnalyze: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val keyboard = LocalSoftwareKeyboardController.current
    val searchEnabled = uiState.config?.searchAvailable != false
    val submit = { keyboard?.hide(); onSearch() }

    SectionList {
        item {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StudioSearchField(
                        query = uiState.searchQuery,
                        onQueryChange = onQueryChange,
                        modifier = Modifier.weight(1f),
                        placeholder = "角色、搭档或关键词",
                        container = colors.surfaceSoft,
                        onSearch = { if (searchEnabled && !uiState.isSearching) submit() },
                    )
                    if (uiState.isSearching) {
                        Box(Modifier.size(44.dp).background(colors.ink, CircleShape), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator(Modifier.size(18.dp), color = colors.onInk, strokeWidth = 1.8.dp)
                        }
                    } else {
                        StudioRoundButton(
                            StudioIcons.ArrowUp, "搜索", submit, enabled = searchEnabled,
                            container = if (searchEnabled) colors.ink else colors.surfaceSoft,
                            tint = if (searchEnabled) colors.onInk else colors.faint,
                        )
                    }
                }
                Text(
                    text = when {
                        !searchEnabled -> "B 站搜索暂未启用"
                        uiState.config?.searchProvider == "deepseek" -> "搜索 B 站小剧场，由 DeepSeek 索引"
                        else -> "搜索 B 站小剧场"
                    },
                    modifier = Modifier.padding(horizontal = 16.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
            }
        }
        if (searchEnabled) {
            item { Heading("绝区零热门角色") }
            item {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy((-4).dp)) {
                    InspirationBriefBuilder.quickKeywordPresets.forEach { preset ->
                        DreaminaSelectablePill(
                            selected = uiState.searchQuery.trim() == preset,
                            label = preset,
                            enabled = !uiState.isSearching,
                            onClick = { keyboard?.hide(); onSelectPreset(preset) },
                        )
                    }
                }
            }
        }

        if (uiState.isSearching) {
            items(3) {
                DreaminaShimmerBox(modifier = Modifier.fillMaxWidth().height(112.dp), shape = MaterialTheme.shapes.medium)
            }
        } else if (!uiState.searchError.isNullOrBlank()) {
            item { StudioNote(uiState.searchError, tone = BadgeTone.Danger, actionLabel = "重试", onAction = onSearch) }
        } else if (!uiState.hasSearched || !searchEnabled) {
            item {
                StudioGroup(Modifier.padding(top = 10.dp)) {
                    row("拆解已有素材", subtitle = "视频链接、本地视频或字幕稿", chevron = true) {
                        keyboard?.hide()
                        onGoToAnalyze()
                    }
                }
            }
        } else if (uiState.candidates.isEmpty()) {
            item {
                DreaminaEmptyState(
                    icon = { Icon(StudioIcons.Search, contentDescription = null, modifier = Modifier.size(24.dp)) },
                    title = "没找到相关视频",
                    subtitle = "试试角色全名或搭档组合。",
                    actionLabel = "重新搜索",
                    onAction = onSearch,
                )
            }
        } else {
            item { Heading("相关视频 ${uiState.candidates.size}") }
            items(items = uiState.candidates, key = { it.url }) { candidate ->
                CandidateCard(
                    candidate = candidate,
                    modifier = studioItem(),
                    onOpenVideo = { onOpenCandidateUrl(candidate.url) },
                    onAnalyze = { onUseCandidate(candidate) },
                )
            }
        }
    }
}

@Composable
private fun CandidateCard(
    candidate: InspirationCandidate,
    onOpenVideo: () -> Unit,
    onAnalyze: () -> Unit,
    modifier: Modifier,
) {
    val colors = DreaminaTheme.colors
    DreaminaCard(modifier = modifier.fillMaxWidth(), contentPadding = PaddingValues(14.dp)) {
        Text(
            text = candidate.title.ifBlank { "未命名 B 站视频" },
            style = MaterialTheme.typography.bodyLarge,
            color = colors.ink,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = listOfNotNull(candidate.publishedAt?.take(10)?.takeIf { it.isNotBlank() }, candidate.url).joinToString(" · "),
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            StudioPillButton("拆解", onAnalyze, height = 36.dp)
            StudioPillButton("看原视频", onOpenVideo, height = 36.dp, container = colors.surfaceOpaque, contentColor = colors.ink)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun AnalyzeSectionContent(
    uiState: InspirationUiState,
    onUpdateFields: (
        sourceUrl: String?,
        transcript: String?,
        characters: String?,
        creativeDirection: String?,
        audienceNotes: String?,
        allowAnalysis: Boolean?,
    ) -> Unit,
    onPickLocalVideo: (Uri) -> Unit,
    onClearLocalVideo: () -> Unit,
    onOpenUrl: (String) -> Unit,
    onSubmit: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val config = uiState.config
    val maxSeconds = config?.maxVideoSeconds ?: 120
    val maxMb = ((config?.maxVideoBytes ?: (100L * 1024L * 1024L)) / (1024L * 1024L)).coerceAtLeast(1L)

    val videoPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickVisualMedia(),
    ) { uri ->
        if (uri != null) {
            onPickLocalVideo(uri)
        }
    }

    val useLinkOnly = !uiState.extractedUrlPreview.isNullOrBlank() &&
        uiState.uploadedVideo?.id.isNullOrBlank() &&
        uiState.transcriptInput.isBlank()

    SectionList {
        item {
            val analysisInfo = when {
                config == null && uiState.isLoadingConfig -> "正在同步配置…"
                config == null -> null
                !config.analysisAvailable -> "分析服务待配置"
                config.analysisProvider == "deepseek" -> "DeepSeek 分析，最长 $maxSeconds 秒，每日 8 次"
                else -> "百炼音画分析，最长 $maxSeconds 秒，每日 8 次"
            }
            Heading("参考素材", analysisInfo)
        }
        item {
            DreaminaTextField(
                value = uiState.sourceUrlInput,
                onValueChange = { value -> if (value.length <= 4000) onUpdateFields(value, null, null, null, null, null) },
                label = "视频链接或分享文案",
                placeholder = "粘贴 B 站或抖音链接、分享文案",
                singleLine = false,
                trailingIcon = if (uiState.sourceUrlInput.isEmpty()) null else {
                    {
                        StudioIconButton(StudioIcons.Close, "清空链接", { onUpdateFields("", null, null, null, null, null) }, iconSize = 18.dp)
                    }
                },
                supportingText = if (uiState.sourceUrlInput.isNotBlank() && uiState.extractedUrlPreview == null) {
                    "没有识别到单个视频的链接，支持 bilibili.com/video、b23.tv、douyin.com/video、v.douyin.com"
                } else null,
            )
        }
        uiState.extractedUrlPreview?.takeIf { it.isNotBlank() }?.let { url ->
            item { StudioNote("已识别 $url", actionLabel = "打开", onAction = { onOpenUrl(url) }) }
        }
        item {
            val uploaded = uiState.uploadedVideo
            if (uploaded == null) {
                StudioGroup {
                    row(
                        if (config?.videoAvailable == false) "服务器暂不支持上传视频" else "从相册选择视频",
                        subtitle = "MP4、MOV、WebM，$maxSeconds 秒和 $maxMb MB 以内",
                        icon = StudioIcons.VideoFile,
                        enabled = config?.videoAvailable != false && !uiState.isSubmittingReport,
                    ) { videoPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly)) }
                }
            } else {
                UploadedVideoCard(item = uploaded, onRemove = onClearLocalVideo)
            }
        }
        item {
            DreaminaTextField(
                value = uiState.transcriptInput,
                onValueChange = { value -> if (value.length <= 8000) onUpdateFields(null, value, null, null, null, null) },
                label = "字幕稿或对白（可选）",
                placeholder = "粘贴带时间码的字幕或完整对白",
                singleLine = false,
            )
        }

        item { Heading("创作设定") }
        item {
            DreaminaTextField(
                value = uiState.charactersInput,
                onValueChange = { value -> if (value.length <= 100) onUpdateFields(null, null, value, null, null, null) },
                label = "本次创作的角色（可选）",
                placeholder = "如：星见雅 × 哲，或菲欧妮 × 小照",
            )
        }
        item {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy((-4).dp)) {
                InspirationBriefBuilder.quickKeywordPresets.forEach { preset ->
                    val current = uiState.charactersInput
                    val selected = current.contains(preset)
                    DreaminaSelectablePill(
                        selected = selected,
                        label = preset,
                        onClick = {
                            val next = when {
                                current.isBlank() -> preset
                                selected -> current
                                else -> "$current × $preset"
                            }.take(100)
                            onUpdateFields(null, null, next, null, null, null)
                        },
                    )
                }
            }
        }
        item {
            DreaminaTextField(
                value = uiState.creativeDirectionInput,
                onValueChange = { value -> if (value.length <= 200) onUpdateFields(null, null, null, value, null, null) },
                label = "创作方向（可选）",
                placeholder = "如：甜蜜互动、角色反差、轻喜剧、轻松调情",
            )
        }
        item {
            DreaminaTextField(
                value = uiState.audienceNotesInput,
                onValueChange = { value -> if (value.length <= 3000) onUpdateFields(null, null, null, null, value, null) },
                label = "评论、弹幕与观众反馈（可选）",
                placeholder = "如：00:24 弹幕集中讨论两人的眼神反差",
                singleLine = false,
            )
        }

        item {
            val provider = if (config?.analysisProvider == "deepseek") "DeepSeek" else "阿里云百炼分析服务"
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(MaterialTheme.shapes.medium)
                    .toggleable(
                        value = uiState.allowAnalysis, role = Role.Checkbox,
                        onValueChange = { onUpdateFields(null, null, null, null, null, it) },
                    )
                    .padding(horizontal = 10.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                StudioCheck(uiState.allowAnalysis)
                Text(
                    "同意将素材与设定提交给 $provider 拆解分析",
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.ink,
                )
            }
        }
        if (!uiState.submitError.isNullOrBlank()) item { StudioNote(uiState.submitError, tone = BadgeTone.Danger) }
        item {
            DreaminaPrimaryButton(
                text = if (useLinkOnly) "读取链接并拆解" else "开始拆解",
                onClick = onSubmit,
                enabled = !uiState.isSubmittingReport &&
                    uiState.uploadedVideo?.isUploading != true &&
                    config?.analysisAvailable != false,
                loading = uiState.isSubmittingReport,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

@Composable
private fun UploadedVideoCard(
    item: UploadedReferenceItem,
    onRemove: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val error = item.error?.takeIf { it.isNotBlank() }
    DreaminaCard(modifier = Modifier.fillMaxWidth(), contentPadding = PaddingValues(start = 14.dp, top = 8.dp, end = 4.dp, bottom = 10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(StudioIcons.VideoFile, contentDescription = null, tint = colors.ink, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(13.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = item.name,
                    style = MaterialTheme.typography.bodyLarge,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = error ?: listOfNotNull(
                        if (item.isUploading) "正在上传 ${(item.uploadProgress * 100).toInt()}%" else "已就绪",
                        item.durationSeconds?.let { InspirationBriefBuilder.formatTimecode(it) },
                    ).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall,
                    color = if (error != null) colors.dangerInk else colors.muted,
                )
            }
            StudioIconButton(StudioIcons.Close, "移除参考视频", onRemove, iconSize = 18.dp)
        }
        if (item.isUploading) {
            Spacer(Modifier.height(6.dp))
            DreaminaLiveProgressBar(
                progress = item.uploadProgress, active = true, height = 3.dp, trackColor = colors.line,
                modifier = Modifier.padding(end = 10.dp),
            )
        }
    }
}

@Composable
private fun ReportsListView(
    reports: List<InspirationReportRecord>,
    isLoading: Boolean,
    errorMessage: String?,
    onOpenReport: (String) -> Unit,
    onGoToAnalyze: () -> Unit,
) {
    SectionList(spacing = 0.dp) {
        if (!errorMessage.isNullOrBlank()) {
            item { StudioNote(errorMessage, Modifier.padding(bottom = 10.dp), tone = BadgeTone.Danger) }
        }
        if (isLoading && reports.isEmpty()) {
            items(4) {
                DreaminaShimmerBox(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 16.dp).fillMaxWidth().height(28.dp),
                    shape = MaterialTheme.shapes.small,
                )
            }
        } else if (reports.isEmpty()) {
            item {
                DreaminaEmptyState(
                    icon = { Icon(StudioIcons.Description, contentDescription = null, modifier = Modifier.size(24.dp)) },
                    title = "还没有拆解报告",
                    subtitle = "从视频、链接或字幕稿开始。",
                    actionLabel = "提交拆解",
                    onAction = onGoToAnalyze,
                )
            }
        } else {
            item { Box(Modifier.padding(bottom = 6.dp)) { Heading("最近拆解") } }
            items(items = reports, key = { it.id }) { record -> ReportRow(record, studioItem()) { onOpenReport(record.id) } }
        }
    }
}

@Composable
private fun ReportRow(record: InspirationReportRecord, modifier: Modifier, onClick: () -> Unit) {
    val colors = DreaminaTheme.colors
    val pending = InspirationBriefBuilder.isReportPending(record.status)
    val failed = record.status == "failed"
    Column(
        modifier.fillMaxWidth().clip(MaterialTheme.shapes.medium).quietClick(onClick)
            .heightIn(min = 60.dp).padding(horizontal = 10.dp, vertical = 9.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = record.title.ifBlank { "未命名拆解" },
                modifier = Modifier.weight(1f),
                style = MaterialTheme.typography.bodyLarge,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.width(12.dp))
            Text(formatTimestamp(record.createdAt), style = MaterialTheme.typography.bodySmall, color = colors.muted, maxLines = 1)
        }
        Text(
            text = when {
                pending -> InspirationBriefBuilder.formatReportStage(record.stage, record.status)
                failed -> record.error?.takeIf { it.isNotBlank() } ?: "拆解失败，点开查看详情"
                else -> record.characters.ifBlank { record.sourceUrl }.ifBlank { InspirationBriefBuilder.formatReportStatus(record.status) }
            },
            style = MaterialTheme.typography.bodySmall,
            color = if (failed) colors.dangerInk else colors.muted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (pending) {
            Spacer(Modifier.height(9.dp))
            PendingStageProgressBar(stage = record.stage, status = record.status)
        }
    }
}

@Composable
private fun ReportDetailView(
    record: InspirationReportRecord,
    subTab: ReportSubTab,
    onSelectSubTab: (ReportSubTab) -> Unit,
    onGoToAnalyze: () -> Unit,
    onOpenBriefEditor: (InspirationIdea) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val content = record.report
    val pending = InspirationBriefBuilder.isReportPending(record.status)

    SectionList(spacing = 14.dp) {
        item {
            Column(Modifier.fillMaxWidth().padding(start = 4.dp, end = 4.dp, top = 6.dp)) {
                Text(
                    text = content?.title?.ifBlank { record.title } ?: record.title.ifBlank { "拆解报告" },
                    style = MaterialTheme.typography.headlineSmall,
                    color = colors.ink,
                )
                Spacer(Modifier.height(4.dp))
                Text(
                    text = listOfNotNull(
                        InspirationBriefBuilder.formatReportStatus(record.status),
                        content?.let { InspirationBriefBuilder.formatCoverageLabel(it) },
                        record.characters.ifBlank { null },
                        record.creativeDirection.ifBlank { null },
                    ).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
            }
        }

        if (pending) {
            item {
                DreaminaCard(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = InspirationBriefBuilder.formatReportStage(record.stage, record.status),
                        style = MaterialTheme.typography.bodyLarge,
                        color = colors.ink,
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    PendingStageProgressBar(stage = record.stage, status = record.status)
                    Spacer(modifier = Modifier.height(10.dp))
                    Text("进度会自动刷新，可以稍后回来看。", style = MaterialTheme.typography.bodySmall, color = colors.muted)
                }
            }
        } else if (record.status == "failed") {
            item {
                StudioNote(
                    record.error?.takeIf { it.isNotBlank() } ?: "拆解失败，请调整素材后重新提交。",
                    tone = BadgeTone.Danger,
                )
            }
            item { DreaminaSecondaryButton(text = "重新提交素材", onClick = onGoToAnalyze, modifier = Modifier.fillMaxWidth()) }
        } else if (content != null) {
            item {
                DreaminaSegmentedControl(
                    options = ReportSubTab.entries,
                    selected = subTab,
                    label = { tab ->
                        if (tab == ReportSubTab.IDEAS && content.ideas.isNotEmpty()) "${tab.label} ${content.ideas.size}" else tab.label
                    },
                    onSelect = onSelectSubTab,
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            if (subTab == ReportSubTab.CONTENT) {
                item { SummaryText(content) }
                if (content.timeline.isNotEmpty()) {
                    item { Heading("时间轴") }
                    itemsIndexed(
                        items = content.timeline,
                        key = { index, seg -> "${seg.start}-${seg.end}-$index" },
                    ) { _, segment -> TimelineRow(segment) }
                }
                if (content.insights.isNotEmpty()) {
                    item {
                        Heading(
                            "亮点洞察",
                            if (content.audienceBasis == "user_notes") "结合你提供的互动反馈推断" else "根据剧情与画面推断，没有外部留存数据",
                        )
                    }
                    itemsIndexed(
                        items = content.insights,
                        key = { index, insight -> "${insight.at}-${insight.observation}-$index" },
                    ) { _, insight -> InsightCard(insight) }
                }
            } else if (content.ideas.isEmpty()) {
                item {
                    DreaminaEmptyState(
                        icon = { Icon(StudioIcons.Lightbulb, contentDescription = null, modifier = Modifier.size(24.dp)) },
                        title = "还没有创作点子",
                        subtitle = "可以先看「内容拆解」里的时间轴和亮点。",
                    )
                }
            } else {
                itemsIndexed(items = content.ideas, key = { index, idea -> "${idea.title}-$index" }) { _, idea ->
                    IdeaCard(idea = idea, onEditBrief = { onOpenBriefEditor(idea) })
                }
            }
        }
    }
}

@Composable
private fun SummaryText(content: InspirationReportContent) {
    val colors = DreaminaTheme.colors
    val notes = buildList {
        if (content.coverage == "link_page") {
            add("这次从链接读到了网页标题与简介，可据此设计新创意；完整时间轴需取得原片音画或字幕。")
        }
        InspirationBriefBuilder.formatSpeechNote(content)?.let { add(it) }
        addAll(content.warnings.filter { it.isNotBlank() })
    }
    Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(text = content.summary, style = MaterialTheme.typography.bodyLarge, color = colors.ink)
        notes.forEach { note -> Text(note, style = MaterialTheme.typography.bodySmall, color = colors.muted) }
    }
}

@Composable
private fun TimelineRow(segment: InspirationSegment) {
    val colors = DreaminaTheme.colors
    Column(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(
            text = InspirationBriefBuilder.formatInterval(segment.start, segment.end),
            style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
            color = colors.muted,
        )
        Text(text = segment.beat, style = MaterialTheme.typography.bodyLarge, color = colors.ink)
        if (segment.dialogue.isNotBlank()) LabelledLine("对白", segment.dialogue)
        if (segment.screenText.isNotBlank()) LabelledLine("画面字", segment.screenText)
        if (segment.uncertainty.isNotBlank()) LabelledLine("待核对", segment.uncertainty)
    }
}

/** 标签 then text, in the small size. */
@Composable
private fun LabelledLine(label: String, text: String) {
    val colors = DreaminaTheme.colors
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(label, modifier = Modifier.widthIn(min = 40.dp), style = MaterialTheme.typography.bodySmall, color = colors.faint)
        Text(text, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = colors.muted)
    }
}

@Composable
private fun InsightCard(insight: InspirationInsight) {
    val colors = DreaminaTheme.colors
    DreaminaCard(modifier = Modifier.fillMaxWidth(), contentPadding = PaddingValues(14.dp)) {
        Text(
            text = listOfNotNull(insight.at?.let { InspirationBriefBuilder.formatTimecode(it) }, insight.observation).joinToString("  "),
            style = MaterialTheme.typography.bodyLarge,
            color = colors.ink,
        )
        Spacer(modifier = Modifier.height(8.dp))
        LabelledLine("假设", insight.hypothesis)
        if (insight.audienceEvidence.isNotBlank()) {
            Spacer(modifier = Modifier.height(4.dp))
            LabelledLine("佐证", insight.audienceEvidence)
        }
    }
}

@Composable
private fun IdeaCard(
    idea: InspirationIdea,
    onEditBrief: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    DreaminaCard(modifier = Modifier.fillMaxWidth(), contentPadding = PaddingValues(14.dp)) {
        Text(text = idea.title, style = MaterialTheme.typography.titleMedium, color = colors.ink)
        Spacer(modifier = Modifier.height(4.dp))
        Text(text = idea.premise, style = MaterialTheme.typography.bodyMedium, color = colors.ink)
        Spacer(modifier = Modifier.height(10.dp))
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            LabelledLine("开头", idea.opening)
            LabelledLine("中段", idea.interaction)
            LabelledLine("结尾", idea.ending)
            LabelledLine("借法", idea.borrow)
        }
        Spacer(modifier = Modifier.height(14.dp))
        StudioPillButton("编辑制作简报", onEditBrief, height = 40.dp)
    }
}

@Composable
private fun PendingStageProgressBar(
    stage: String?,
    status: String,
) {
    val baseProgress = when (stage?.trim()) {
        "resolving" -> 0.22f
        "downloading" -> 0.42f
        "extracting" -> 0.62f
        "transcribing" -> 0.78f
        "writing" -> 0.90f
        else -> if (status == "running") 0.30f else 0.14f
    }
    DreaminaLiveProgressBar(
        progress = baseProgress,
        active = DreaminaTheme.appearance.enableMotionEffects,
        height = 3.dp,
        trackColor = DreaminaTheme.colors.line,
    )
}

private fun formatTimestamp(epochSeconds: Double): String {
    if (epochSeconds <= 0.0) return ""
    val millis = (epochSeconds * 1000.0).toLong()
    val formatter = SimpleDateFormat("MM-dd HH:mm", Locale.getDefault())
    return formatter.format(Date(millis))
}

private fun openExternalUrl(
    context: Context,
    rawUrl: String,
) {
    val trimmed = rawUrl.trim()
    if (trimmed.isEmpty()) return
    val uri = Uri.parse(trimmed)
    val launchedCustomTab = runCatching {
        CustomTabsIntent.Builder()
            .setShowTitle(true)
            .build()
            .launchUrl(context, uri)
    }.isSuccess
    if (!launchedCustomTab) {
        runCatching {
            val intent = Intent(Intent.ACTION_VIEW, uri).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
        }
    }
}

package xyz.dreaminastudio.feature.inspiration

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.EditNote
import androidx.compose.material.icons.outlined.Explore
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.VideoFile
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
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
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.InspirationCandidate
import xyz.dreaminastudio.core.model.InspirationConfig
import xyz.dreaminastudio.core.model.InspirationIdea
import xyz.dreaminastudio.core.model.InspirationInsight
import xyz.dreaminastudio.core.model.InspirationReportContent
import xyz.dreaminastudio.core.model.InspirationReportRecord
import xyz.dreaminastudio.core.model.InspirationSegment
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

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

    LaunchedEffect(uiState.bannerMessage) {
        if (uiState.bannerMessage != null) {
            delay(3400L)
            viewModel.dismissBanner()
        }
    }

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(colors.bg),
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            InspirationTopHeader(
                config = uiState.config,
                isLoadingConfig = uiState.isLoadingConfig,
                onBack = onBack,
            )

            DreaminaSegmentedControl(
                options = InspirationSection.entries,
                selected = uiState.currentSection,
                label = { section ->
                    if (section == InspirationSection.REPORTS && uiState.reports.isNotEmpty()) {
                        "${section.label} (${uiState.reports.size})"
                    } else {
                        section.label
                    }
                },
                onSelect = viewModel::selectSection,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp),
                icon = { section ->
                    when (section) {
                        InspirationSection.SEARCH -> Icon(
                            imageVector = Icons.Rounded.Search,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )

                        InspirationSection.ANALYZE -> Icon(
                            imageVector = Icons.Outlined.AutoAwesome,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )

                        InspirationSection.REPORTS -> Box(contentAlignment = Alignment.TopEnd) {
                            Icon(
                                imageVector = Icons.Outlined.Description,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                            if (uiState.hasPendingReports) {
                                Box(
                                    modifier = Modifier
                                        .size(6.dp)
                                        .clip(CircleShape)
                                        .background(colors.brand),
                                )
                            }
                        }
                    }
                },
            )

            Spacer(modifier = Modifier.height(12.dp))

            when (uiState.currentSection) {
                InspirationSection.SEARCH -> SearchSectionContent(
                    uiState = uiState,
                    onQueryChange = viewModel::updateSearchQuery,
                    onSearch = { viewModel.search() },
                    onSelectPreset = { preset -> viewModel.search(preset) },
                    onUseCandidate = viewModel::useCandidateForAnalysis,
                    onOpenCandidateUrl = { url -> openExternalUrl(context, url) },
                )

                InspirationSection.ANALYZE -> AnalyzeSectionContent(
                    uiState = uiState,
                    onUpdateFields = viewModel::updateAnalyzeFields,
                    onPickLocalVideo = viewModel::uploadLocalVideo,
                    onClearLocalVideo = viewModel::clearUploadedVideo,
                    onOpenUrl = { url -> openExternalUrl(context, url) },
                    onSubmit = viewModel::submitReport,
                )

                InspirationSection.REPORTS -> ReportsSectionContent(
                    uiState = uiState,
                    onRefresh = viewModel::refreshReports,
                    onOpenReport = viewModel::openReport,
                    onCloseDetail = viewModel::closeReportDetail,
                    onSelectSubTab = viewModel::selectReportSubTab,
                    onOpenExternalUrl = { url -> openExternalUrl(context, url) },
                    onGoToAnalyze = { viewModel.selectSection(InspirationSection.ANALYZE) },
                    onOpenBriefEditor = viewModel::openBriefEditor,
                )
            }
        }

        AnimatedVisibility(
            visible = uiState.bannerMessage != null,
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .padding(horizontal = 16.dp, vertical = 18.dp),
            enter = fadeIn() + slideInVertically { it / 2 },
            exit = fadeOut() + slideOutVertically { it / 2 },
        ) {
            uiState.bannerMessage?.let { message ->
                DreaminaFloatingBanner(
                    message = message,
                    onDismiss = viewModel::dismissBanner,
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Rounded.AutoAwesome,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    },
                )
            }
        }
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

@Composable
private fun InspirationTopHeader(
    config: InspirationConfig?,
    isLoadingConfig: Boolean,
    onBack: (() -> Unit)?,
) {
    val colors = DreaminaTheme.colors
    val (badgeText, badgeTone) = when {
        config == null && isLoadingConfig -> "同步配置中" to BadgeTone.Neutral
        config == null -> "找灵感" to BadgeTone.Neutral
        !config.analysisAvailable -> "分析待配置" to BadgeTone.Warm
        config.analysisProvider == "deepseek" ->
            "DeepSeek · ≤${config.maxVideoSeconds}s · 8次/日" to BadgeTone.Brand

        else -> "百炼音画 · ≤${config.maxVideoSeconds}s · 8次/日" to BadgeTone.Brand
    }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (onBack != null) {
            Surface(
                onClick = onBack,
                shape = CircleShape,
                color = colors.surface,
                border = BorderStroke(1.dp, colors.line),
                modifier = Modifier.size(38.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                        contentDescription = "返回",
                        tint = colors.ink,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
        }
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Text(
                text = "找灵感",
                style = MaterialTheme.typography.headlineSmall,
                color = colors.ink,
            )
            Text(
                text = "参考拆解 · 叙事结构 · 导演简报",
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        DreaminaStatusBadge(
            text = badgeText,
            tone = badgeTone,
        )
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
) {
    val colors = DreaminaTheme.colors
    val keyboard = LocalSoftwareKeyboardController.current
    val searchEnabled = uiState.config?.searchAvailable != false

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 96.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item {
            DreaminaCard {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "搜索参考小剧场",
                        style = MaterialTheme.typography.titleMedium,
                        color = colors.ink,
                    )
                    DreaminaStatusBadge(
                        text = when {
                            uiState.config == null -> "B 站参考"
                            !uiState.config.searchAvailable -> "搜索未启用"
                            uiState.config.searchProvider == "deepseek" -> "DeepSeek 索引"
                            else -> "网页索引"
                        },
                        tone = if (searchEnabled) BadgeTone.Brand else BadgeTone.Warm,
                    )
                }

                Spacer(modifier = Modifier.height(10.dp))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.Top,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    DreaminaTextField(
                        value = uiState.searchQuery,
                        onValueChange = onQueryChange,
                        label = "角色名、搭档或关键词",
                        placeholder = "如：星见雅 × 哲、艾莲日常",
                        modifier = Modifier.weight(1f),
                        enabled = searchEnabled && !uiState.isSearching,
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                        keyboardActions = KeyboardActions(
                            onSearch = {
                                keyboard?.hide()
                                onSearch()
                            },
                        ),
                        trailingIcon = if (uiState.searchQuery.isNotEmpty()) {
                            {
                                Surface(
                                    onClick = { onQueryChange("") },
                                    shape = CircleShape,
                                    color = colors.surfaceSoft,
                                    modifier = Modifier.size(24.dp),
                                ) {
                                    Box(contentAlignment = Alignment.Center) {
                                        Icon(
                                            imageVector = Icons.Rounded.Close,
                                            contentDescription = "清空",
                                            tint = colors.muted,
                                            modifier = Modifier.size(14.dp),
                                        )
                                    }
                                }
                            }
                        } else {
                            null
                        },
                    )
                    DreaminaPrimaryButton(
                        text = "搜索",
                        onClick = {
                            keyboard?.hide()
                            onSearch()
                        },
                        enabled = searchEnabled,
                        loading = uiState.isSearching,
                        modifier = Modifier.padding(top = 6.dp),
                    )
                }

                Spacer(modifier = Modifier.height(12.dp))

                Text(
                    text = "热门绝区零角色直达",
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.muted,
                )
                Spacer(modifier = Modifier.height(8.dp))

                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    InspirationBriefBuilder.quickKeywordPresets.forEach { preset ->
                        DreaminaSelectablePill(
                            selected = uiState.searchQuery.trim() == preset,
                            label = preset,
                            enabled = searchEnabled && !uiState.isSearching,
                            onClick = {
                                keyboard?.hide()
                                onSelectPreset(preset)
                            },
                        )
                    }
                }

                if (uiState.config != null && !uiState.config.searchAvailable) {
                    Spacer(modifier = Modifier.height(12.dp))
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = colors.warmSoft,
                        border = BorderStroke(1.dp, colors.warmLine),
                    ) {
                        Text(
                            text = "当前服务暂未开启 B 站搜索，可直接切换到「提交拆解」粘贴视频链接、上传本地视频或提供字幕稿。",
                            modifier = Modifier.padding(12.dp),
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.warmInk,
                        )
                    }
                }
            }
        }

        if (uiState.isSearching) {
            items(3) {
                DreaminaShimmerBox(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(132.dp),
                    shape = RoundedCornerShape(16.dp),
                )
            }
        } else if (!uiState.searchError.isNullOrBlank()) {
            item {
                DreaminaCard(
                    containerColor = colors.dangerSoft,
                    borderColor = colors.dangerLine,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.ErrorOutline,
                            contentDescription = null,
                            tint = colors.danger,
                            modifier = Modifier.size(18.dp),
                        )
                        Text(
                            text = uiState.searchError,
                            style = MaterialTheme.typography.bodyMedium,
                            color = colors.dangerInk,
                            modifier = Modifier.weight(1f),
                        )
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    DreaminaSecondaryButton(
                        text = "重试搜索",
                        onClick = onSearch,
                        borderColor = colors.dangerLine,
                    )
                }
            }
        } else if (!uiState.hasSearched) {
            item {
                DreaminaEmptyState(
                    icon = {
                        Icon(
                            imageVector = Icons.Outlined.Explore,
                            contentDescription = null,
                            modifier = Modifier.size(26.dp),
                        )
                    },
                    title = "挑选角色或输入关键词",
                    subtitle = "发现高互动《绝区零》小剧场与二创，支持直接打开原视频或一键带入拆解流程",
                )
            }
        } else if (uiState.candidates.isEmpty()) {
            item {
                DreaminaEmptyState(
                    icon = {
                        Icon(
                            imageVector = Icons.Rounded.Search,
                            contentDescription = null,
                            modifier = Modifier.size(26.dp),
                        )
                    },
                    title = "没有找到匹配的候选视频",
                    subtitle = "试试角色全名、搭档组合，或直接切换到「提交拆解」粘贴视频链接",
                    actionLabel = "重新搜索",
                    onAction = onSearch,
                )
            }
        } else {
            item {
                Text(
                    text = "精选候选 (${uiState.candidates.size})",
                    style = MaterialTheme.typography.labelLarge,
                    color = colors.muted,
                    modifier = Modifier.padding(horizontal = 4.dp),
                )
            }
            items(
                items = uiState.candidates,
                key = { it.url },
            ) { candidate ->
                CandidateCard(
                    candidate = candidate,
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
) {
    val colors = DreaminaTheme.colors
    DreaminaCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            DreaminaStatusBadge(
                text = "B 站参考",
                tone = BadgeTone.Brand,
            )
            candidate.publishedAt?.take(10)?.takeIf { it.isNotBlank() }?.let { date ->
                Text(
                    text = date,
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.faint,
                )
            }
        }

        Spacer(modifier = Modifier.height(10.dp))

        Text(
            text = candidate.title.ifBlank { "未命名 B 站视频" },
            style = MaterialTheme.typography.titleMedium,
            color = colors.ink,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )

        Spacer(modifier = Modifier.height(4.dp))

        Text(
            text = candidate.url,
            style = MaterialTheme.typography.bodySmall,
            color = colors.faint,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )

        Spacer(modifier = Modifier.height(14.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            DreaminaSecondaryButton(
                text = "打开原视频",
                onClick = onOpenVideo,
                modifier = Modifier
                    .weight(1f)
                    .height(46.dp),
                borderColor = colors.lineHover,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.OpenInNew,
                        contentDescription = null,
                        modifier = Modifier.size(16.dp),
                    )
                },
            )
            DreaminaPrimaryButton(
                text = "一键拆解",
                onClick = onAnalyze,
                modifier = Modifier
                    .weight(1f)
                    .height(46.dp),
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Rounded.AutoAwesome,
                        contentDescription = null,
                        modifier = Modifier.size(16.dp),
                    )
                },
            )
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

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 96.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        // Card 1: Source material
        item {
            DreaminaCard {
                Text(
                    text = "1. 参考素材来源",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "粘贴 B 站 / 抖音分享文案、上传本地参考视频，或直接提供字幕稿",
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )

                Spacer(modifier = Modifier.height(12.dp))

                DreaminaTextField(
                    value = uiState.sourceUrlInput,
                    onValueChange = { value ->
                        if (value.length <= 4000) {
                            onUpdateFields(value, null, null, null, null, null)
                        }
                    },
                    label = "视频链接或分享文案",
                    placeholder = "粘贴 B 站或抖音链接，也可直接粘贴 App 复制的完整分享文案",
                    singleLine = false,
                    trailingIcon = if (uiState.sourceUrlInput.isNotEmpty()) {
                        {
                            Surface(
                                onClick = { onUpdateFields("", null, null, null, null, null) },
                                shape = CircleShape,
                                color = colors.surfaceSoft,
                                modifier = Modifier.size(24.dp),
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        imageVector = Icons.Rounded.Close,
                                        contentDescription = "清空链接",
                                        tint = colors.muted,
                                        modifier = Modifier.size(14.dp),
                                    )
                                }
                            }
                        }
                    } else {
                        null
                    },
                )

                // Green pill when valid share link extracted
                AnimatedVisibility(visible = !uiState.extractedUrlPreview.isNullOrBlank()) {
                    val previewUrl = uiState.extractedUrlPreview.orEmpty()
                    Surface(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 10.dp),
                        shape = RoundedCornerShape(12.dp),
                        color = colors.successSoft,
                        border = BorderStroke(1.dp, colors.successLine),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 12.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.CheckCircle,
                                contentDescription = null,
                                tint = colors.success,
                                modifier = Modifier.size(18.dp),
                            )
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = "已识别视频链接",
                                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                    color = colors.success,
                                )
                                Text(
                                    text = previewUrl,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.ink,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            Surface(
                                onClick = { onOpenUrl(previewUrl) },
                                shape = CircleShape,
                                color = colors.surface,
                                border = BorderStroke(1.dp, colors.successLine),
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    Icon(
                                        imageVector = Icons.AutoMirrored.Rounded.OpenInNew,
                                        contentDescription = "打开链接",
                                        tint = colors.success,
                                        modifier = Modifier.size(13.dp),
                                    )
                                    Text(
                                        text = "打开",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = colors.success,
                                    )
                                }
                            }
                        }
                    }
                }

                if (uiState.sourceUrlInput.isNotBlank() && uiState.extractedUrlPreview == null) {
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = "未识别到受支持的单视频链接（支持 bilibili.com/video、b23.tv、douyin.com/video、v.douyin.com）",
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.warmInk,
                    )
                }

                Spacer(modifier = Modifier.height(14.dp))
                HorizontalDivider(color = colors.lineSoft)
                Spacer(modifier = Modifier.height(14.dp))

                Text(
                    text = "本地参考视频（可选）",
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                Spacer(modifier = Modifier.height(8.dp))

                val uploaded = uiState.uploadedVideo
                if (uploaded == null) {
                    val videoEnabled = config?.videoAvailable != false && !uiState.isSubmittingReport
                    Surface(
                        onClick = {
                            videoPicker.launch(
                                PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly),
                            )
                        },
                        enabled = videoEnabled,
                        shape = RoundedCornerShape(14.dp),
                        color = colors.surfaceSubtle,
                        border = BorderStroke(1.dp, colors.line),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 14.dp, vertical = 14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Surface(
                                shape = CircleShape,
                                color = colors.brandSoft,
                                modifier = Modifier.size(40.dp),
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        imageVector = Icons.Outlined.VideoFile,
                                        contentDescription = null,
                                        tint = colors.brandInk,
                                        modifier = Modifier.size(20.dp),
                                    )
                                }
                            }
                            Column(
                                modifier = Modifier.weight(1f),
                                verticalArrangement = Arrangement.spacedBy(2.dp),
                            ) {
                                Text(
                                    text = if (config?.videoAvailable == false) {
                                        "服务器暂不支持视频预处理"
                                    } else {
                                        "从相册选择参考视频"
                                    },
                                    style = MaterialTheme.typography.labelLarge,
                                    color = if (videoEnabled) colors.ink else colors.faint,
                                )
                                Text(
                                    text = "MP4 / MOV / WebM · $maxSeconds 秒与 $maxMb MB 以内",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.muted,
                                )
                            }
                        }
                    }
                } else {
                    UploadedVideoCard(
                        item = uploaded,
                        onRemove = onClearLocalVideo,
                    )
                }

                Spacer(modifier = Modifier.height(14.dp))

                DreaminaTextField(
                    value = uiState.transcriptInput,
                    onValueChange = { value ->
                        if (value.length <= 8000) {
                            onUpdateFields(null, value, null, null, null, null)
                        }
                    },
                    label = "字幕稿 / 对白（可选）",
                    placeholder = "没有视频或链接不可用时，可填写带时间码的字幕或完整对白",
                    singleLine = false,
                )
            }
        }

        // Card 2: Creative context
        item {
            DreaminaCard {
                Text(
                    text = "2. 创作设定与互动资料",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
                Spacer(modifier = Modifier.height(12.dp))

                DreaminaTextField(
                    value = uiState.charactersInput,
                    onValueChange = { value ->
                        if (value.length <= 100) {
                            onUpdateFields(null, null, value, null, null, null)
                        }
                    },
                    label = "本次创作的角色（可选）",
                    placeholder = "如：星见雅 × 哲，或菲欧妮 × 小照",
                )

                Spacer(modifier = Modifier.height(8.dp))
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    InspirationBriefBuilder.quickKeywordPresets.forEach { preset ->
                        val currentChars = uiState.charactersInput
                        val selected = currentChars.contains(preset)
                        DreaminaSelectablePill(
                            selected = selected,
                            label = "+ $preset",
                            onClick = {
                                val next = when {
                                    currentChars.isBlank() -> preset
                                    selected -> currentChars
                                    else -> "$currentChars × $preset"
                                }.take(100)
                                onUpdateFields(null, null, next, null, null, null)
                            },
                        )
                    }
                }

                Spacer(modifier = Modifier.height(12.dp))

                DreaminaTextField(
                    value = uiState.creativeDirectionInput,
                    onValueChange = { value ->
                        if (value.length <= 200) {
                            onUpdateFields(null, null, null, value, null, null)
                        }
                    },
                    label = "创作方向（可选）",
                    placeholder = "如：甜蜜互动、角色反差、轻喜剧、轻松调情",
                )

                Spacer(modifier = Modifier.height(12.dp))

                DreaminaTextField(
                    value = uiState.audienceNotesInput,
                    onValueChange = { value ->
                        if (value.length <= 3000) {
                            onUpdateFields(null, null, null, null, value, null)
                        }
                    },
                    label = "评论、弹幕与观众反馈（可选）",
                    placeholder = "如：00:24 弹幕集中讨论两人的眼神反差",
                    singleLine = false,
                )
            }
        }

        // Card 3: Consent & submit
        item {
            DreaminaCard {
                val providerText = if (config?.analysisProvider == "deepseek") {
                    "DeepSeek"
                } else {
                    "阿里云百炼分析服务"
                }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .clickable {
                            onUpdateFields(null, null, null, null, null, !uiState.allowAnalysis)
                        }
                        .padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Checkbox(
                        checked = uiState.allowAnalysis,
                        onCheckedChange = { checked ->
                            onUpdateFields(null, null, null, null, null, checked)
                        },
                        colors = CheckboxDefaults.colors(
                            checkedColor = colors.brand,
                            uncheckedColor = colors.muted,
                        ),
                    )
                    Text(
                        text = "确认将参考素材与设定提交给 $providerText 进行拆解分析",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.ink,
                        modifier = Modifier.weight(1f),
                    )
                }

                if (!uiState.submitError.isNullOrBlank()) {
                    Spacer(modifier = Modifier.height(10.dp))
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = colors.dangerSoft,
                        border = BorderStroke(1.dp, colors.dangerLine),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 12.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.ErrorOutline,
                                contentDescription = null,
                                tint = colors.danger,
                                modifier = Modifier.size(16.dp),
                            )
                            Text(
                                text = uiState.submitError,
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.dangerInk,
                            )
                        }
                    }
                }

                Spacer(modifier = Modifier.height(14.dp))

                DreaminaPrimaryButton(
                    text = if (useLinkOnly) "读取链接并拆解" else "开始拆解",
                    onClick = onSubmit,
                    enabled = !uiState.isSubmittingReport &&
                        uiState.uploadedVideo?.isUploading != true &&
                        config?.analysisAvailable != false,
                    loading = uiState.isSubmittingReport,
                    modifier = Modifier.fillMaxWidth(),
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Rounded.AutoAwesome,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                    },
                )
            }
        }
    }
}

@Composable
private fun UploadedVideoCard(
    item: UploadedReferenceItem,
    onRemove: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val hasError = !item.error.isNullOrBlank()
    Surface(
        shape = RoundedCornerShape(14.dp),
        color = if (hasError) colors.dangerSoft else colors.surfaceSubtle,
        border = BorderStroke(1.dp, if (hasError) colors.dangerLine else colors.line),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.VideoFile,
                    contentDescription = null,
                    tint = if (hasError) colors.danger else colors.brandInk,
                    modifier = Modifier.size(20.dp),
                )
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = item.name,
                        style = MaterialTheme.typography.labelLarge,
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    item.durationSeconds?.let { dur ->
                        Text(
                            text = "时长 ${InspirationBriefBuilder.formatTimecode(dur)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
                }
                DreaminaStatusBadge(
                    text = when {
                        hasError -> "上传异常"
                        item.isUploading -> "${(item.uploadProgress * 100).toInt()}%"
                        else -> "已就绪"
                    },
                    tone = when {
                        hasError -> BadgeTone.Danger
                        item.isUploading -> BadgeTone.Brand
                        else -> BadgeTone.Success
                    },
                )
                Surface(
                    onClick = onRemove,
                    shape = CircleShape,
                    color = colors.surface,
                    border = BorderStroke(1.dp, colors.line),
                    modifier = Modifier.size(28.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Rounded.Close,
                            contentDescription = "移除参考视频",
                            tint = colors.muted,
                            modifier = Modifier.size(14.dp),
                        )
                    }
                }
            }

            if (item.isUploading || item.id != null) {
                DreaminaLiveProgressBar(
                    progress = item.uploadProgress,
                    active = item.isUploading,
                )
            }

            if (hasError) {
                Text(
                    text = item.error.orEmpty(),
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.dangerInk,
                )
            }
        }
    }
}

@Composable
private fun ReportsSectionContent(
    uiState: InspirationUiState,
    onRefresh: () -> Unit,
    onOpenReport: (String) -> Unit,
    onCloseDetail: () -> Unit,
    onSelectSubTab: (ReportSubTab) -> Unit,
    onOpenExternalUrl: (String) -> Unit,
    onGoToAnalyze: () -> Unit,
    onOpenBriefEditor: (InspirationIdea) -> Unit,
) {
    val selected = uiState.selectedReport
    if (selected == null) {
        ReportsListView(
            reports = uiState.reports,
            isLoading = uiState.isLoadingReports,
            errorMessage = uiState.reportsError,
            onRefresh = onRefresh,
            onOpenReport = onOpenReport,
            onGoToAnalyze = onGoToAnalyze,
        )
    } else {
        ReportDetailView(
            record = selected,
            subTab = uiState.reportSubTab,
            onBackToList = onCloseDetail,
            onRefresh = onRefresh,
            onSelectSubTab = onSelectSubTab,
            onOpenExternalUrl = onOpenExternalUrl,
            onGoToAnalyze = onGoToAnalyze,
            onOpenBriefEditor = onOpenBriefEditor,
        )
    }
}

@Composable
private fun ReportsListView(
    reports: List<InspirationReportRecord>,
    isLoading: Boolean,
    errorMessage: String?,
    onRefresh: () -> Unit,
    onOpenReport: (String) -> Unit,
    onGoToAnalyze: () -> Unit,
) {
    val colors = DreaminaTheme.colors

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 96.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "最近拆解 (${reports.size})",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
                DreaminaSecondaryButton(
                    text = "刷新",
                    onClick = onRefresh,
                    loading = isLoading,
                    borderColor = colors.lineHover,
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Outlined.Refresh,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    },
                )
            }
        }

        if (!errorMessage.isNullOrBlank()) {
            item {
                DreaminaCard(
                    containerColor = colors.dangerSoft,
                    borderColor = colors.dangerLine,
                ) {
                    Text(
                        text = errorMessage,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.dangerInk,
                    )
                }
            }
        }

        if (isLoading && reports.isEmpty()) {
            items(3) {
                DreaminaShimmerBox(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(104.dp),
                    shape = RoundedCornerShape(16.dp),
                )
            }
        } else if (reports.isEmpty()) {
            item {
                DreaminaEmptyState(
                    icon = {
                        Icon(
                            imageVector = Icons.Outlined.Description,
                            contentDescription = null,
                            modifier = Modifier.size(26.dp),
                        )
                    },
                    title = "还没有拆解报告",
                    subtitle = "提交一段参考视频、B 站 / 抖音链接或字幕稿，AI 会生成逐段剧本、看点洞察与 3 个新创意",
                    actionLabel = "去提交拆解",
                    onAction = onGoToAnalyze,
                )
            }
        } else {
            items(
                items = reports,
                key = { it.id },
            ) { record ->
                ReportSummaryCard(
                    record = record,
                    onClick = { onOpenReport(record.id) },
                )
            }
        }
    }
}

@Composable
private fun ReportSummaryCard(
    record: InspirationReportRecord,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val pending = InspirationBriefBuilder.isReportPending(record.status)

    DreaminaCard(onClick = onClick) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = record.title.ifBlank { "未命名拆解" },
                modifier = Modifier.weight(1f),
                style = MaterialTheme.typography.titleMedium,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(modifier = Modifier.width(8.dp))
            ReportStatusBadge(status = record.status)
        }

        Spacer(modifier = Modifier.height(8.dp))

        if (pending) {
            Text(
                text = InspirationBriefBuilder.formatReportStage(record.stage, record.status),
                style = MaterialTheme.typography.bodySmall,
                color = colors.brandInk,
            )
            Spacer(modifier = Modifier.height(8.dp))
            PendingStageProgressBar(stage = record.stage, status = record.status)
        } else if (record.status == "failed") {
            Text(
                text = record.error?.takeIf { it.isNotBlank() } ?: "拆解失败，点击查看详情",
                style = MaterialTheme.typography.bodySmall,
                color = colors.dangerInk,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        } else {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (record.characters.isNotBlank()) {
                    DreaminaStatusBadge(
                        text = record.characters,
                        tone = BadgeTone.Neutral,
                    )
                }
                if (record.sourceUrl.isNotBlank()) {
                    Text(
                        text = record.sourceUrl,
                        modifier = Modifier.weight(1f),
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.faint,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }

        if (record.createdAt > 0.0) {
            Spacer(modifier = Modifier.height(8.dp))
            Text(
                text = formatTimestamp(record.createdAt),
                style = MaterialTheme.typography.labelSmall,
                color = colors.faint,
            )
        }
    }
}

@Composable
private fun ReportDetailView(
    record: InspirationReportRecord,
    subTab: ReportSubTab,
    onBackToList: () -> Unit,
    onRefresh: () -> Unit,
    onSelectSubTab: (ReportSubTab) -> Unit,
    onOpenExternalUrl: (String) -> Unit,
    onGoToAnalyze: () -> Unit,
    onOpenBriefEditor: (InspirationIdea) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val content = record.report
    val pending = InspirationBriefBuilder.isReportPending(record.status)

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 96.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        // Navigation bar
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                DreaminaSecondaryButton(
                    text = "返回报告列表",
                    onClick = onBackToList,
                    borderColor = colors.lineHover,
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    },
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (record.sourceUrl.isNotBlank()) {
                        DreaminaSecondaryButton(
                            text = "打开原视频",
                            onClick = { onOpenExternalUrl(record.sourceUrl) },
                            borderColor = colors.lineHover,
                            leadingIcon = {
                                Icon(
                                    imageVector = Icons.AutoMirrored.Rounded.OpenInNew,
                                    contentDescription = null,
                                    modifier = Modifier.size(15.dp),
                                )
                            },
                        )
                    }
                    Surface(
                        onClick = onRefresh,
                        shape = CircleShape,
                        color = colors.surface,
                        border = BorderStroke(1.dp, colors.line),
                        modifier = Modifier.size(44.dp),
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(
                                imageVector = Icons.Outlined.Refresh,
                                contentDescription = "刷新报告",
                                tint = colors.ink,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                    }
                }
            }
        }

        // Report Header Card
        item {
            DreaminaCard {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    ReportStatusBadge(status = record.status)
                    if (content != null) {
                        DreaminaStatusBadge(
                            text = InspirationBriefBuilder.formatCoverageLabel(content),
                            tone = BadgeTone.Neutral,
                        )
                    }
                }
                Spacer(modifier = Modifier.height(10.dp))
                Text(
                    text = content?.title?.ifBlank { record.title } ?: record.title.ifBlank { "拆解报告" },
                    style = MaterialTheme.typography.headlineSmall,
                    color = colors.ink,
                )
                if (record.characters.isNotBlank() || record.creativeDirection.isNotBlank()) {
                    Spacer(modifier = Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (record.characters.isNotBlank()) {
                            DreaminaStatusBadge(
                                text = "角色 · ${record.characters}",
                                tone = BadgeTone.Brand,
                            )
                        }
                        if (record.creativeDirection.isNotBlank()) {
                            DreaminaStatusBadge(
                                text = record.creativeDirection,
                                tone = BadgeTone.Warm,
                            )
                        }
                    }
                }
            }
        }

        if (pending) {
            item {
                DreaminaCard(
                    containerColor = colors.brandSoft.copy(alpha = 0.45f),
                    borderColor = colors.brandLine,
                ) {
                    Text(
                        text = InspirationBriefBuilder.formatReportStage(record.stage, record.status),
                        style = MaterialTheme.typography.titleMedium,
                        color = colors.brandInk,
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    PendingStageProgressBar(stage = record.stage, status = record.status)
                    Spacer(modifier = Modifier.height(10.dp))
                    Text(
                        text = "每 4 秒自动刷新进度。你可以先返回「找参考」继续浏览，稍后再来看完整报告。",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
            }
        } else if (record.status == "failed") {
            item {
                DreaminaCard(
                    containerColor = colors.dangerSoft,
                    borderColor = colors.dangerLine,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.ErrorOutline,
                            contentDescription = null,
                            tint = colors.danger,
                            modifier = Modifier.size(20.dp),
                        )
                        Text(
                            text = "拆解未完成",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.dangerInk,
                        )
                    }
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = record.error?.takeIf { it.isNotBlank() } ?: "拆解失败，请调整素材后重新提交。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = colors.dangerInk,
                    )
                    Spacer(modifier = Modifier.height(12.dp))
                    DreaminaSecondaryButton(
                        text = "重新提交素材",
                        onClick = onGoToAnalyze,
                        borderColor = colors.dangerLine,
                    )
                }
            }
        } else if (content != null) {
            // Sub-tab switcher: 内容拆解 / 创作点子
            item {
                DreaminaSegmentedControl(
                    options = ReportSubTab.entries,
                    selected = subTab,
                    label = { tab ->
                        if (tab == ReportSubTab.IDEAS && content.ideas.isNotEmpty()) {
                            "${tab.label} (${content.ideas.size})"
                        } else {
                            tab.label
                        }
                    },
                    onSelect = onSelectSubTab,
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            if (subTab == ReportSubTab.CONTENT) {
                item {
                    SummaryCard(content = content)
                }

                if (content.timeline.isNotEmpty()) {
                    item {
                        SectionHeadingRow(
                            title = "叙事时间轴",
                            subtitle = "共 ${content.timeline.size} 个节奏节点",
                        )
                    }
                    itemsIndexed(
                        items = content.timeline,
                        key = { index, seg -> "${seg.start}-${seg.end}-$index" },
                    ) { index, segment ->
                        TimelineSegmentCard(
                            segment = segment,
                            isLast = index == content.timeline.lastIndex,
                        )
                    }
                }

                if (content.insights.isNotEmpty()) {
                    item {
                        SectionHeadingRow(
                            title = "亮点洞察",
                            subtitle = if (content.audienceBasis == "user_notes") {
                                "结合你提供的互动反馈推断"
                            } else {
                                "基于剧情与画面推断 · 暂无外部留存数据"
                            },
                        )
                    }
                    itemsIndexed(
                        items = content.insights,
                        key = { index, insight -> "${insight.at}-${insight.observation}-$index" },
                    ) { _, insight ->
                        InsightCard(insight = insight)
                    }
                }
            } else {
                if (content.ideas.isEmpty()) {
                    item {
                        DreaminaEmptyState(
                            icon = {
                                Icon(
                                    imageVector = Icons.Outlined.Lightbulb,
                                    contentDescription = null,
                                    modifier = Modifier.size(26.dp),
                                )
                            },
                            title = "暂无创作点子",
                            subtitle = "可以先查看「内容拆解」中的时间轴和亮点洞察",
                        )
                    }
                } else {
                    itemsIndexed(
                        items = content.ideas,
                        key = { index, idea -> "${idea.title}-$index" },
                    ) { index, idea ->
                        IdeaCard(
                            index = index,
                            idea = idea,
                            onEditBrief = { onOpenBriefEditor(idea) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SummaryCard(content: InspirationReportContent) {
    val colors = DreaminaTheme.colors
    DreaminaCard {
        Text(
            text = "剧情摘要",
            style = MaterialTheme.typography.titleMedium,
            color = colors.ink,
        )
        Spacer(modifier = Modifier.height(8.dp))
        Text(
            text = content.summary,
            style = MaterialTheme.typography.bodyLarge,
            color = colors.ink,
        )

        val notes = buildList {
            if (content.coverage == "link_page") {
                add("本次从链接读到了网页标题与简介，可据此设计新创意；完整时间轴需取得原片音画或字幕。")
            }
            InspirationBriefBuilder.formatSpeechNote(content)?.let { add(it) }
            addAll(content.warnings.filter { it.isNotBlank() })
        }

        if (notes.isNotEmpty()) {
            Spacer(modifier = Modifier.height(12.dp))
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                notes.forEach { note ->
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = colors.warmSoft,
                        border = BorderStroke(1.dp, colors.warmLine),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.Top,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.Info,
                                contentDescription = null,
                                tint = colors.warmInk,
                                modifier = Modifier
                                    .padding(top = 1.dp)
                                    .size(15.dp),
                            )
                            Text(
                                text = note,
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.warmInk,
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SectionHeadingRow(
    title: String,
    subtitle: String,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = 4.dp, start = 2.dp, end = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            color = colors.ink,
        )
        Text(
            text = subtitle,
            style = MaterialTheme.typography.labelMedium,
            color = colors.muted,
        )
    }
}

@Composable
private fun TimelineSegmentCard(
    segment: InspirationSegment,
    isLast: Boolean,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .height(IntrinsicSize.Min),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        // Timeline rail + dot
        Column(
            modifier = Modifier
                .width(18.dp)
                .fillMaxHeight(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Spacer(modifier = Modifier.height(18.dp))
            Box(
                modifier = Modifier
                    .size(10.dp)
                    .clip(CircleShape)
                    .background(colors.brand)
                    .border(2.dp, colors.brandSoft, CircleShape),
            )
            if (!isLast) {
                Box(
                    modifier = Modifier
                        .width(2.dp)
                        .weight(1f)
                        .padding(top = 4.dp)
                        .background(colors.line),
                )
            }
        }

        DreaminaCard(
            modifier = Modifier.weight(1f),
            contentPadding = PaddingValues(14.dp),
        ) {
            DreaminaStatusBadge(
                text = InspirationBriefBuilder.formatInterval(segment.start, segment.end),
                tone = BadgeTone.Brand,
            )
            Spacer(modifier = Modifier.height(8.dp))
            Text(
                text = segment.beat,
                style = MaterialTheme.typography.bodyMedium,
                color = colors.ink,
            )

            if (segment.dialogue.isNotBlank()) {
                Spacer(modifier = Modifier.height(8.dp))
                TimelineAnnotationLine(
                    label = "对白",
                    content = segment.dialogue,
                    containerColor = colors.surfaceSubtle,
                    labelColor = colors.brandInk,
                )
            }
            if (segment.screenText.isNotBlank()) {
                Spacer(modifier = Modifier.height(6.dp))
                TimelineAnnotationLine(
                    label = "画面字",
                    content = segment.screenText,
                    containerColor = colors.surfaceSubtle,
                    labelColor = colors.muted,
                )
            }
            if (segment.uncertainty.isNotBlank()) {
                Spacer(modifier = Modifier.height(6.dp))
                TimelineAnnotationLine(
                    label = "待核对",
                    content = segment.uncertainty,
                    containerColor = colors.warmSoft,
                    labelColor = colors.warmInk,
                )
            }
        }
    }
}

@Composable
private fun TimelineAnnotationLine(
    label: String,
    content: String,
    containerColor: androidx.compose.ui.graphics.Color,
    labelColor: androidx.compose.ui.graphics.Color,
) {
    val colors = DreaminaTheme.colors
    Surface(
        shape = RoundedCornerShape(8.dp),
        color = containerColor,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                color = labelColor,
                modifier = Modifier.padding(top = 2.dp),
            )
            Text(
                text = content,
                style = MaterialTheme.typography.bodySmall,
                color = colors.ink,
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@Composable
private fun InsightCard(insight: InspirationInsight) {
    val colors = DreaminaTheme.colors
    DreaminaCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (insight.at != null) {
                DreaminaStatusBadge(
                    text = InspirationBriefBuilder.formatTimecode(insight.at),
                    tone = BadgeTone.Warm,
                )
            }
            Text(
                text = insight.observation,
                style = MaterialTheme.typography.titleSmall,
                color = colors.ink,
                modifier = Modifier.weight(1f),
            )
        }

        Spacer(modifier = Modifier.height(10.dp))

        Surface(
            shape = RoundedCornerShape(10.dp),
            color = colors.brandSoft.copy(alpha = 0.55f),
            border = BorderStroke(1.dp, colors.brandLine),
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(10.dp),
                verticalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                Text(
                    text = "吸引力假设",
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.brandInk,
                )
                Text(
                    text = insight.hypothesis,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.ink,
                )
            }
        }

        if (insight.audienceEvidence.isNotBlank()) {
            Spacer(modifier = Modifier.height(8.dp))
            Surface(
                shape = RoundedCornerShape(10.dp),
                color = colors.warmSoft,
                border = BorderStroke(1.dp, colors.warmLine),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(10.dp),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    Text(
                        text = "互动佐证",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.warmInk,
                    )
                    Text(
                        text = insight.audienceEvidence,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.warmInk,
                    )
                }
            }
        }
    }
}

@Composable
private fun IdeaCard(
    index: Int,
    idea: InspirationIdea,
    onEditBrief: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val badgeNum = String.format(Locale.US, "%02d", index + 1)

    DreaminaCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Surface(
                shape = RoundedCornerShape(8.dp),
                color = colors.brandSoft,
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Text(
                    text = "点子 $badgeNum",
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.brandInk,
                )
            }
            Text(
                text = idea.title,
                style = MaterialTheme.typography.titleMedium,
                color = colors.ink,
                modifier = Modifier.weight(1f),
            )
        }

        Spacer(modifier = Modifier.height(10.dp))

        Text(
            text = idea.premise,
            style = MaterialTheme.typography.bodyMedium,
            color = colors.ink,
        )

        Spacer(modifier = Modifier.height(12.dp))

        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            IdeaBeatRow(label = "前 3 秒", text = idea.opening)
            IdeaBeatRow(label = "中段互动", text = idea.interaction)
            IdeaBeatRow(label = "结尾收束", text = idea.ending)
            Surface(
                shape = RoundedCornerShape(10.dp),
                color = colors.warmSoft,
                border = BorderStroke(1.dp, colors.warmLine),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.Top,
                ) {
                    Text(
                        text = "叙事借法",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.warmInk,
                        modifier = Modifier.padding(top = 2.dp),
                    )
                    Text(
                        text = idea.borrow,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.warmInk,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(14.dp))

        DreaminaPrimaryButton(
            text = "编辑制作简报",
            onClick = onEditBrief,
            modifier = Modifier.fillMaxWidth(),
            leadingIcon = {
                Icon(
                    imageVector = Icons.Outlined.EditNote,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                )
            },
        )
    }
}

@Composable
private fun IdeaBeatRow(
    label: String,
    text: String,
) {
    val colors = DreaminaTheme.colors
    Surface(
        shape = RoundedCornerShape(10.dp),
        color = colors.surfaceSubtle,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                color = colors.brandInk,
                modifier = Modifier
                    .width(56.dp)
                    .padding(top = 2.dp),
            )
            Text(
                text = text,
                style = MaterialTheme.typography.bodySmall,
                color = colors.ink,
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@Composable
private fun ReportStatusBadge(status: String) {
    val tone = when (status) {
        "queued" -> BadgeTone.Warm
        "running" -> BadgeTone.Brand
        "completed" -> BadgeTone.Success
        "failed" -> BadgeTone.Danger
        else -> BadgeTone.Neutral
    }
    DreaminaStatusBadge(
        text = InspirationBriefBuilder.formatReportStatus(status),
        tone = tone,
    )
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
    val infinite = rememberInfiniteTransition(label = "stagePulse")
    val pulse by infinite.animateFloat(
        initialValue = 0f,
        targetValue = 0.06f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1200, easing = LinearEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "stagePulseValue",
    )
    DreaminaLiveProgressBar(
        progress = (baseProgress + pulse).coerceIn(0.08f, 0.96f),
        active = true,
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

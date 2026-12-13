package xyz.dreaminastudio.feature.inspiration

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.EditNote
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
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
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
import xyz.dreaminastudio.core.designsystem.studioEntrance
import xyz.dreaminastudio.core.model.InspirationCandidate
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
        Column(modifier = Modifier.fillMaxSize().imePadding()) {
            InspirationTopHeader(onBack = onBack)
            InspirationTabs(
                current = uiState.currentSection,
                reportCount = uiState.reports.size,
                hasPending = uiState.hasPendingReports,
                onSelect = viewModel::selectSection,
            )

            when (uiState.currentSection) {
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
private fun InspirationTopHeader(onBack: (() -> Unit)?) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth()
            .padding(start = if (onBack == null) 18.dp else 6.dp, end = 18.dp, top = 6.dp, bottom = 6.dp)
            .heightIn(min = 48.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (onBack != null) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Rounded.ArrowBack, "返回", tint = colors.ink)
            }
        }
        Text("找灵感", style = MaterialTheme.typography.headlineMedium, color = colors.ink)
    }
}

@Composable
private fun InspirationTabs(
    current: InspirationSection,
    reportCount: Int,
    hasPending: Boolean,
    onSelect: (InspirationSection) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val largeText = LocalDensity.current.fontScale > 1.2f
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val indicator by animateFloatAsState(
        targetValue = current.ordinal.toFloat(),
        animationSpec = if (motion) tween(260) else snap(),
        label = "inspirationTabPosition",
    )
    Row(
        modifier = Modifier.fillMaxWidth().selectableGroup().height(IntrinsicSize.Min)
            .drawBehind {
                val tabWidth = size.width / InspirationSection.entries.size
                val center = (indicator + 0.5f) * tabWidth
                val x = if (layoutDirection == LayoutDirection.Rtl) size.width - center else center
                val width = 28.dp.toPx()
                val height = 3.dp.toPx()
                drawRoundRect(
                    color = colors.brand,
                    topLeft = Offset(x - width / 2, size.height - height),
                    size = Size(width, height),
                    cornerRadius = CornerRadius(height / 2),
                )
            },
    ) {
        InspirationSection.entries.forEach { section ->
            val selected = section == current
            val labelColor by animateColorAsState(
                targetValue = if (selected) colors.ink else colors.muted,
                animationSpec = if (motion) tween(180) else snap(),
                label = "inspirationTabColor",
            )
            val reports = section == InspirationSection.REPORTS
            val title = when {
                largeText && reports -> "报告"
                largeText && section == InspirationSection.ANALYZE -> "拆解"
                reports && reportCount > 0 -> "${section.label} $reportCount"
                else -> section.label
            }
            Box(
                modifier = Modifier.weight(1f).fillMaxHeight()
                    .selectable(selected = selected, role = Role.Tab, onClick = { onSelect(section) })
                    .heightIn(min = 48.dp),
                contentAlignment = Alignment.Center,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = title,
                        style = if (selected) MaterialTheme.typography.titleSmall else MaterialTheme.typography.bodyMedium,
                        color = labelColor,
                        modifier = Modifier.weight(1f, fill = false).padding(vertical = 10.dp),
                    )
                    if (reports && hasPending) {
                        Box(Modifier.size(7.dp).background(colors.brand, CircleShape)
                            .semantics { contentDescription = "有报告生成中" })
                    }
                }
            }
        }
    }
    HorizontalDivider(color = colors.lineSoft)
}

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

    LazyColumn(
        modifier = Modifier.fillMaxSize().studioEntrance(),
        contentPadding = PaddingValues(start = 18.dp, end = 18.dp, top = 18.dp, bottom = 32.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp),
    ) {
        item {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    DreaminaTextField(
                        value = uiState.searchQuery,
                        onValueChange = onQueryChange,
                        label = "角色、搭档或关键词",
                        placeholder = "如：星见雅 × 哲",
                        modifier = Modifier.weight(1f),
                        enabled = searchEnabled && !uiState.isSearching,
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                        keyboardActions = KeyboardActions(onSearch = {
                            keyboard?.hide()
                            onSearch()
                        }),
                        trailingIcon = if (uiState.searchQuery.isNotEmpty()) {
                            {
                                IconButton(onClick = { onQueryChange("") }) {
                                    Icon(Icons.Rounded.Close, "清空搜索", tint = colors.muted)
                                }
                            }
                        } else null,
                    )
                    Surface(
                        onClick = { keyboard?.hide(); onSearch() },
                        enabled = searchEnabled && !uiState.isSearching,
                        modifier = Modifier.padding(top = 6.dp).size(56.dp),
                        color = if (searchEnabled) colors.ink else colors.surfaceSoft,
                        shape = MaterialTheme.shapes.medium,
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            if (uiState.isSearching) {
                                CircularProgressIndicator(Modifier.size(22.dp), color = colors.onInk, strokeWidth = 2.dp)
                            } else {
                                Icon(Icons.Rounded.Search, "搜索", tint = if (searchEnabled) colors.onInk else colors.faint)
                            }
                        }
                    }
                }
                Text(
                    text = when {
                        !searchEnabled -> "B 站搜索暂未启用"
                        uiState.config == null -> "B 站小剧场"
                        uiState.config.searchProvider == "deepseek" -> "B 站小剧场 · DeepSeek 索引"
                        else -> "B 站小剧场 · 网页索引"
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = if (searchEnabled) colors.muted else colors.warmInk,
                )
            }
        }
        if (searchEnabled) {
            item {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("绝区零热门角色", style = MaterialTheme.typography.titleMedium, color = colors.ink)
                    val columns = if (LocalDensity.current.fontScale > 1.3f) 2 else 3
                    InspirationBriefBuilder.quickKeywordPresets.chunked(columns).forEach { presets ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            presets.forEach { preset ->
                                val selected = uiState.searchQuery.trim() == preset
                                Surface(
                                    onClick = { keyboard?.hide(); onSelectPreset(preset) },
                                    modifier = Modifier.weight(1f),
                                    enabled = !uiState.isSearching,
                                    shape = MaterialTheme.shapes.medium,
                                    color = if (selected) colors.brandSoft else colors.surface,
                                ) {
                                    Box(Modifier.heightIn(min = 48.dp).padding(8.dp), contentAlignment = Alignment.Center) {
                                        Text(
                                            text = preset,
                                            style = MaterialTheme.typography.labelLarge,
                                            color = if (selected) colors.brandInk else colors.ink,
                                        )
                                    }
                                }
                            }
                        }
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
        } else if (!uiState.hasSearched || !searchEnabled) {
            item {
                HorizontalDivider(color = colors.lineSoft)
                Row(
                    modifier = Modifier.fillMaxWidth()
                        .clickable(role = Role.Button) { keyboard?.hide(); onGoToAnalyze() }
                        .padding(vertical = 18.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Icon(Icons.Outlined.VideoFile, null, tint = colors.brandInk)
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("拆解已有素材", style = MaterialTheme.typography.titleMedium, color = colors.ink)
                        Text("视频链接、本地视频或字幕稿", style = MaterialTheme.typography.bodySmall, color = colors.muted)
                    }
                    Icon(Icons.AutoMirrored.Rounded.ArrowForward, null, tint = colors.muted)
                }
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
                    title = "没找到相关视频",
                    subtitle = "试试角色全名或搭档组合",
                    actionLabel = "重新搜索",
                    onAction = onSearch,
                )
            }
        } else {
            item {
                Text(
                    text = "相关视频 · ${uiState.candidates.size}",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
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

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CandidateCard(
    candidate: InspirationCandidate,
    onOpenVideo: () -> Unit,
    onAnalyze: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(
            text = candidate.title.ifBlank { "未命名 B 站视频" },
            style = MaterialTheme.typography.titleMedium,
            color = colors.ink,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )

        Spacer(modifier = Modifier.height(4.dp))

        candidate.publishedAt?.take(10)?.takeIf { it.isNotBlank() }?.let { date ->
            Text(date, style = MaterialTheme.typography.bodySmall, color = colors.muted)
        }
        Text(
            text = candidate.url,
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )

        FlowRow(
            modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            TextButton(onClick = onOpenVideo) {
                Icon(Icons.AutoMirrored.Rounded.OpenInNew, null, tint = colors.muted, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text("原视频", color = colors.ink)
            }
            TextButton(onClick = onAnalyze) {
                Icon(Icons.Rounded.AutoAwesome, null, tint = colors.brandInk, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text("一键拆解", color = colors.brandInk)
            }
        }
        HorizontalDivider(color = colors.lineSoft)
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
        modifier = Modifier.fillMaxSize().studioEntrance(),
        contentPadding = PaddingValues(start = 18.dp, end = 18.dp, top = 18.dp, bottom = 32.dp),
        verticalArrangement = Arrangement.spacedBy(24.dp),
    ) {
        item {
            Column(modifier = Modifier.fillMaxWidth()) {
                Text(
                    text = "参考素材",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
                val analysisInfo = when {
                    config == null && uiState.isLoadingConfig -> "正在同步配置…"
                    config == null -> null
                    !config.analysisAvailable -> "分析服务待配置"
                    config.analysisProvider == "deepseek" -> "DeepSeek · 最长 $maxSeconds 秒 · 每日 8 次"
                    else -> "百炼音画 · 最长 $maxSeconds 秒 · 每日 8 次"
                }
                if (analysisInfo != null) {
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = analysisInfo,
                        style = MaterialTheme.typography.bodySmall,
                        color = if (config?.analysisAvailable == false) colors.warmInk else colors.muted,
                    )
                }

                Spacer(modifier = Modifier.height(12.dp))

                DreaminaTextField(
                    value = uiState.sourceUrlInput,
                    onValueChange = { value ->
                        if (value.length <= 4000) {
                            onUpdateFields(value, null, null, null, null, null)
                        }
                    },
                    label = "视频链接或分享文案",
                    placeholder = "粘贴 B 站或抖音链接、分享文案",
                    singleLine = false,
                    trailingIcon = if (uiState.sourceUrlInput.isNotEmpty()) {
                        {
                            IconButton(onClick = { onUpdateFields("", null, null, null, null, null) }) {
                                Icon(Icons.Rounded.Close, "清空链接", tint = colors.muted)
                            }
                        }
                    } else {
                        null
                    },
                )

                AnimatedVisibility(visible = !uiState.extractedUrlPreview.isNullOrBlank()) {
                    val previewUrl = uiState.extractedUrlPreview.orEmpty()
                    Surface(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 10.dp),
                        shape = RoundedCornerShape(12.dp),
                        color = colors.successSoft,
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
                            IconButton(onClick = { onOpenUrl(previewUrl) }) {
                                Icon(Icons.AutoMirrored.Rounded.OpenInNew, "打开链接", tint = colors.success)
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
                        color = colors.surface,
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 14.dp, vertical = 14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Icon(Icons.Outlined.VideoFile, null, tint = if (videoEnabled) colors.ink else colors.faint)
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
                    placeholder = "粘贴带时间码的字幕或完整对白",
                    singleLine = false,
                )
            }
        }

        item {
            Column(modifier = Modifier.fillMaxWidth()) {
                Text(
                    text = "创作设定",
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

        item {
            Column(modifier = Modifier.fillMaxWidth()) {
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
                IconButton(onClick = onRemove) {
                    Icon(Icons.Rounded.Close, "移除参考视频", tint = colors.muted)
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
        modifier = Modifier.fillMaxSize().studioEntrance(),
        contentPadding = PaddingValues(start = 18.dp, end = 18.dp, top = 8.dp, bottom = 32.dp),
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
                IconButton(onClick = onRefresh, enabled = !isLoading) {
                    if (isLoading) {
                        CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = colors.brand)
                    } else {
                        Icon(Icons.Outlined.Refresh, "刷新报告", tint = colors.ink)
                    }
                }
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
                    subtitle = "从视频、链接或字幕稿开始",
                    actionLabel = "提交拆解",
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
                maxLines = 2,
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
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                if (record.characters.isNotBlank()) {
                    Text(record.characters, style = MaterialTheme.typography.bodySmall, color = colors.muted)
                }
                if (record.sourceUrl.isNotBlank()) {
                    Text(
                        text = record.sourceUrl,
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

@OptIn(ExperimentalLayoutApi::class)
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
        modifier = Modifier.fillMaxSize().studioEntrance(),
        contentPadding = PaddingValues(start = 18.dp, end = 18.dp, top = 8.dp, bottom = 32.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        // Navigation bar
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                TextButton(onClick = onBackToList, modifier = Modifier.weight(1f, fill = false)) {
                    Icon(Icons.AutoMirrored.Rounded.ArrowBack, null, tint = colors.ink)
                    Spacer(Modifier.width(6.dp))
                    Text("报告列表", color = colors.ink)
                }
                Row {
                    if (record.sourceUrl.isNotBlank()) {
                        IconButton(onClick = { onOpenExternalUrl(record.sourceUrl) }) {
                            Icon(Icons.AutoMirrored.Rounded.OpenInNew, "打开原视频", tint = colors.ink)
                        }
                    }
                    IconButton(onClick = onRefresh) {
                        Icon(Icons.Outlined.Refresh, "刷新报告", tint = colors.ink)
                    }
                }
            }
        }

        item {
            Column(modifier = Modifier.fillMaxWidth()) {
                FlowRow(
                    modifier = Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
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
                    Text(
                        text = listOf(record.characters, record.creativeDirection).filter { it.isNotBlank() }.joinToString(" · "),
                        style = MaterialTheme.typography.bodyMedium,
                        color = colors.muted,
                    )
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
                        text = "进度每 4 秒刷新，可稍后回来查看。",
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
    Column(modifier = Modifier.fillMaxWidth()) {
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
    Column(
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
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

        Column(modifier = Modifier.weight(1f).padding(vertical = 8.dp)) {
            Text(
                text = InspirationBriefBuilder.formatInterval(segment.start, segment.end),
                style = MaterialTheme.typography.titleSmall,
                color = colors.brandInk,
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

        Text("吸引力假设", style = MaterialTheme.typography.labelMedium, color = colors.muted)
        Text(insight.hypothesis, style = MaterialTheme.typography.bodyMedium, color = colors.ink)

        if (insight.audienceEvidence.isNotBlank()) {
            Spacer(modifier = Modifier.height(8.dp))
            Text("互动佐证", style = MaterialTheme.typography.labelMedium, color = colors.muted)
            Text(insight.audienceEvidence, style = MaterialTheme.typography.bodyMedium, color = colors.ink)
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
            Text(badgeNum, style = MaterialTheme.typography.titleMedium, color = colors.brandInk)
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
            IdeaBeatRow(label = "叙事借法", text = idea.borrow)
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
    // The shared bar interpolates stage changes and draws its own moving highlight.
    DreaminaLiveProgressBar(
        progress = baseProgress,
        active = DreaminaTheme.appearance.enableMotionEffects,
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

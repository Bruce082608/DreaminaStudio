package xyz.dreaminastudio.feature.tasks

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.lazy.staggeredgrid.LazyVerticalStaggeredGrid
import androidx.compose.foundation.lazy.staggeredgrid.StaggeredGridCells
import androidx.compose.foundation.lazy.staggeredgrid.StaggeredGridItemSpan
import androidx.compose.foundation.lazy.staggeredgrid.items
import androidx.compose.foundation.lazy.staggeredgrid.rememberLazyStaggeredGridState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.outlined.CreateNewFolder
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaAmbientBackdrop
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaProgressiveTopBar
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentRun

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TasksScreen(
    viewModel: TasksViewModel,
    okHttpClient: OkHttpClient,
    onRemix: (AgentRun) -> Unit,
    onNavigateToCreate: () -> Unit,
    modifier: Modifier = Modifier,
    onOpenDirectorConversation: ((String) -> Unit)? = null,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val serverConfig by viewModel.serverConfig.collectAsStateWithLifecycle()
    val colors = DreaminaTheme.colors

    var nowEpochMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(uiState.inFlightRuns.isNotEmpty()) {
        while (uiState.inFlightRuns.isNotEmpty()) {
            nowEpochMs = System.currentTimeMillis()
            delay(1000L)
        }
    }

    LaunchedEffect(uiState.bannerMessage) {
        if (uiState.bannerMessage != null) {
            delay(3500L)
            viewModel.dismissBanner()
        }
    }

    var showCreateFolderSheet by remember { mutableStateOf(false) }
    var renameTarget by remember { mutableStateOf<Pair<String, String>?>(null) }
    var deleteFolderTarget by remember { mutableStateOf<Pair<String, String>?>(null) }

    if (uiState.openedGroupKey != null && uiState.viewerState == null) {
        BackHandler { viewModel.closeGroup() }
    }

    val gridState = rememberLazyStaggeredGridState()
    val shouldLoadMore by remember {
        derivedStateOf {
            val layoutInfo = gridState.layoutInfo
            val lastVisible = layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            layoutInfo.totalItemsCount > 4 && lastVisible >= layoutInfo.totalItemsCount - 3
        }
    }
    LaunchedEffect(shouldLoadMore, uiState.nextCursor, uiState.isLoadingMore) {
        if (shouldLoadMore &&
            uiState.nextCursor != null &&
            !uiState.isLoadingMore &&
            !uiState.isLoadingHistory &&
            uiState.openedGroupKey == null
        ) {
            viewModel.loadMoreHistory()
        }
    }

    val density = LocalDensity.current
    val appearance = DreaminaTheme.appearance
    val floatingDockPadding = LocalFloatingDockPadding.current
    val statusBarTop = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    var topBarHeightPx by remember { mutableIntStateOf(0) }
    val topBarHeightDp = if (topBarHeightPx > 0) {
        with(density) { topBarHeightPx.toDp() }
    } else {
        statusBarTop + 72.dp
    }

    val activeChainKeys = remember(uiState.inFlightRuns) {
        uiState.inFlightRuns.map { TasksFilterEngine.taskChainKey(it) }.toSet()
    }
    val openedGroupRuns = remember(uiState.openedGroupDetail?.runs, activeChainKeys) {
        TasksFilterEngine.collapseRunsForDisplay(
            runs = uiState.openedGroupDetail?.runs.orEmpty(),
            activeChainKeys = activeChainKeys,
        )
    }

    Box(
        modifier = modifier.fillMaxSize(),
    ) {
        DreaminaAmbientBackdrop(
            appearance = appearance,
            modifier = Modifier.fillMaxSize(),
        )

        PullToRefreshBox(
            isRefreshing = uiState.isRefreshing,
            onRefresh = viewModel::refresh,
            modifier = Modifier.fillMaxSize(),
        ) {
            LazyVerticalStaggeredGrid(
                columns = StaggeredGridCells.Fixed(2),
                state = gridState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(
                    start = 16.dp,
                    end = 16.dp,
                    top = topBarHeightDp + 2.dp,
                    bottom = floatingDockPadding + 16.dp,
                ),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalItemSpacing = 12.dp,
            ) {
                    // Search, filter pills, and mode switch
                    item(key = "controls_header", span = StaggeredGridItemSpan.FullLine) {
                        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            SearchFieldBar(
                                query = uiState.searchQuery,
                                onQueryChange = viewModel::setSearchQuery,
                            )

                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                GalleryCategory.entries.forEach { category ->
                                    val count = when (category) {
                                        GalleryCategory.ALL -> uiState.historyCounts?.all
                                        GalleryCategory.SINGLE -> uiState.historyCounts?.single
                                        GalleryCategory.DIRECTOR -> uiState.historyCounts?.director
                                        GalleryCategory.FAILED -> uiState.historyCounts?.failed
                                    }
                                    val pillLabel = if (count != null && count > 0) {
                                        "${category.label} $count"
                                    } else {
                                        category.label
                                    }
                                    DreaminaSelectablePill(
                                        selected = uiState.selectedCategory == category.raw,
                                        label = pillLabel,
                                        onClick = { viewModel.setCategory(category.raw) },
                                    )
                                }
                            }

                            DreaminaSegmentedControl(
                                options = GalleryBrowseMode.entries,
                                selected = uiState.browseMode,
                                label = { it.label },
                                icon = { mode ->
                                    Icon(
                                        imageVector = if (mode == GalleryBrowseMode.ARTWORKS) {
                                            Icons.Outlined.Collections
                                        } else {
                                            Icons.Outlined.Folder
                                        },
                                        contentDescription = null,
                                        modifier = Modifier.size(16.dp),
                                    )
                                },
                                onSelect = viewModel::setBrowseMode,
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                    }

                    // Error banner if present
                    if (!uiState.errorMessage.isNullOrBlank()) {
                        item(key = "error_banner", span = StaggeredGridItemSpan.FullLine) {
                            Surface(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(12.dp),
                                color = colors.dangerSoft,
                                border = BorderStroke(1.dp, colors.dangerLine),
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                ) {
                                    Text(
                                        text = uiState.errorMessage.orEmpty(),
                                        style = MaterialTheme.typography.bodySmall,
                                        color = colors.dangerInk,
                                        modifier = Modifier.weight(1f),
                                    )
                                    IconButton(
                                        onClick = viewModel::dismissError,
                                        modifier = Modifier.size(24.dp),
                                    ) {
                                        Icon(
                                            imageVector = Icons.Rounded.Close,
                                            contentDescription = "关闭",
                                            modifier = Modifier.size(16.dp),
                                            tint = colors.dangerInk,
                                        )
                                    }
                                }
                            }
                        }
                    }

                    // In-flight live tasks section
                    if (uiState.inFlightRuns.isNotEmpty()) {
                        item(key = "inflight_header", span = StaggeredGridItemSpan.FullLine) {
                            SectionHeaderRow(
                                title = "进行中",
                                badgeText = "${uiState.inFlightRuns.size}",
                            )
                        }
                        items(
                            items = uiState.inFlightRuns,
                            key = { "inflight_${it.id}" },
                            span = { StaggeredGridItemSpan.FullLine },
                        ) { run ->
                            InFlightTaskCard(
                                run = run,
                                contract = uiState.contractState.contract,
                                nowEpochMs = nowEpochMs,
                                onCancel = { viewModel.cancelRun(run.id) },
                                onToggleAutoRetry = { enabled ->
                                    viewModel.toggleAutoRetry(run.id, enabled)
                                },
                            )
                        }
                    }

                    // Content branch: Opened folder drill-down vs Artworks Wall vs Folders list
                    val openedKey = uiState.openedGroupKey
                    if (openedKey != null) {
                        val detail = uiState.openedGroupDetail
                        val openedGroup = uiState.historyGroups.firstOrNull { it.id == openedKey }
                        val effectiveKind = detail?.kind ?: openedGroup?.kind ?: "folder"
                        val directorConversationId = openedGroup?.conversationId?.takeIf { it.isNotBlank() }
                            ?: detail?.plans?.firstOrNull { !it.conversationId.isNullOrBlank() }?.conversationId
                        item(key = "opened_group_bar", span = StaggeredGridItemSpan.FullLine) {
                            OpenedGroupHeaderBar(
                                title = detail?.title ?: openedGroup?.title.orEmpty(),
                                kind = effectiveKind,
                                totalCount = detail?.total ?: detail?.runs?.size ?: 0,
                                isSystem = detail?.system ?: openedGroup?.system ?: true,
                                onBack = viewModel::closeGroup,
                                onRename = {
                                    renameTarget = openedKey to (detail?.title ?: openedGroup?.title.orEmpty())
                                },
                                onDeleteFolder = {
                                    deleteFolderTarget = openedKey to (detail?.title ?: openedGroup?.title.orEmpty())
                                },
                                conversationId = directorConversationId,
                                onOpenDirectorConversation = onOpenDirectorConversation,
                            )
                        }

                        if (uiState.isLoadingGroupDetail && detail == null) {
                            items(4, key = { "group_shimmer_$it" }) { idx ->
                                DreaminaShimmerBox(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .aspectRatio(if (idx % 2 == 0) 0.78f else 1.2f),
                                    shape = RoundedCornerShape(16.dp),
                                )
                            }
                        } else {
                            val groupRuns = openedGroupRuns
                            if (groupRuns.isEmpty()) {
                                item(key = "group_empty", span = StaggeredGridItemSpan.FullLine) {
                                    DreaminaEmptyState(
                                        icon = {
                                            Icon(
                                                imageVector = Icons.Outlined.Folder,
                                                contentDescription = null,
                                                modifier = Modifier.size(24.dp),
                                            )
                                        },
                                        title = "该分组暂无作品",
                                        subtitle = "在作品详情中点击「移动到文件夹」即可归档到此分组。",
                                    )
                                }
                            } else {
                                items(
                                    items = groupRuns,
                                    key = { "group_run_${it.id}" },
                                ) { run ->
                                    ArtworkGalleryCard(
                                        run = run,
                                        contract = uiState.contractState.contract,
                                        serverConfig = serverConfig,
                                        onClick = { viewModel.openViewer(run) },
                                    )
                                }
                            }
                        }
                    } else if (uiState.browseMode == GalleryBrowseMode.ARTWORKS) {
                        item(key = "artworks_header", span = StaggeredGridItemSpan.FullLine) {
                            SectionHeaderRow(
                                title = "作品墙",
                                badgeText = if (uiState.galleryRuns.isNotEmpty()) "${uiState.galleryRuns.size}" else null,
                            )
                        }

                        if (uiState.isLoadingHistory && uiState.galleryRuns.isEmpty()) {
                            items(6, key = { "wall_shimmer_$it" }) { idx ->
                                DreaminaShimmerBox(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .aspectRatio(if (idx % 3 == 0) 0.72f else if (idx % 2 == 0) 1.0f else 1.33f),
                                    shape = RoundedCornerShape(16.dp),
                                )
                            }
                        } else if (uiState.galleryRuns.isEmpty()) {
                            item(key = "artworks_empty", span = StaggeredGridItemSpan.FullLine) {
                                val hasFilter = uiState.searchQuery.isNotBlank() ||
                                    uiState.selectedCategory != GalleryCategory.ALL.raw
                                DreaminaEmptyState(
                                    icon = {
                                        Icon(
                                            imageVector = Icons.Outlined.AutoAwesome,
                                            contentDescription = null,
                                            modifier = Modifier.size(24.dp),
                                        )
                                    },
                                    title = if (hasFilter) "没有匹配的作品" else "画廊还是空的",
                                    subtitle = if (hasFilter) {
                                        "试试切换筛选分类或清空搜索关键词。"
                                    } else {
                                        "前往「创作」发起你的第一条视频或图像生成任务吧。"
                                    },
                                    actionLabel = if (hasFilter) "查看全部" else "去创作",
                                    onAction = {
                                        if (hasFilter) {
                                            viewModel.setSearchQuery("")
                                            viewModel.setCategory(GalleryCategory.ALL.raw)
                                        } else {
                                            onNavigateToCreate()
                                        }
                                    },
                                )
                            }
                        } else {
                            items(
                                items = uiState.galleryRuns,
                                key = { "artwork_${it.id}" },
                            ) { run ->
                                ArtworkGalleryCard(
                                    run = run,
                                    contract = uiState.contractState.contract,
                                    serverConfig = serverConfig,
                                    onClick = { viewModel.openViewer(run) },
                                )
                            }

                            if (uiState.nextCursor != null) {
                                item(key = "load_more_artworks", span = StaggeredGridItemSpan.FullLine) {
                                    LoadMoreFooter(
                                        isLoading = uiState.isLoadingMore,
                                        onLoadMore = viewModel::loadMoreHistory,
                                    )
                                }
                            }
                        }
                    } else {
                        // FOLDERS browse mode
                        item(key = "folders_toolbar", span = StaggeredGridItemSpan.FullLine) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                SectionHeaderRow(
                                    title = "分组与文件夹",
                                    badgeText = if (uiState.historyGroups.isNotEmpty()) "${uiState.historyGroups.size}" else null,
                                )

                                Surface(
                                    onClick = { showCreateFolderSheet = true },
                                    modifier = Modifier.tactilePress(),
                                    shape = CircleShape,
                                    color = colors.brandSoft,
                                    border = BorderStroke(1.dp, colors.brandLine),
                                ) {
                                    Row(
                                        modifier = Modifier.padding(horizontal = 11.dp, vertical = 6.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                                    ) {
                                        Icon(
                                            imageVector = Icons.Outlined.CreateNewFolder,
                                            contentDescription = null,
                                            modifier = Modifier.size(15.dp),
                                            tint = colors.brandInk,
                                        )
                                        Text(
                                            text = "新建文件夹",
                                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                            color = colors.brandInk,
                                        )
                                    }
                                }
                            }
                        }

                        if (uiState.isLoadingHistory && uiState.historyGroups.isEmpty()) {
                            items(
                                count = 4,
                                key = { "folder_shimmer_$it" },
                                span = { StaggeredGridItemSpan.FullLine },
                            ) {
                                DreaminaShimmerBox(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .height(108.dp),
                                    shape = RoundedCornerShape(16.dp),
                                )
                            }
                        } else if (uiState.historyGroups.isEmpty()) {
                            item(key = "folders_empty", span = StaggeredGridItemSpan.FullLine) {
                                DreaminaEmptyState(
                                    icon = {
                                        Icon(
                                            imageVector = Icons.Outlined.Folder,
                                            contentDescription = null,
                                            modifier = Modifier.size(24.dp),
                                        )
                                    },
                                    title = "暂无分组记录",
                                    subtitle = "新建文件夹或完成创作任务后，可在此按项目分类浏览。",
                                    actionLabel = "新建文件夹",
                                    onAction = { showCreateFolderSheet = true },
                                )
                            }
                        } else {
                            items(
                                items = uiState.historyGroups,
                                key = { "group_${it.id}" },
                                span = { StaggeredGridItemSpan.FullLine },
                            ) { group ->
                                HistoryGroupCard(
                                    group = group,
                                    serverConfig = serverConfig,
                                    onOpen = { viewModel.openGroup(group.id) },
                                    onRename = { renameTarget = group.id to group.title },
                                    onDeleteFolder = { deleteFolderTarget = group.id to group.title },
                                    onOpenDirectorConversation = onOpenDirectorConversation,
                                )
                            }

                            if (uiState.nextCursor != null) {
                                item(key = "load_more_folders", span = StaggeredGridItemSpan.FullLine) {
                                    LoadMoreFooter(
                                        isLoading = uiState.isLoadingMore,
                                        onLoadMore = viewModel::loadMoreHistory,
                                    )
                                }
                            }
                        }
                    }
                }
            }

        // Progressive Frosted Top Header
        DreaminaProgressiveTopBar(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .onSizeChanged { topBarHeightPx = it.height },
            contentPadding = PaddingValues(
                start = 18.dp,
                end = 18.dp,
                top = statusBarTop + 12.dp,
                bottom = 16.dp,
            ),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "任务与作品",
                        style = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.ink,
                    )
                    Spacer(modifier = Modifier.height(2.dp))
                    val totalCount = uiState.historyCounts?.all ?: uiState.galleryRuns.size
                    Text(
                        text = if (uiState.inFlightRuns.isNotEmpty()) {
                            "${uiState.inFlightRuns.size} 个任务正在实时渲染 · 共 $totalCount 件作品"
                        } else {
                            "已归档 $totalCount 件创作作品"
                        },
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }

                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (uiState.inFlightRuns.isNotEmpty()) {
                        DreaminaStatusBadge(
                            text = "进行中 ${uiState.inFlightRuns.size}",
                            tone = BadgeTone.Brand,
                        )
                    }
                    Surface(
                        onClick = viewModel::refresh,
                        modifier = Modifier
                            .size(36.dp)
                            .tactilePress(),
                        shape = CircleShape,
                        color = colors.glassSurfaceStrong,
                        border = BorderStroke(
                            width = 0.8.dp,
                            brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
                        ),
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(
                                imageVector = Icons.Outlined.Refresh,
                                contentDescription = "刷新",
                                modifier = Modifier.size(18.dp),
                                tint = colors.ink,
                            )
                        }
                    }
                }
            }
        }

        // Floating feedback banner
        AnimatedVisibility(
            visible = !uiState.bannerMessage.isNullOrBlank() && uiState.viewerState == null,
            enter = fadeIn() + slideInVertically { it / 2 },
            exit = fadeOut() + slideOutVertically { it / 2 },
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .padding(
                    start = 20.dp,
                    end = 20.dp,
                    bottom = floatingDockPadding + 16.dp,
                ),
        ) {
            DreaminaFloatingBanner(
                message = uiState.bannerMessage.orEmpty(),
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Rounded.CheckCircle,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                },
                onDismiss = viewModel::dismissBanner,
            )
        }
    }

    // Fullscreen dark cinema media viewer
    uiState.viewerState?.let { viewerState ->
        FullscreenMediaViewer(
            viewerState = viewerState,
            contractState = uiState.contractState,
            serverConfig = serverConfig,
            okHttpClient = okHttpClient,
            exportState = uiState.exportState,
            folders = uiState.folders,
            unfiledKey = uiState.unfiledKey,
            onClose = viewModel::closeViewer,
            onSaveToGallery = { url, filename, mime ->
                viewModel.saveToGallery(url, filename, mime)
            },
            onShareMedia = { ctx, url, filename, mime ->
                viewModel.shareMedia(ctx, url, filename, mime)
            },
            onRemix = onRemix,
            onOpenFollowUp = { run, kind ->
                viewModel.openFollowUpSheet(run, kind)
            },
            onMoveToFolder = { runId, folderKey ->
                viewModel.moveRuns(listOf(runId), folderKey)
            },
            onCreateFolder = viewModel::createFolder,
            onDeleteRun = viewModel::deleteRun,
        )
    }

    // Follow-up finalize / upscale bottom sheet
    uiState.followUpSheetState?.let { sheetState ->
        FollowUpBottomSheet(
            sheetState = sheetState,
            contract = uiState.contractState.contract,
            creditBalance = uiState.creditBalance,
            onUpdateUpscaleOption = viewModel::updateUpscaleOption,
            onSubmit = viewModel::submitFollowUp,
            onDismiss = viewModel::closeFollowUpSheet,
        )
    }

    if (showCreateFolderSheet) {
        CreateFolderSheet(
            onConfirm = viewModel::createFolder,
            onDismiss = { showCreateFolderSheet = false },
        )
    }

    renameTarget?.let { (key, initialName) ->
        RenameGroupSheet(
            initialName = initialName,
            onConfirm = { nextName -> viewModel.renameGroup(key, nextName) },
            onDismiss = { renameTarget = null },
        )
    }

    deleteFolderTarget?.let { (key, name) ->
        AlertDialog(
            onDismissRequest = { deleteFolderTarget = null },
            containerColor = colors.surfaceOpaque,
            title = { Text("删除文件夹") },
            text = { Text("确定删除文件夹「$name」吗？其中的作品将被移至「未归档」，不会删除作品本身。") },
            confirmButton = {
                TextButton(
                    onClick = {
                        deleteFolderTarget = null
                        viewModel.deleteFolder(key)
                    },
                ) {
                    Text("确认删除", color = colors.dangerInk)
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteFolderTarget = null }) {
                    Text("取消")
                }
            },
        )
    }
}

@Composable
private fun SearchFieldBar(
    query: String,
    onQueryChange: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .shadow(
                elevation = if (colors.isDark) 6.dp else 3.dp,
                shape = CircleShape,
                ambientColor = Color.Black.copy(alpha = if (colors.isDark) 0.28f else 0.06f),
                spotColor = colors.brand.copy(alpha = 0.10f),
                clip = false,
            ),
        shape = CircleShape,
        color = colors.glassSurfaceStrong,
        border = BorderStroke(
            width = 0.9.dp,
            brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
        ),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 15.dp, vertical = 11.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Icon(
                imageVector = Icons.Outlined.Search,
                contentDescription = "搜索",
                modifier = Modifier.size(18.dp),
                tint = colors.muted,
            )
            Box(modifier = Modifier.weight(1f)) {
                if (query.isEmpty()) {
                    Text(
                        text = "搜索提示词、模型或任务 ID…",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.faint,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                BasicTextField(
                    value = query,
                    onValueChange = onQueryChange,
                    singleLine = true,
                    textStyle = MaterialTheme.typography.bodySmall.copy(color = colors.ink),
                    cursorBrush = SolidColor(colors.brand),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            if (query.isNotEmpty()) {
                Surface(
                    onClick = { onQueryChange("") },
                    shape = CircleShape,
                    color = colors.surfaceSoft,
                    modifier = Modifier.size(22.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Rounded.Close,
                            contentDescription = "清空搜索",
                            modifier = Modifier.size(13.dp),
                            tint = colors.muted,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SectionHeaderRow(
    title: String,
    badgeText: String? = null,
) {
    val colors = DreaminaTheme.colors
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        modifier = Modifier.padding(top = 4.dp, bottom = 2.dp),
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
            color = colors.ink,
        )
        if (!badgeText.isNullOrBlank()) {
            Surface(
                shape = CircleShape,
                color = colors.surfaceSoft,
                border = BorderStroke(0.5.dp, colors.line),
            ) {
                Text(
                    text = badgeText,
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontFeatureSettings = "tnum",
                        fontWeight = FontWeight.SemiBold,
                    ),
                    color = colors.muted,
                )
            }
        }
    }
}

@Composable
private fun LoadMoreFooter(
    isLoading: Boolean,
    onLoadMore: () -> Unit,
) {
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 8.dp),
        contentAlignment = Alignment.Center,
    ) {
        DreaminaSecondaryButton(
            text = if (isLoading) "正在加载更多…" else "加载更多作品",
            onClick = onLoadMore,
            loading = isLoading,
        )
    }
}

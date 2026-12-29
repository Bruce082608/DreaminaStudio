package xyz.dreaminastudio.feature.tasks

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.lazy.staggeredgrid.LazyStaggeredGridItemScope
import androidx.compose.foundation.lazy.staggeredgrid.LazyVerticalStaggeredGrid
import androidx.compose.foundation.lazy.staggeredgrid.StaggeredGridCells
import androidx.compose.foundation.lazy.staggeredgrid.StaggeredGridItemSpan
import androidx.compose.foundation.lazy.staggeredgrid.items
import androidx.compose.foundation.lazy.staggeredgrid.rememberLazyStaggeredGridState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.FilterList
import androidx.compose.material.icons.outlined.CreateNewFolder
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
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
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalFloatingDockPadding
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
    val motion = DreaminaTheme.appearance.enableMotionEffects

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

    val historyGrid = rememberLazyStaggeredGridState()
    val gridState = if (uiState.openedGroupKey == null) historyGrid else rememberLazyStaggeredGridState()
    val shouldLoadMore by remember(gridState) {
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

    val floatingDockPadding = LocalFloatingDockPadding.current
    var searching by rememberSaveable { mutableStateOf(uiState.searchQuery.isNotEmpty()) }
    val showSearch = searching && uiState.openedGroupKey == null
    val searchPivot = if (LocalLayoutDirection.current == LayoutDirection.Ltr) 1f else 0f
    val searchFraction = if (motion) {
        animateFloatAsState(if (showSearch) 1f else 0f, tween(210), label = "gallerySearch")
    } else null
    val hasFilter = uiState.searchQuery.isNotBlank() || uiState.selectedCategory != GalleryCategory.ALL.raw
    val closeSearch: () -> Unit = {
        searching = false
        if (uiState.searchQuery.isNotEmpty()) viewModel.setSearchQuery("")
    }
    val clearFilters = {
        closeSearch()
        viewModel.setCategory(GalleryCategory.ALL.raw)
    }
    BackHandler(enabled = searching && uiState.openedGroupKey == null && uiState.viewerState == null) {
        closeSearch()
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

    Box(modifier = modifier.fillMaxSize().background(colors.bg)) {
        Column(Modifier.fillMaxSize().statusBarsPadding()) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
                    .then(if (searchFraction == null) Modifier else Modifier.graphicsLayer {
                        // Switch the actual field immediately so focus never waits for the transition.
                        val fraction = if (showSearch) searchFraction.value else 1f - searchFraction.value
                        transformOrigin = TransformOrigin(searchPivot, 0.5f)
                        scaleX = 1f - (if (showSearch) 0.22f else 0.06f) * (1f - fraction)
                        alpha = fraction
                    }),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (showSearch) {
                    SearchFieldBar(
                        query = uiState.searchQuery,
                        onQueryChange = viewModel::setSearchQuery,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(onClick = closeSearch) { Text("取消", color = colors.ink) }
                } else {
                    Text(
                        text = "任务与作品",
                        style = MaterialTheme.typography.headlineMedium.copy(fontSize = 24.sp),
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    if (uiState.openedGroupKey == null) {
                        if (uiState.browseMode == GalleryBrowseMode.FOLDERS) {
                            IconButton(onClick = { showCreateFolderSheet = true }) {
                                Icon(Icons.Outlined.CreateNewFolder, contentDescription = "新建文件夹", tint = colors.brandInk)
                            }
                        }
                        IconButton(onClick = { searching = true }) {
                            Icon(Icons.Outlined.Search, contentDescription = "搜索作品", tint = colors.ink)
                        }
                    }
                    IconButton(onClick = viewModel::refresh) {
                        Icon(Icons.Outlined.Refresh, contentDescription = "刷新", tint = colors.ink)
                    }
                }
            }
            if (uiState.openedGroupKey == null) {
                GalleryControls(
                    state = uiState,
                    onSelectMode = viewModel::setBrowseMode,
                    onSelectCategory = viewModel::setCategory,
                )
            }
            PullToRefreshBox(
                isRefreshing = uiState.isRefreshing,
                onRefresh = viewModel::refresh,
                modifier = Modifier.weight(1f).fillMaxWidth(),
            ) {
                LazyVerticalStaggeredGrid(
                    columns = StaggeredGridCells.Adaptive(136.dp),
                    state = gridState,
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(
                        start = 16.dp,
                        end = 16.dp,
                        top = 12.dp,
                        bottom = floatingDockPadding + 16.dp,
                    ),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalItemSpacing = 12.dp,
                ) {
                    // Error banner if present
                    if (!uiState.errorMessage.isNullOrBlank()) {
                        item(key = "error_banner", span = StaggeredGridItemSpan.FullLine) {
                            Surface(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(12.dp),
                                color = colors.dangerSoft,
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
                    if (uiState.inFlightRuns.isNotEmpty() && uiState.openedGroupKey == null) {
                        if (uiState.inFlightRuns.size > 1) {
                            item(key = "inflight_header", span = StaggeredGridItemSpan.FullLine) {
                                Text(
                                    text = "进行中 · ${uiState.inFlightRuns.size}",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = colors.ink,
                                    modifier = galleryItemMotion(motion),
                                )
                            }
                        }
                        items(
                            items = uiState.inFlightRuns,
                            key = { "inflight_${it.id}" },
                            span = { StaggeredGridItemSpan.FullLine },
                        ) { run ->
                            InFlightTaskCard(
                                run = run,
                                modifier = galleryItemMotion(motion),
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
                                        title = "分组内暂无作品",
                                        subtitle = if (effectiveKind == "director") "此对话还没有生成作品。" else "还没有作品归档到这里。",
                                        actionLabel = "返回文件夹",
                                        onAction = viewModel::closeGroup,
                                    )
                                }
                            } else {
                                items(
                                    items = groupRuns,
                                    key = { "group_run_${it.id}" },
                                ) { run ->
                                    ArtworkGalleryCard(
                                        run = run,
                                        modifier = galleryItemMotion(motion),
                                        contract = uiState.contractState.contract,
                                        serverConfig = serverConfig,
                                        onClick = { viewModel.openViewer(run) },
                                    )
                                }
                            }
                        }
                    } else if (uiState.browseMode == GalleryBrowseMode.ARTWORKS) {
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
                                DreaminaEmptyState(
                                    icon = {
                                        Icon(
                                            imageVector = if (hasFilter) Icons.Outlined.Search else Icons.Outlined.AutoAwesome,
                                            contentDescription = null,
                                            modifier = Modifier.size(24.dp),
                                        )
                                    },
                                    title = if (hasFilter) "没有匹配的作品" else "暂无作品",
                                    subtitle = when {
                                        hasFilter -> "换个关键词或清除筛选条件。"
                                        uiState.inFlightRuns.isNotEmpty() -> "任务完成后，作品会显示在这里。"
                                        else -> "生成的图片和视频会显示在这里。"
                                    },
                                    actionLabel = if (hasFilter) "清除筛选" else "去创作",
                                    onAction = if (hasFilter) clearFilters else onNavigateToCreate,
                                )
                            }
                        } else {
                            items(
                                items = uiState.galleryRuns,
                                key = { "artwork_${it.id}" },
                            ) { run ->
                                ArtworkGalleryCard(
                                    run = run,
                                    modifier = galleryItemMotion(motion),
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
                                    title = if (hasFilter) "没有匹配的分组" else "暂无文件夹",
                                    subtitle = if (hasFilter) "换个关键词或清除筛选条件。" else "按项目整理作品。",
                                    actionLabel = if (hasFilter) "清除筛选" else "新建文件夹",
                                    onAction = { if (hasFilter) clearFilters() else showCreateFolderSheet = true },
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
                                    modifier = galleryItemMotion(motion),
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
        }

        // Floating feedback banner
        AnimatedVisibility(
            visible = !uiState.bannerMessage.isNullOrBlank() && uiState.viewerState == null,
            enter = if (motion) fadeIn() + slideInVertically { it / 2 } else EnterTransition.None,
            exit = if (motion) fadeOut() + slideOutVertically { it / 2 } else ExitTransition.None,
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
            onRetryDetail = viewModel::retryViewerDetail,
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

private fun LazyStaggeredGridItemScope.galleryItemMotion(enabled: Boolean): Modifier =
    if (enabled) Modifier.animateItem(
        fadeInSpec = tween(170),
        placementSpec = tween(240),
        fadeOutSpec = tween(110),
    ) else Modifier

@Composable
private fun SearchFieldBar(
    query: String,
    onQueryChange: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val focusRequester = remember { FocusRequester() }
    val focusManager = LocalFocusManager.current
    LaunchedEffect(Unit) { if (query.isEmpty()) focusRequester.requestFocus() }
    Surface(modifier = modifier, shape = RoundedCornerShape(10.dp), color = colors.surface) {
        Row(
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                .padding(start = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Icon(
                imageVector = Icons.Outlined.Search,
                contentDescription = "搜索",
                modifier = Modifier.size(18.dp),
                tint = colors.muted,
            )
            Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
                if (query.isEmpty()) {
                    Text(
                        text = "提示词、模型或任务 ID",
                        style = MaterialTheme.typography.bodyMedium,
                        color = colors.muted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                BasicTextField(
                    value = query,
                    onValueChange = onQueryChange,
                    singleLine = true,
                    textStyle = MaterialTheme.typography.bodyMedium.copy(color = colors.ink),
                    cursorBrush = SolidColor(colors.brand),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { focusManager.clearFocus() }),
                    modifier = Modifier.fillMaxWidth().focusRequester(focusRequester).padding(vertical = 12.dp),
                )
            }
            if (query.isNotEmpty()) {
                IconButton(onClick = { onQueryChange("") }) {
                    Icon(Icons.Rounded.Close, contentDescription = "清空搜索", tint = colors.muted)
                }
            }
        }
    }
}

@Composable
private fun GalleryControls(
    state: TasksUiState,
    onSelectMode: (GalleryBrowseMode) -> Unit,
    onSelectCategory: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    var expanded by remember { mutableStateOf(false) }
    val current = GalleryCategory.entries.firstOrNull { it.raw == state.selectedCategory } ?: GalleryCategory.ALL
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val modeIndex = state.browseMode.ordinal.toFloat()
    val indicator = if (motion) animateFloatAsState(modeIndex, tween(230), label = "galleryMode") else null
    val gap = 16.dp
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(
            modifier = Modifier.weight(1f).wrapContentWidth(Alignment.Start).width(IntrinsicSize.Max)
                .selectableGroup().drawBehind {
                    val step = (size.width + gap.toPx()) / GalleryBrowseMode.entries.size
                    val center = step * ((indicator?.value ?: modeIndex) + 0.5f) - gap.toPx() / 2
                    val x = if (layoutDirection == LayoutDirection.Ltr) center else size.width - center
                    val y = size.height - 1.5.dp.toPx()
                    drawLine(
                        colors.brand, Offset(x - 12.5.dp.toPx(), y), Offset(x + 12.5.dp.toPx(), y),
                        strokeWidth = 3.dp.toPx(), cap = StrokeCap.Round,
                    )
                },
            horizontalArrangement = Arrangement.spacedBy(gap),
        ) {
            GalleryBrowseMode.entries.forEach { mode ->
                val selected = mode == state.browseMode
                val tint = if (selected) colors.ink else colors.muted
                Box(
                    modifier = Modifier.weight(1f)
                        .selectable(selected = selected, role = Role.Tab, onClick = { onSelectMode(mode) })
                        .heightIn(min = 48.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = mode.label,
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                        color = if (motion) animateColorAsState(tint, tween(160), label = "galleryTab").value else tint,
                        modifier = Modifier.padding(vertical = 10.dp),
                    )
                }
            }
        }
        Box {
            val tint = if (current == GalleryCategory.ALL) colors.muted else colors.brandInk
            TextButton(onClick = { expanded = true }, contentPadding = PaddingValues(horizontal = 6.dp)) {
                Icon(Icons.Outlined.FilterList, contentDescription = "筛选", tint = tint, modifier = Modifier.size(18.dp))
                if (motion) {
                    AnimatedContent(
                        targetState = current.label,
                        label = "galleryFilter",
                    ) { label -> Text(label, color = tint, modifier = Modifier.padding(start = 6.dp)) }
                } else {
                    Text(current.label, color = tint, modifier = Modifier.padding(start = 6.dp))
                }
            }
            DropdownMenu(
                expanded = expanded,
                onDismissRequest = { expanded = false },
                containerColor = colors.surfaceElevated,
            ) {
                GalleryCategory.entries.forEach { category ->
                    val count = when (category) {
                        GalleryCategory.ALL -> state.historyCounts?.all
                        GalleryCategory.SINGLE -> state.historyCounts?.single
                        GalleryCategory.DIRECTOR -> state.historyCounts?.director
                        GalleryCategory.FAILED -> state.historyCounts?.failed
                    }
                    DropdownMenuItem(
                        text = {
                            Text(
                                text = if (count == null) category.label else "${category.label}  $count",
                                color = if (category == current) colors.brandInk else colors.ink,
                            )
                        },
                        trailingIcon = {
                            if (category == current) {
                                Icon(Icons.Outlined.Check, contentDescription = "已选中", tint = colors.brandInk)
                            }
                        },
                        onClick = {
                            expanded = false
                            onSelectCategory(category.raw)
                        },
                    )
                }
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
            text = if (isLoading) "正在加载…" else "加载更多",
            onClick = onLoadMore,
            loading = isLoading,
        )
    }
}

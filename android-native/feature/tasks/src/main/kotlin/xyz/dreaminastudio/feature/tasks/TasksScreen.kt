package xyz.dreaminastudio.feature.tasks

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.core.VisibilityThreshold
import androidx.compose.animation.slideInHorizontally
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.staggeredgrid.LazyStaggeredGridState
import androidx.compose.foundation.lazy.staggeredgrid.LazyVerticalStaggeredGrid
import androidx.compose.foundation.lazy.staggeredgrid.StaggeredGridCells
import androidx.compose.foundation.lazy.staggeredgrid.StaggeredGridItemSpan
import androidx.compose.foundation.lazy.staggeredgrid.items
import androidx.compose.foundation.lazy.staggeredgrid.itemsIndexed
import androidx.compose.foundation.lazy.staggeredgrid.rememberLazyStaggeredGridState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioFill
import xyz.dreaminastudio.core.designsystem.StudioBarAction
import xyz.dreaminastudio.core.designsystem.StudioDialog
import xyz.dreaminastudio.core.designsystem.StudioFab
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuDivider
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioNavButton
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.StudioPage
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioSearchField
import xyz.dreaminastudio.core.designsystem.StudioSectionTitle
import xyz.dreaminastudio.core.designsystem.StudioSplitActions
import xyz.dreaminastudio.core.designsystem.StudioSwap
import xyz.dreaminastudio.core.designsystem.StudioTabBarHeight
import xyz.dreaminastudio.core.designsystem.rememberStudioRefresh
import xyz.dreaminastudio.core.designsystem.studioFadeBehindTabBar
import xyz.dreaminastudio.core.designsystem.studioItem
import xyz.dreaminastudio.core.designsystem.studioRowShape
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
    val motion = DreaminaTheme.motion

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
    val groupGrid = remember(uiState.openedGroupKey ?: "") { LazyStaggeredGridState() }
    val gridState = if (uiState.openedGroupKey == null) historyGrid else groupGrid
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

    var searching by rememberSaveable { mutableStateOf(uiState.searchQuery.isNotEmpty()) }
    val openedKey = uiState.openedGroupKey
    val showSearch = searching && openedKey == null
    val hasFilter = uiState.searchQuery.isNotBlank() || uiState.selectedCategory != GalleryCategory.ALL.raw
    val closeSearch: () -> Unit = {
        searching = false
        if (uiState.searchQuery.isNotEmpty()) viewModel.setSearchQuery("")
    }
    val clearFilters = {
        closeSearch()
        viewModel.setCategory(GalleryCategory.ALL.raw)
    }
    BackHandler(enabled = showSearch && uiState.viewerState == null) { closeSearch() }

    val activeChainKeys = remember(uiState.inFlightRuns) {
        uiState.inFlightRuns.map { TasksFilterEngine.taskChainKey(it) }.toSet()
    }
    val openedGroupRuns = remember(uiState.openedGroupDetail?.runs, activeChainKeys) {
        TasksFilterEngine.collapseRunsForDisplay(
            runs = uiState.openedGroupDetail?.runs.orEmpty(),
            activeChainKeys = activeChainKeys,
        )
    }

    // What the opened folder is called and what can be done with it.
    val groupDetail = uiState.openedGroupDetail
    val openedGroup = uiState.historyGroups.firstOrNull { it.id == openedKey }
    val groupKind = groupDetail?.kind ?: openedGroup?.kind ?: "folder"
    val groupTitle = (groupDetail?.title ?: openedGroup?.title).orEmpty()
    val groupIsSystem = groupDetail?.system ?: openedGroup?.system ?: true
    val groupConversation = if (groupKind != "director") null else {
        openedGroup?.conversationId?.takeIf { it.isNotBlank() }
            ?: groupDetail?.plans?.firstOrNull { !it.conversationId.isNullOrBlank() }?.conversationId
    }

    val listBottom = StudioTabBarHeight + 20.dp + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    val showFab = openedKey == null && !showSearch && uiState.browseMode == GalleryBrowseMode.FOLDERS
    val refresh = rememberStudioRefresh(uiState.isRefreshing, viewModel::refresh)

    StudioPage(
        modifier = modifier,
        bigTitle = when {
            openedKey != null -> groupTitle.ifBlank { "分组" }
            showSearch -> null
            else -> "任务"
        },
        leading = {
            StudioNavButton(
                back = when {
                    openedKey != null -> viewModel::closeGroup
                    showSearch -> closeSearch
                    else -> null
                },
            )
        },
        center = {
            AnimatedVisibility(
                visible = showSearch,
                enter = if (motion.on) motion.come() + slideInHorizontally(motion.page(IntOffset.VisibilityThreshold)) { it / 6 } else EnterTransition.None,
                exit = motion.hide,
            ) {
                val focus = LocalFocusManager.current
                StudioSearchField(
                    query = uiState.searchQuery,
                    onQueryChange = viewModel::setSearchQuery,
                    modifier = Modifier.fillMaxWidth().padding(start = 52.dp, end = 52.dp),
                    placeholder = "提示词、模型或任务编号",
                    autoFocus = uiState.searchQuery.isEmpty(),
                    onSearch = { focus.clearFocus() },
                )
            }
        },
        trailing = {
            StudioSwap(openedKey to showSearch, contentAlignment = Alignment.CenterEnd) { (opened, search) ->
                if (opened != null) {
                    GroupMenuButton(
                        kind = groupKind,
                        isSystem = groupIsSystem,
                        onOpenConversation = if (groupConversation != null && onOpenDirectorConversation != null) {
                            { onOpenDirectorConversation(groupConversation) }
                        } else null,
                        onRename = { renameTarget = opened to groupTitle },
                        onDelete = { deleteFolderTarget = opened to groupTitle },
                        onRefresh = refresh::ask,
                    )
                } else {
                    GalleryActions(
                        state = uiState,
                        showSearch = !search,
                        onSearch = { searching = true },
                        onSelectCategory = viewModel::setCategory,
                        onRefresh = refresh::ask,
                    )
                }
            }
        },
    ) {
        PullToRefreshBox(
            isRefreshing = refresh.shown,
            onRefresh = refresh::ask,
            modifier = Modifier.fillMaxSize(),
        ) {
            CompositionLocalProvider(LocalStudioFill provides colors.surfaceSoft) {
                AnimatedContent(
                    targetState = openedKey, modifier = Modifier.fillMaxSize(),
                    transitionSpec = { motion.deeper(inwards = targetState != null) }, label = "folder",
                ) { opened ->
                    // On its way out a folder keeps showing what it held.
                    val held = remember { mutableStateOf(groupDetail to openedGroupRuns) }
                    if (opened == openedKey) held.value = groupDetail to openedGroupRuns
                    val (shownDetail, shownRuns) = held.value
                    LazyVerticalStaggeredGrid(
                        columns = StaggeredGridCells.Adaptive(136.dp),
                        state = if (opened == null) historyGrid else groupGrid,
                        modifier = Modifier.fillMaxSize().studioFadeBehindTabBar(),
                        contentPadding = PaddingValues(
                            start = StudioMetrics.PageMargin,
                            end = StudioMetrics.PageMargin,
                            top = 16.dp,
                            bottom = listBottom + if (showFab) 72.dp else 0.dp,
                        ),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                        verticalItemSpacing = 0.dp,
                    ) {
                        if (opened == null) {
                            item(key = "browse_mode", span = StaggeredGridItemSpan.FullLine) {
                                DreaminaSegmentedControl(
                                    options = GalleryBrowseMode.entries,
                                    selected = uiState.browseMode,
                                    label = { it.label },
                                    onSelect = viewModel::setBrowseMode,
                                    modifier = Modifier.fillMaxWidth().padding(bottom = 14.dp),
                                )
                            }
                        }

                        if (!uiState.errorMessage.isNullOrBlank()) {
                            item(key = "error_banner", span = StaggeredGridItemSpan.FullLine) {
                                StudioNote(
                                    text = uiState.errorMessage.orEmpty(),
                                    modifier = Modifier.padding(bottom = 12.dp),
                                    tone = BadgeTone.Danger,
                                    onClose = viewModel::dismissError,
                                )
                            }
                        }

                        if (uiState.inFlightRuns.isNotEmpty() && opened == null) {
                            item(key = "inflight_header", span = StaggeredGridItemSpan.FullLine) {
                                GalleryHeading("进行中 ${uiState.inFlightRuns.size}", studioItem())
                            }
                            itemsIndexed(
                                items = uiState.inFlightRuns,
                                key = { _, run -> "inflight_${run.id}" },
                                span = { _, _ -> StaggeredGridItemSpan.FullLine },
                            ) { index, run ->
                                val last = index == uiState.inFlightRuns.lastIndex
                                InFlightTaskCard(
                                    run = run,
                                    modifier = studioItem()
                                        .padding(bottom = if (last) 10.dp else StudioMetrics.CardGap),
                                    shape = studioRowShape(index, uiState.inFlightRuns.size),
                                    contract = uiState.contractState.contract,
                                    nowEpochMs = nowEpochMs,
                                    onCancel = { viewModel.cancelRun(run.id) },
                                    onManageRetry = { viewModel.openViewer(run) },
                                )
                            }
                        }

                        if (opened != null) {
                            item(key = "opened_group_count", span = StaggeredGridItemSpan.FullLine) {
                                val count = shownDetail?.total ?: shownDetail?.runs?.size ?: 0
                                GalleryHeading("${if (groupKind == "director") "AI 导演" else "文件夹"} · $count 件作品")
                            }
                            if (shownDetail == null && (uiState.isLoadingGroupDetail || opened != openedKey)) {
                                items(4, key = { "group_shimmer_$it" }) { idx ->
                                    ArtworkPlaceholder(if (idx % 2 == 0) 0.78f else 1.2f)
                                }
                            } else if (shownRuns.isEmpty()) {
                                item(key = "group_empty", span = StaggeredGridItemSpan.FullLine) {
                                    GalleryEmpty(
                                        icon = StudioIcons.Folder,
                                        title = "这里还没有作品",
                                        subtitle = if (groupKind == "director") "此对话还没有生成作品。" else "还没有作品归档到这里。",
                                        actionLabel = "返回文件夹",
                                        onAction = viewModel::closeGroup,
                                    )
                                }
                            } else {
                                items(items = shownRuns, key = { "group_run_${it.id}" }) { run ->
                                    ArtworkGalleryCard(
                                        run = run,
                                        modifier = studioItem().padding(bottom = 16.dp),
                                        contract = uiState.contractState.contract,
                                        serverConfig = serverConfig,
                                        onClick = { viewModel.openViewer(run) },
                                    )
                                }
                            }
                        } else if (uiState.browseMode == GalleryBrowseMode.ARTWORKS) {
                            if (uiState.isLoadingHistory && uiState.galleryRuns.isEmpty()) {
                                items(6, key = { "wall_shimmer_$it" }) { idx ->
                                    ArtworkPlaceholder(if (idx % 3 == 0) 0.72f else if (idx % 2 == 0) 1.0f else 1.33f)
                                }
                            } else if (uiState.galleryRuns.isEmpty()) {
                                item(key = "artworks_empty", span = StaggeredGridItemSpan.FullLine) {
                                    GalleryEmpty(
                                        icon = if (hasFilter) StudioIcons.Search else StudioIcons.Image,
                                        title = if (hasFilter) "没有匹配的作品" else "还没有作品",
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
                                item(key = "artworks_header", span = StaggeredGridItemSpan.FullLine) {
                                    val category = GalleryCategory.entries.firstOrNull { it.raw == uiState.selectedCategory }
                                        ?: GalleryCategory.ALL
                                    GalleryHeading(if (category == GalleryCategory.ALL) "全部作品" else category.label, studioItem())
                                }
                                items(items = uiState.galleryRuns, key = { "artwork_${it.id}" }) { run ->
                                    ArtworkGalleryCard(
                                        run = run,
                                        modifier = studioItem().padding(bottom = 16.dp),
                                        contract = uiState.contractState.contract,
                                        serverConfig = serverConfig,
                                        onClick = { viewModel.openViewer(run) },
                                    )
                                }
                                if (uiState.nextCursor != null) {
                                    item(key = "load_more_artworks", span = StaggeredGridItemSpan.FullLine) {
                                        LoadMoreFooter(isLoading = uiState.isLoadingMore, onLoadMore = viewModel::loadMoreHistory)
                                    }
                                }
                            }
                        } else {
                            if (uiState.isLoadingHistory && uiState.historyGroups.isEmpty()) {
                                items(
                                    count = 5,
                                    key = { "folder_shimmer_$it" },
                                    span = { StaggeredGridItemSpan.FullLine },
                                ) {
                                    DreaminaShimmerBox(
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 15.dp).fillMaxWidth().height(18.dp),
                                        shape = CircleShape,
                                    )
                                }
                            } else if (uiState.historyGroups.isEmpty()) {
                                item(key = "folders_empty", span = StaggeredGridItemSpan.FullLine) {
                                    GalleryEmpty(
                                        icon = StudioIcons.Folder,
                                        title = if (hasFilter) "没有匹配的分组" else "还没有文件夹",
                                        subtitle = if (hasFilter) "换个关键词或清除筛选条件。" else "按项目整理作品。",
                                        actionLabel = if (hasFilter) "清除筛选" else null,
                                        onAction = clearFilters,
                                    )
                                }
                            } else {
                                item(key = "folders_header", span = StaggeredGridItemSpan.FullLine) { GalleryHeading("全部文件夹", studioItem()) }
                                items(
                                    items = uiState.historyGroups,
                                    key = { "group_${it.id}" },
                                    span = { StaggeredGridItemSpan.FullLine },
                                ) { group ->
                                    HistoryGroupRow(
                                        group = group,
                                        modifier = studioItem(),
                                        onOpen = { viewModel.openGroup(group.id) },
                                        onRename = { renameTarget = group.id to group.title },
                                        onDeleteFolder = { deleteFolderTarget = group.id to group.title },
                                        onOpenDirectorConversation = onOpenDirectorConversation,
                                    )
                                }
                                if (uiState.nextCursor != null) {
                                    item(key = "load_more_folders", span = StaggeredGridItemSpan.FullLine) {
                                        LoadMoreFooter(isLoading = uiState.isLoadingMore, onLoadMore = viewModel::loadMoreHistory)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        AnimatedVisibility(
            visible = showFab, enter = motion.rise, exit = motion.sink,
            modifier = Modifier.align(Alignment.BottomEnd).navigationBarsPadding()
                .padding(end = StudioMetrics.PageMargin, bottom = StudioTabBarHeight + StudioMetrics.FabAbove),
        ) { StudioFab("新建文件夹", StudioIcons.Add, { showCreateFolderSheet = true }) }

        AnimatedVisibility(
            visible = !uiState.bannerMessage.isNullOrBlank() && uiState.viewerState == null,
            enter = motion.rise,
            exit = motion.sink,
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .navigationBarsPadding()
                .padding(start = 20.dp, end = 20.dp, bottom = StudioTabBarHeight + if (showFab) 84.dp else 4.dp),
        ) {
            DreaminaFloatingBanner(message = uiState.bannerMessage.orEmpty(), onDismiss = viewModel::dismissBanner)
        }
    }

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
            onToggleRetry = viewModel::toggleAutoRetry,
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
        StudioDialog(
            title = "删除文件夹？",
            text = "「$name」里的作品会移到「未归档」，作品本身不会删除。",
            onDismissRequest = { deleteFolderTarget = null },
            confirmText = "删除",
            danger = true,
            onConfirm = {
                deleteFolderTarget = null
                viewModel.deleteFolder(key)
            },
        )
    }
}

@Composable
private fun GalleryHeading(text: String, modifier: Modifier = Modifier) {
    StudioSectionTitle(text, modifier.padding(horizontal = 10.dp))
}

@Composable
private fun GalleryEmpty(icon: ImageVector, title: String, subtitle: String, actionLabel: String?, onAction: () -> Unit) {
    DreaminaEmptyState(
        icon = { Icon(icon, contentDescription = null, modifier = Modifier.size(24.dp)) },
        title = title,
        subtitle = subtitle,
        actionLabel = actionLabel,
        onAction = onAction,
    )
}

@Composable
private fun ArtworkPlaceholder(aspectRatio: Float) {
    DreaminaShimmerBox(
        modifier = Modifier.padding(bottom = 12.dp).fillMaxWidth().aspectRatio(aspectRatio),
        shape = MaterialTheme.shapes.medium,
    )
}

/** Search and filter share one capsule; the filter menu also holds the manual refresh. */
@Composable
private fun GalleryActions(
    state: TasksUiState,
    showSearch: Boolean,
    onSearch: () -> Unit,
    onSelectCategory: (String) -> Unit,
    onRefresh: () -> Unit,
) {
    var menuOpen by remember { mutableStateOf(false) }
    val current = GalleryCategory.entries.firstOrNull { it.raw == state.selectedCategory } ?: GalleryCategory.ALL
    Box {
        StudioSplitActions(
            buildList {
                if (showSearch) add(StudioBarAction(StudioIcons.Search, "搜索作品", onClick = onSearch))
                add(
                    StudioBarAction(
                        StudioIcons.FilterList, "筛选",
                        dot = current != GalleryCategory.ALL, onClick = { menuOpen = true },
                    ),
                )
            },
        )
        StudioMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
            GalleryCategory.entries.forEach { category ->
                val count = when (category) {
                    GalleryCategory.ALL -> state.historyCounts?.all
                    GalleryCategory.SINGLE -> state.historyCounts?.single
                    GalleryCategory.DIRECTOR -> state.historyCounts?.director
                    GalleryCategory.FAILED -> state.historyCounts?.failed
                }
                StudioMenuItem(
                    text = category.label,
                    note = count?.toString(),
                    selected = category == current,
                    onClick = {
                        menuOpen = false
                        onSelectCategory(category.raw)
                    },
                )
            }
            StudioMenuDivider()
            StudioMenuItem("刷新", { menuOpen = false; onRefresh() })
        }
    }
}

@Composable
private fun GroupMenuButton(
    kind: String,
    isSystem: Boolean,
    onOpenConversation: (() -> Unit)?,
    onRename: () -> Unit,
    onDelete: () -> Unit,
    onRefresh: () -> Unit,
) {
    var menuOpen by remember { mutableStateOf(false) }
    Box {
        StudioRoundButton(StudioIcons.MoreHoriz, "分组操作", { menuOpen = true })
        StudioMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
            if (onOpenConversation != null) {
                StudioMenuItem("打开原对话", { menuOpen = false; onOpenConversation() }, icon = StudioIcons.Chat)
            }
            StudioMenuItem("刷新", { menuOpen = false; onRefresh() }, icon = StudioIcons.Refresh)
            if (!isSystem) {
                StudioMenuItem("重命名", { menuOpen = false; onRename() }, icon = StudioIcons.Rename)
                if (kind == "folder") {
                    StudioMenuItem("删除文件夹", { menuOpen = false; onDelete() }, icon = StudioIcons.DeleteOutline, danger = true)
                }
            }
        }
    }
}

@Composable
private fun LoadMoreFooter(isLoading: Boolean, onLoadMore: () -> Unit) {
    Box(modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp), contentAlignment = Alignment.Center) {
        DreaminaSecondaryButton(
            text = if (isLoading) "正在加载…" else "加载更多",
            onClick = onLoadMore,
            loading = isLoading,
        )
    }
}

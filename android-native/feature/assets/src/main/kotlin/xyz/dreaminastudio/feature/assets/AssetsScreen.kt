package xyz.dreaminastudio.feature.assets

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridItemScope
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioShell
import xyz.dreaminastudio.core.designsystem.StudioBackButton
import xyz.dreaminastudio.core.designsystem.StudioDialog
import xyz.dreaminastudio.core.designsystem.StudioFab
import xyz.dreaminastudio.core.designsystem.StudioFloatingTabBar
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioMediaAction
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuButton
import xyz.dreaminastudio.core.designsystem.StudioMenuDivider
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioPage
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioTabBarHeight
import xyz.dreaminastudio.core.media.ZoomableImageViewer
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ServerConfig

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AssetsScreen(
    viewModel: AssetsViewModel,
    onUseInCreate: (LibraryAsset) -> Unit,
    onUseInDirector: (LibraryAsset) -> Unit,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val serverConfig by viewModel.serverConfig.collectAsStateWithLifecycle()
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects

    var renameTarget by remember { mutableStateOf<LibraryAsset?>(null) }
    var deleteTarget by remember { mutableStateOf<LibraryAsset?>(null) }

    LaunchedEffect(uiState.bannerMessage) {
        if (uiState.bannerMessage != null) {
            delay(3500L)
            viewModel.dismissBanner()
        }
    }

    val multiImagePicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(9),
    ) { uris ->
        if (uris.isNotEmpty()) {
            viewModel.uploadImages(uris = uris, category = uiState.selectedCategory)
        }
    }
    val launchUploadPicker = {
        multiImagePicker.launch(
            PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
        )
    }

    val categoryCounts = remember(uiState.allAssets) {
        LibraryCategory.entries.associateWith { cat ->
            uiState.allAssets.count { it.category == cat }
        }
    }

    val shell = LocalStudioShell.current
    val isTab = onBack == null
    val navigationBar = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    val bottom = (if (isTab) StudioTabBarHeight + StudioMetrics.FabAbove else 16.dp) + navigationBar
    val gridState = rememberLazyGridState()
    val filtered = uiState.filteredAssets

    StudioPage(
        modifier = modifier,
        bigTitle = "资产库",
        leading = { if (onBack != null) StudioBackButton(onBack) else StudioMenuButton() },
        trailing = { StudioRoundButton(StudioIcons.Refresh, "刷新资产库", viewModel::refresh) },
    ) {
        PullToRefreshBox(
            isRefreshing = uiState.isLoading && uiState.allAssets.isNotEmpty(),
            onRefresh = viewModel::refresh,
            modifier = Modifier.fillMaxSize(),
        ) {
            LazyVerticalGrid(
                columns = GridCells.Adaptive(136.dp),
                state = gridState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(
                    start = StudioMetrics.PageMargin, end = StudioMetrics.PageMargin, top = 16.dp, bottom = bottom + 68.dp,
                ),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                item(key = "category", span = { GridItemSpan(maxLineSpan) }) {
                    DreaminaSegmentedControl(
                        options = LibraryCategory.entries,
                        selected = uiState.selectedCategory,
                        label = { category ->
                            val count = categoryCounts[category] ?: 0
                            if (count > 0) "${category.label} $count" else category.label
                        },
                        onSelect = viewModel::selectCategory,
                        modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                    )
                }
                when {
                    uiState.isLoading && uiState.allAssets.isEmpty() -> items(6, key = { "shimmer_$it" }) {
                        DreaminaShimmerBox(
                            modifier = Modifier.padding(bottom = 44.dp).fillMaxWidth().aspectRatio(1f),
                            shape = MaterialTheme.shapes.medium,
                        )
                    }

                    filtered.isEmpty() -> item(key = "empty", span = { GridItemSpan(maxLineSpan) }) {
                        val isCharacter = uiState.selectedCategory == LibraryCategory.CHARACTER
                        val failed = !uiState.errorMessage.isNullOrBlank() && uiState.allAssets.isEmpty()
                        DreaminaEmptyState(
                            icon = {
                                Icon(
                                    if (isCharacter) StudioIcons.Person else StudioIcons.Landscape,
                                    contentDescription = null, modifier = Modifier.size(24.dp),
                                )
                            },
                            title = when {
                                failed -> "没能读取资产库"
                                uiState.isUploading -> "正在上传"
                                else -> "还没有${uiState.selectedCategory.label}素材"
                            },
                            subtitle = when {
                                failed -> "请刷新后重试。"
                                uiState.isUploading -> "完成后会出现在这里。"
                                isCharacter -> "上传角色参考图，在不同作品里反复使用。"
                                else -> "上传场景参考图，在不同作品里反复使用。"
                            },
                            actionLabel = if (failed) "刷新" else null,
                            onAction = viewModel::refresh,
                        )
                    }

                    else -> itemsIndexed(items = filtered, key = { _, item -> item.id }) { index, asset ->
                        AssetLibraryCard(
                            asset = asset,
                            modifier = assetItemMotion(motion),
                            serverConfig = serverConfig,
                            canMoveUp = index > 0,
                            canMoveDown = index < filtered.lastIndex,
                            isBusy = asset.id in uiState.busyAssetIds,
                            onPreview = { viewModel.openPreview(asset) },
                            onRename = { renameTarget = asset },
                            onMoveCategory = { viewModel.moveToCategory(asset.id, asset.category.other()) },
                            onMoveUp = { viewModel.moveUp(asset.id) },
                            onMoveDown = { viewModel.moveDown(asset.id) },
                            onDelete = { deleteTarget = asset },
                            onUseInCreate = { onUseInCreate(asset) },
                            onUseInDirector = { onUseInDirector(asset) },
                        )
                    }
                }
            }
        }

        if (isTab) StudioFloatingTabBar { shell.tabBar() }

        StudioFab(
            text = if (uiState.isUploading) "正在上传" else "上传素材",
            icon = StudioIcons.Add,
            onClick = { if (!uiState.isUploading) launchUploadPicker() },
            modifier = Modifier.align(Alignment.BottomEnd).padding(end = StudioMetrics.PageMargin, bottom = bottom),
        )

        val message = uiState.errorMessage?.takeIf { it.isNotBlank() } ?: uiState.bannerMessage
        AnimatedVisibility(
            visible = !message.isNullOrBlank(),
            enter = if (motion) fadeIn() + slideInVertically { it / 2 } else EnterTransition.None,
            exit = if (motion) fadeOut() + slideOutVertically { it / 2 } else ExitTransition.None,
            modifier = Modifier.align(Alignment.BottomCenter).padding(start = 20.dp, end = 20.dp, bottom = bottom + 56.dp),
        ) {
            DreaminaFloatingBanner(
                message = message.orEmpty(),
                onDismiss = { if (uiState.errorMessage.isNullOrBlank()) viewModel.dismissBanner() else viewModel.dismissError() },
            )
        }
    }

    uiState.previewAsset?.let { preview ->
        AssetFullscreenPreviewDialog(
            asset = preview,
            serverConfig = serverConfig,
            onDismiss = viewModel::closePreview,
            onUseInCreate = {
                viewModel.closePreview()
                onUseInCreate(preview)
            },
            onUseInDirector = {
                viewModel.closePreview()
                onUseInDirector(preview)
            },
        )
    }

    renameTarget?.let { target ->
        RenameAssetDialog(
            asset = target,
            onConfirm = { newName ->
                renameTarget = null
                viewModel.renameAsset(target.id, newName)
            },
            onDismiss = { renameTarget = null },
        )
    }

    deleteTarget?.let { target ->
        DeleteAssetDialog(
            asset = target,
            onConfirm = {
                deleteTarget = null
                viewModel.deleteAsset(target.id)
            },
            onDismiss = { deleteTarget = null },
        )
    }
}

internal fun LazyGridItemScope.assetItemMotion(enabled: Boolean): Modifier =
    if (enabled) Modifier.animateItem(
        fadeInSpec = tween(170),
        placementSpec = tween(240),
        fadeOutSpec = tween(110),
    ) else Modifier

private fun LibraryCategory.other(): LibraryCategory =
    if (this == LibraryCategory.CHARACTER) LibraryCategory.SCENE else LibraryCategory.CHARACTER

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun AssetLibraryCard(
    asset: LibraryAsset,
    serverConfig: ServerConfig,
    canMoveUp: Boolean,
    canMoveDown: Boolean,
    isBusy: Boolean,
    onPreview: () -> Unit,
    onRename: () -> Unit,
    onMoveCategory: () -> Unit,
    onMoveUp: () -> Unit,
    onMoveDown: () -> Unit,
    onDelete: () -> Unit,
    onUseInCreate: () -> Unit,
    onUseInDirector: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    var menuOpen by remember { mutableStateOf(false) }

    Column(modifier = modifier.fillMaxWidth()) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(1f)
                .clip(MaterialTheme.shapes.medium)
                .combinedClickable(
                    enabled = !isBusy, onClickLabel = "预览${asset.name}",
                    onLongClickLabel = "更多操作", onLongClick = { menuOpen = true }, onClick = onPreview,
                ),
        ) {
            AssetThumbnailImage(asset = asset, serverConfig = serverConfig, modifier = Modifier.fillMaxSize())
            if (isBusy) {
                Box(Modifier.fillMaxSize().background(colors.scrimDark), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp, color = Color.White)
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f).padding(start = 2.dp, top = 7.dp, bottom = 5.dp)) {
                Text(
                    text = asset.name,
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = AssetsOrdering.formatByteSize(asset.size),
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.muted,
                    maxLines = 1,
                )
            }
            Box {
                Box(
                    Modifier.size(40.dp).clip(CircleShape).clickable(enabled = !isBusy) { menuOpen = true }
                        .semantics { contentDescription = "更多操作" },
                    contentAlignment = Alignment.Center,
                ) { Icon(StudioIcons.MoreHoriz, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.muted) }
                StudioMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                    val act: (() -> Unit) -> () -> Unit = { action -> { menuOpen = false; action() } }
                    StudioMenuItem("用于创作", act(onUseInCreate), icon = StudioIcons.Palette)
                    StudioMenuItem("交给 AI 导演", act(onUseInDirector), icon = StudioIcons.MovieCreation)
                    StudioMenuDivider()
                    StudioMenuItem("重命名", act(onRename), icon = StudioIcons.Rename)
                    StudioMenuItem("移到${asset.category.other().label}", act(onMoveCategory), icon = StudioIcons.SwapHoriz)
                    StudioMenuItem("上移", act(onMoveUp), icon = StudioIcons.ArrowUp, enabled = canMoveUp)
                    StudioMenuItem("下移", act(onMoveDown), icon = StudioIcons.ArrowDown, enabled = canMoveDown)
                    StudioMenuItem("删除", act(onDelete), icon = StudioIcons.DeleteOutline, danger = true)
                }
            }
        }
    }
}

@Composable
private fun AssetFullscreenPreviewDialog(
    asset: LibraryAsset,
    serverConfig: ServerConfig,
    onDismiss: () -> Unit,
    onUseInCreate: () -> Unit,
    onUseInDirector: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    var showChrome by remember { mutableStateOf(true) }
    val fullImageUrl = remember(asset.id, serverConfig) {
        AssetsOrdering.resolveFullImageUrl(asset, serverConfig)
    }
    val enter = if (motion) fadeIn(tween(180)) else EnterTransition.None
    val exit = if (motion) fadeOut(tween(130)) else ExitTransition.None

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            usePlatformDefaultWidth = false,
            decorFitsSystemWindows = false,
        ),
    ) {
        BackHandler(onBack = onDismiss)

        Box(modifier = Modifier.fillMaxSize().background(colors.cinemaBg)) {
            ZoomableImageViewer(
                url = fullImageUrl,
                contentDescription = asset.name,
                modifier = Modifier.fillMaxSize(),
                onTap = { showChrome = !showChrome },
            )

            AnimatedVisibility(visible = showChrome, enter = enter, exit = exit, modifier = Modifier.align(Alignment.TopCenter)) {
                Row(
                    modifier = Modifier.fillMaxWidth().statusBarsPadding().padding(
                        start = StudioMetrics.PageMargin, end = StudioMetrics.PageMargin, top = StudioMetrics.TopBarAbove,
                    ),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    DreaminaGlassIconButton(onClick = onDismiss) {
                        Icon(StudioIcons.Close, contentDescription = "关闭预览", modifier = Modifier.size(20.dp))
                    }
                    Text(
                        text = "${asset.name} · ${AssetsOrdering.formatByteSize(asset.size)}",
                        modifier = Modifier.weight(1f).padding(start = 12.dp, end = 56.dp),
                        style = MaterialTheme.typography.bodySmall,
                        color = Color.White.copy(alpha = 0.78f),
                        textAlign = TextAlign.Center,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }

            AnimatedVisibility(visible = showChrome, enter = enter, exit = exit, modifier = Modifier.align(Alignment.BottomCenter)) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(Brush.verticalGradient(listOf(Color.Transparent, colors.cinemaBg.copy(alpha = 0.88f))))
                        .navigationBarsPadding()
                        .padding(top = 28.dp, bottom = 16.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
                ) {
                    StudioMediaAction("用于创作", StudioIcons.Palette, primary = true, onClick = onUseInCreate)
                    StudioMediaAction("交给 AI 导演", StudioIcons.MovieCreation, onClick = onUseInDirector)
                }
            }
        }
    }
}

@Composable
private fun RenameAssetDialog(
    asset: LibraryAsset,
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var draftName by rememberSaveable(asset.id) { mutableStateOf(asset.name) }
    val trimmed = draftName.trim()
    StudioDialog(
        title = "重命名素材",
        onDismissRequest = onDismiss,
        confirmText = "保存",
        confirmEnabled = trimmed.isNotEmpty() && trimmed != asset.name,
        onConfirm = { onConfirm(trimmed) },
    ) {
        DreaminaTextField(
            value = draftName,
            onValueChange = { draftName = it },
            label = "名称",
            placeholder = "输入角色或场景名称",
            isError = draftName.isNotEmpty() && trimmed.isEmpty(),
            supportingText = if (draftName.isNotEmpty() && trimmed.isEmpty()) "名称不能为空" else "创作和 AI 导演里的引用名会一起更新",
        )
    }
}

@Composable
private fun DeleteAssetDialog(
    asset: LibraryAsset,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    StudioDialog(
        title = "删除素材？",
        text = "「${asset.name}」删除后无法恢复，已经提交的任务不受影响。",
        onDismissRequest = onDismiss,
        confirmText = "删除",
        danger = true,
        onConfirm = onConfirm,
    )
}

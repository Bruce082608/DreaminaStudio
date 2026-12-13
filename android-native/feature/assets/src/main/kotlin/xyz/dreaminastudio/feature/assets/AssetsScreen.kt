package xyz.dreaminastudio.feature.assets

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyGridItemScope
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.outlined.AddPhotoAlternate
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Landscape
import androidx.compose.material.icons.outlined.MovieCreation
import androidx.compose.material.icons.outlined.PersonOutline
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.SwapHoriz
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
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

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(colors.bg),
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            AssetsTopBar(
                selectedCategory = uiState.selectedCategory,
                categoryCounts = categoryCounts,
                isUploading = uiState.isUploading,
                onBack = onBack,
                onSelectCategory = viewModel::selectCategory,
                onUploadClick = launchUploadPicker,
            )

            PullToRefreshBox(
                isRefreshing = uiState.isLoading && uiState.allAssets.isNotEmpty(),
                onRefresh = viewModel::refresh,
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
            ) {
                when {
                    uiState.isLoading && uiState.allAssets.isEmpty() -> {
                        AssetsLoadingSkeletonGrid()
                    }

                    uiState.filteredAssets.isEmpty() -> {
                        val isCharacter = uiState.selectedCategory == LibraryCategory.CHARACTER
                        val category = uiState.selectedCategory.label
                        val failed = !uiState.errorMessage.isNullOrBlank() && uiState.allAssets.isEmpty()
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .verticalScroll(rememberScrollState())
                                .navigationBarsPadding()
                                .padding(horizontal = 16.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            DreaminaEmptyState(
                                icon = {
                                    Icon(
                                        imageVector = when {
                                            failed -> Icons.Outlined.ErrorOutline
                                            isCharacter -> Icons.Outlined.PersonOutline
                                            else -> Icons.Outlined.Landscape
                                        },
                                        contentDescription = null,
                                        modifier = Modifier.size(28.dp),
                                    )
                                },
                                title = when {
                                    failed -> "暂时没有可显示的素材"
                                    uiState.isUploading -> "正在上传素材"
                                    else -> "暂无${category}素材"
                                },
                                subtitle = when {
                                    failed -> "请刷新资产库或重新上传。"
                                    uiState.isUploading -> "上传完成后可在对应分类中查看。"
                                    isCharacter -> "添加角色参考图，方便在不同作品中复用。"
                                    else -> "添加场景参考图，方便在不同作品中复用。"
                                },
                                actionLabel = when {
                                    failed -> "刷新资产库"
                                    uiState.isUploading -> null
                                    else -> "上传${category}素材"
                                },
                                onAction = { if (failed) viewModel.refresh() else launchUploadPicker() },
                            )
                        }
                    }

                    else -> {
                        val filtered = uiState.filteredAssets
                        LazyVerticalGrid(
                            columns = GridCells.Adaptive(136.dp),
                            modifier = Modifier.fillMaxSize().navigationBarsPadding(),
                            contentPadding = PaddingValues(
                                start = 16.dp,
                                end = 16.dp,
                                top = 12.dp,
                                bottom = 28.dp,
                            ),
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                            verticalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            itemsIndexed(
                                items = filtered,
                                key = { _, item -> item.id },
                            ) { index, asset ->
                                AssetLibraryCard(
                                    asset = asset,
                                    modifier = assetItemMotion(motion),
                                    serverConfig = serverConfig,
                                    canMoveUp = index > 0,
                                    canMoveDown = index < filtered.lastIndex,
                                    isBusy = asset.id in uiState.busyAssetIds,
                                    onPreview = { viewModel.openPreview(asset) },
                                    onRename = { renameTarget = asset },
                                    onMoveCategory = {
                                        val other = if (asset.category == LibraryCategory.CHARACTER) {
                                            LibraryCategory.SCENE
                                        } else {
                                            LibraryCategory.CHARACTER
                                        }
                                        viewModel.moveToCategory(asset.id, other)
                                    },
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
            }
        }

        // Floating feedback banners
        val activeError = uiState.errorMessage
        val activeBanner = uiState.bannerMessage
        AnimatedVisibility(
            visible = !activeError.isNullOrBlank() || !activeBanner.isNullOrBlank(),
            enter = if (motion) fadeIn() + slideInVertically { it / 2 } else EnterTransition.None,
            exit = if (motion) fadeOut() + slideOutVertically { it / 2 } else ExitTransition.None,
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .navigationBarsPadding()
                .padding(horizontal = 16.dp, vertical = 14.dp),
        ) {
            if (!activeError.isNullOrBlank()) {
                DreaminaFloatingBanner(
                    message = activeError,
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Outlined.ErrorOutline,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                            tint = colors.danger,
                        )
                    },
                    onDismiss = viewModel::dismissError,
                )
            } else if (!activeBanner.isNullOrBlank()) {
                DreaminaFloatingBanner(
                    message = activeBanner,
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
    }

    // Fullscreen zoomable preview dialog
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

    // Rename dialog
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

    // Delete confirmation dialog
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

@Composable
private fun AssetsTopBar(
    selectedCategory: LibraryCategory,
    categoryCounts: Map<LibraryCategory, Int>,
    isUploading: Boolean,
    onBack: (() -> Unit)?,
    onSelectCategory: (LibraryCategory) -> Unit,
    onUploadClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val index = selectedCategory.ordinal.toFloat()
    val indicator = if (motion) animateFloatAsState(index, tween(230), label = "assetCategory") else null
    Column(Modifier.statusBarsPadding().padding(horizontal = 16.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (onBack != null) {
                IconButton(onClick = onBack) {
                    Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "返回", tint = colors.ink)
                }
            }
            Text(
                text = "资产库",
                style = MaterialTheme.typography.headlineMedium.copy(fontSize = 24.sp),
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            Surface(
                onClick = onUploadClick,
                enabled = !isUploading,
                modifier = Modifier.tactilePress(enabled = !isUploading),
                shape = RoundedCornerShape(10.dp),
                color = colors.ink,
                contentColor = colors.onInk,
            ) {
                Row(
                    modifier = Modifier.heightIn(min = 40.dp)
                        .then(if (motion) Modifier.animateContentSize(tween(180)) else Modifier)
                        .padding(horizontal = 14.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (isUploading) {
                        CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp, color = colors.onInk)
                    } else {
                        Icon(Icons.Outlined.AddPhotoAlternate, contentDescription = null, modifier = Modifier.size(18.dp))
                    }
                    Text(if (isUploading) "上传中" else "上传", style = MaterialTheme.typography.labelLarge)
                }
            }
        }
        Row(
            modifier = Modifier.fillMaxWidth().selectableGroup().drawBehind {
                val step = size.width / LibraryCategory.entries.size
                val center = step * ((indicator?.value ?: index) + 0.5f)
                val x = if (layoutDirection == LayoutDirection.Ltr) center else size.width - center
                val y = size.height - 1.5.dp.toPx()
                drawLine(colors.brand, Offset(x - 12.5.dp.toPx(), y), Offset(x + 12.5.dp.toPx(), y),
                    strokeWidth = 3.dp.toPx(), cap = StrokeCap.Round)
            },
        ) {
            LibraryCategory.entries.forEach { category ->
                val selected = category == selectedCategory
                val tint = if (selected) colors.ink else colors.muted
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .selectable(selected = selected, role = Role.Tab, onClick = { onSelectCategory(category) })
                        .heightIn(min = 48.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.padding(vertical = 10.dp),
                    ) {
                        Text(
                            text = category.label,
                            style = MaterialTheme.typography.titleSmall,
                            color = if (motion) animateColorAsState(tint, tween(160), label = "assetTab").value else tint,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                        )
                        val count = categoryCounts[category] ?: 0
                        val countLabel: @Composable (Int) -> Unit = { value ->
                            Text(
                                text = value.toString(),
                                style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                                color = if (selected) colors.brandInk else colors.muted,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        if (motion) {
                            AnimatedContent(
                                targetState = count,
                                transitionSpec = {
                                    val direction = if (targetState > initialState) 1 else -1
                                    (slideInVertically(tween(200)) { direction * it / 2 } + fadeIn(tween(180))) togetherWith
                                        (slideOutVertically(tween(150)) { -direction * it / 2 } + fadeOut(tween(130)))
                                },
                                label = "assetCount",
                            ) { countLabel(it) }
                        } else countLabel(count)
                    }
                }
            }
        }
    }
}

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
    val motion = DreaminaTheme.appearance.enableMotionEffects
    var menuExpanded by remember { mutableStateOf(false) }
    val otherCategory = if (asset.category == LibraryCategory.CHARACTER) {
        LibraryCategory.SCENE
    } else {
        LibraryCategory.CHARACTER
    }

    Surface(
        shape = RoundedCornerShape(12.dp),
        color = colors.surface,
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            // Visual thumbnail surface
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(1f)
                    .clickable(enabled = !isBusy, onClickLabel = "预览${asset.name}", onClick = onPreview),
            ) {
                AssetThumbnailImage(
                    asset = asset,
                    serverConfig = serverConfig,
                    modifier = Modifier.fillMaxSize(),
                )

                androidx.compose.animation.AnimatedVisibility(
                    visible = isBusy,
                    enter = if (motion) fadeIn(tween(130)) else EnterTransition.None,
                    exit = if (motion) fadeOut(tween(100)) else ExitTransition.None,
                ) {
                    Box(Modifier.fillMaxSize().background(colors.scrimDark), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(Modifier.size(24.dp), strokeWidth = 2.5.dp, color = Color.White)
                    }
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth().padding(start = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f).padding(vertical = 8.dp)) {
                    Text(
                        text = asset.name,
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = AssetsOrdering.formatByteSize(asset.size),
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Box {
                    IconButton(onClick = { menuExpanded = true }, enabled = !isBusy) {
                        Icon(Icons.Rounded.MoreVert, contentDescription = "更多操作", tint = colors.muted)
                    }

                    DropdownMenu(
                        expanded = menuExpanded,
                        onDismissRequest = { menuExpanded = false },
                        containerColor = colors.surfaceOpaque,
                    ) {
                        DropdownMenuItem(
                            text = { Text("重命名", style = MaterialTheme.typography.bodyMedium) },
                            leadingIcon = {
                                Icon(Icons.Outlined.Edit, contentDescription = null, modifier = Modifier.size(18.dp))
                            },
                            onClick = {
                                menuExpanded = false
                                onRename()
                            },
                        )
                        DropdownMenuItem(
                            text = {
                                Text(
                                    text = "移到${otherCategory.label}",
                                    style = MaterialTheme.typography.bodyMedium,
                                )
                            },
                            leadingIcon = {
                                Icon(Icons.Rounded.SwapHoriz, contentDescription = null, modifier = Modifier.size(18.dp))
                            },
                            onClick = {
                                menuExpanded = false
                                onMoveCategory()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("上移", style = MaterialTheme.typography.bodyMedium) },
                            leadingIcon = {
                                Icon(Icons.Rounded.ArrowUpward, contentDescription = null, modifier = Modifier.size(18.dp))
                            },
                            enabled = canMoveUp,
                            onClick = {
                                menuExpanded = false
                                onMoveUp()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("下移", style = MaterialTheme.typography.bodyMedium) },
                            leadingIcon = {
                                Icon(Icons.Rounded.ArrowDownward, contentDescription = null, modifier = Modifier.size(18.dp))
                            },
                            enabled = canMoveDown,
                            onClick = {
                                menuExpanded = false
                                onMoveDown()
                            },
                        )
                        HorizontalDivider(color = colors.lineSoft)
                        DropdownMenuItem(
                            text = {
                                Text(
                                    text = "删除",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = colors.danger,
                                )
                            },
                            leadingIcon = {
                                Icon(
                                    Icons.Outlined.DeleteOutline,
                                    contentDescription = null,
                                    tint = colors.danger,
                                    modifier = Modifier.size(18.dp),
                                )
                            },
                            onClick = {
                                menuExpanded = false
                                onDelete()
                            },
                        )
                    }
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth().padding(start = 6.dp, end = 6.dp, bottom = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                AssetHandoffButton(
                    label = "创作",
                    icon = Icons.Outlined.AutoAwesome,
                    containerColor = colors.brandSoft,
                    contentColor = colors.brandInk,
                    enabled = !isBusy,
                    onClick = onUseInCreate,
                    modifier = Modifier.weight(1f),
                )
                AssetHandoffButton(
                    label = "导演",
                    icon = Icons.Outlined.MovieCreation,
                    containerColor = Color.Transparent,
                    contentColor = colors.ink,
                    enabled = !isBusy,
                    onClick = onUseInDirector,
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
}

@Composable
private fun AssetHandoffButton(
    label: String,
    icon: ImageVector,
    containerColor: Color,
    contentColor: Color,
    modifier: Modifier,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.tactilePress(enabled = enabled),
        shape = RoundedCornerShape(8.dp),
        color = containerColor,
        contentColor = if (enabled) contentColor else DreaminaTheme.colors.faint,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 40.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center,
        ) {
            if (LocalDensity.current.fontScale <= 1.2f) {
                Icon(imageVector = icon, contentDescription = null, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(4.dp))
            }
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun AssetsLoadingSkeletonGrid() {
    LazyVerticalGrid(
        columns = GridCells.Adaptive(136.dp),
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        userScrollEnabled = false,
    ) {
        items(6) {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                DreaminaShimmerBox(
                    modifier = Modifier.fillMaxWidth().aspectRatio(1f),
                    shape = RoundedCornerShape(12.dp),
                )
                DreaminaShimmerBox(
                    modifier = Modifier.fillMaxWidth(0.65f).height(16.dp),
                    shape = RoundedCornerShape(4.dp),
                )
                DreaminaShimmerBox(
                    modifier = Modifier.fillMaxWidth().height(40.dp),
                    shape = RoundedCornerShape(8.dp),
                )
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

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            usePlatformDefaultWidth = false,
            decorFitsSystemWindows = false,
        ),
    ) {
        BackHandler(onBack = onDismiss)

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(colors.cinemaBg),
        ) {
            ZoomableImageViewer(
                url = fullImageUrl,
                contentDescription = asset.name,
                modifier = Modifier.fillMaxSize(),
                onTap = { showChrome = !showChrome },
            )

            AnimatedVisibility(
                visible = showChrome,
                enter = if (motion) fadeIn(tween(180)) + slideInVertically(tween(200)) { -it / 3 } else EnterTransition.None,
                exit = if (motion) fadeOut(tween(130)) + slideOutVertically(tween(160)) { -it / 3 } else ExitTransition.None,
                modifier = Modifier.align(Alignment.TopCenter),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.verticalGradient(
                                colors = listOf(
                                    Color.Black.copy(alpha = 0.72f),
                                    Color.Transparent,
                                ),
                            ),
                        )
                        .statusBarsPadding()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = asset.name,
                            style = MaterialTheme.typography.titleMedium,
                            color = Color.White,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Spacer(modifier = Modifier.height(2.dp))
                        Text(
                            text = "${asset.category.label} · ${AssetsOrdering.formatByteSize(asset.size)}",
                            style = MaterialTheme.typography.labelMedium,
                            color = Color.White.copy(alpha = 0.72f),
                        )
                    }

                    Spacer(modifier = Modifier.width(12.dp))

                    DreaminaGlassIconButton(onClick = onDismiss) {
                        Icon(
                            imageVector = Icons.Rounded.Close,
                            contentDescription = "关闭预览",
                        )
                    }
                }
            }

            AnimatedVisibility(
                visible = showChrome,
                enter = if (motion) fadeIn(tween(180)) + slideInVertically(tween(200)) { it / 3 } else EnterTransition.None,
                exit = if (motion) fadeOut(tween(130)) + slideOutVertically(tween(160)) { it / 3 } else ExitTransition.None,
                modifier = Modifier.align(Alignment.BottomCenter),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.verticalGradient(
                                colors = listOf(
                                    Color.Transparent,
                                    Color.Black.copy(alpha = 0.82f),
                                ),
                            ),
                        )
                        .navigationBarsPadding()
                        .padding(horizontal = 16.dp, vertical = 16.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    DreaminaSecondaryButton(
                        text = "AI 导演",
                        onClick = onUseInDirector,
                        modifier = Modifier
                            .weight(1f)
                            .height(48.dp),
                        containerColor = colors.surfaceGlass,
                        contentColor = Color.White,
                        borderColor = Color.White.copy(alpha = 0.22f),
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Outlined.MovieCreation,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                        },
                    )
                    DreaminaPrimaryButton(
                        text = "创作台",
                        onClick = onUseInCreate,
                        modifier = Modifier.weight(1f),
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Outlined.AutoAwesome,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                        },
                    )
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
    val colors = DreaminaTheme.colors
    var draftName by rememberSaveable(asset.id) { mutableStateOf(asset.name) }
    val trimmed = draftName.trim()

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = colors.surfaceOpaque,
        titleContentColor = colors.ink,
        textContentColor = colors.muted,
        title = {
            Text(
                text = "重命名素材",
                style = MaterialTheme.typography.titleLarge,
            )
        },
        text = {
            DreaminaTextField(
                value = draftName,
                onValueChange = { draftName = it },
                label = "素材名称",
                placeholder = "输入角色或场景名称",
                isError = draftName.isNotEmpty() && trimmed.isEmpty(),
                supportingText = if (draftName.isNotEmpty() && trimmed.isEmpty()) {
                    "名称不能为空"
                } else {
                    "将同步更新在创作台与导演对话中的引用名"
                },
            )
        },
        confirmButton = {
            TextButton(
                onClick = { onConfirm(trimmed) },
                enabled = trimmed.isNotEmpty() && trimmed != asset.name,
            ) {
                Text(
                    text = "保存",
                    color = if (trimmed.isNotEmpty() && trimmed != asset.name) colors.brandInk else colors.faint,
                    fontWeight = FontWeight.SemiBold,
                )
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("取消", color = colors.muted)
            }
        },
    )
}

@Composable
private fun DeleteAssetDialog(
    asset: LibraryAsset,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = colors.surfaceOpaque,
        titleContentColor = colors.ink,
        textContentColor = colors.muted,
        title = {
            Text(
                text = "删除素材",
                style = MaterialTheme.typography.titleLarge,
            )
        },
        text = {
            Text(
                text = "确定要删除「${asset.name}」吗？删除后无法恢复，已提交的历史生成记录不受影响。",
                style = MaterialTheme.typography.bodyMedium,
            )
        },
        confirmButton = {
            TextButton(onClick = onConfirm) {
                Text(
                    text = "删除",
                    color = colors.danger,
                    fontWeight = FontWeight.SemiBold,
                )
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("取消", color = colors.muted)
            }
        },
    )
}

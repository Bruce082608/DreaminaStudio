package xyz.dreaminastudio.feature.assets

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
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
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaFloatingBanner
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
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
                totalCount = uiState.allAssets.size,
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
                        Box(
                            modifier = Modifier.fillMaxSize(),
                            contentAlignment = Alignment.Center,
                        ) {
                            DreaminaEmptyState(
                                icon = {
                                    Icon(
                                        imageVector = if (isCharacter) {
                                            Icons.Outlined.PersonOutline
                                        } else {
                                            Icons.Outlined.Landscape
                                        },
                                        contentDescription = null,
                                        modifier = Modifier.size(28.dp),
                                    )
                                },
                                title = "暂无${uiState.selectedCategory.label}素材",
                                subtitle = "上传常用角色设定或场景参考图，在创作台与 AI 导演中一键调用",
                                actionLabel = "上传${uiState.selectedCategory.label}素材",
                                onAction = launchUploadPicker,
                            )
                        }
                    }

                    else -> {
                        val filtered = uiState.filteredAssets
                        LazyVerticalGrid(
                            columns = GridCells.Fixed(2),
                            modifier = Modifier.fillMaxSize(),
                            contentPadding = PaddingValues(
                                start = 16.dp,
                                end = 16.dp,
                                top = 14.dp,
                                bottom = 96.dp,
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
            enter = fadeIn() + slideInVertically { it / 2 },
            exit = fadeOut() + slideOutVertically { it / 2 },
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

@Composable
private fun AssetsTopBar(
    totalCount: Int,
    selectedCategory: LibraryCategory,
    categoryCounts: Map<LibraryCategory, Int>,
    isUploading: Boolean,
    onBack: (() -> Unit)?,
    onSelectCategory: (LibraryCategory) -> Unit,
    onUploadClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        color = colors.header,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.statusBarsPadding()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    if (onBack != null) {
                        IconButton(
                            onClick = onBack,
                            modifier = Modifier.size(36.dp),
                        ) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                                contentDescription = "返回",
                                tint = colors.ink,
                            )
                        }
                    }
                    Text(
                        text = "资产库",
                        style = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    DreaminaStatusBadge(
                        text = "$totalCount 项",
                        tone = BadgeTone.Neutral,
                    )
                }

                Spacer(modifier = Modifier.width(8.dp))

                Surface(
                    onClick = onUploadClick,
                    enabled = !isUploading,
                    modifier = Modifier.tactilePress(enabled = !isUploading),
                    shape = RoundedCornerShape(10.dp),
                    color = colors.ink,
                    contentColor = colors.onInk,
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        if (isUploading) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(15.dp),
                                strokeWidth = 2.dp,
                                color = colors.onInk,
                            )
                        } else {
                            Icon(
                                imageVector = Icons.Outlined.AddPhotoAlternate,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                                tint = colors.onInk,
                            )
                        }
                        Text(
                            text = if (isUploading) "上传中" else "上传素材",
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = colors.onInk,
                            maxLines = 1,
                        )
                    }
                }
            }

            DreaminaSegmentedControl(
                options = LibraryCategory.entries,
                selected = selectedCategory,
                label = { category ->
                    val count = categoryCounts[category] ?: 0
                    if (totalCount > 0) "${category.label} ($count)" else category.label
                },
                onSelect = onSelectCategory,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 16.dp, end = 16.dp, bottom = 12.dp),
            )

            HorizontalDivider(color = colors.lineSoft)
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
) {
    val colors = DreaminaTheme.colors
    var menuExpanded by remember { mutableStateOf(false) }
    val otherCategory = if (asset.category == LibraryCategory.CHARACTER) {
        LibraryCategory.SCENE
    } else {
        LibraryCategory.CHARACTER
    }

    Surface(
        shape = RoundedCornerShape(16.dp),
        color = colors.surface,
        border = BorderStroke(1.dp, colors.line),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            // Visual thumbnail surface
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(1f)
                    .clip(RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp))
                    .clickable(enabled = !isBusy, onClick = onPreview),
            ) {
                AssetThumbnailImage(
                    asset = asset,
                    serverConfig = serverConfig,
                    modifier = Modifier.fillMaxSize(),
                )

                // Top-right subtle overflow menu trigger
                Box(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(8.dp),
                ) {
                    DreaminaGlassIconButton(
                        onClick = { menuExpanded = true },
                        enabled = !isBusy,
                        size = 32.dp,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.MoreVert,
                            contentDescription = "更多操作",
                            modifier = Modifier.size(17.dp),
                        )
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

                if (isBusy) {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .background(colors.scrimDark),
                        contentAlignment = Alignment.Center,
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(24.dp),
                            strokeWidth = 2.5.dp,
                            color = Color.White,
                        )
                    }
                }
            }

            // Card metadata + size badge
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 11.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = asset.name,
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Surface(
                        shape = CircleShape,
                        color = colors.surfaceSoft,
                        border = BorderStroke(0.5.dp, colors.line),
                    ) {
                        Text(
                            text = AssetsOrdering.formatByteSize(asset.size),
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                            maxLines = 1,
                            modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
                        )
                    }
                }

                HorizontalDivider(color = colors.lineSoft)

                // Quick handoffs
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    AssetHandoffButton(
                        label = "用于创作台",
                        icon = Icons.Outlined.AutoAwesome,
                        containerColor = colors.brandSoft,
                        contentColor = colors.brandInk,
                        borderColor = colors.brandLine,
                        enabled = !isBusy,
                        onClick = onUseInCreate,
                    )
                    AssetHandoffButton(
                        label = "发给 AI 导演",
                        icon = Icons.Outlined.MovieCreation,
                        containerColor = colors.surfaceSoft,
                        contentColor = colors.ink,
                        borderColor = colors.line,
                        enabled = !isBusy,
                        onClick = onUseInDirector,
                    )
                }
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
    borderColor: Color,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = Modifier
            .fillMaxWidth()
            .tactilePress(enabled = enabled),
        shape = RoundedCornerShape(9.dp),
        color = containerColor,
        contentColor = contentColor,
        border = BorderStroke(1.dp, borderColor),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center,
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = contentColor,
                modifier = Modifier.size(14.dp),
            )
            Spacer(modifier = Modifier.width(5.dp))
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                color = contentColor,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun AssetsLoadingSkeletonGrid() {
    val colors = DreaminaTheme.colors
    LazyVerticalGrid(
        columns = GridCells.Fixed(2),
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        userScrollEnabled = false,
    ) {
        items(6) {
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = colors.surface,
                border = BorderStroke(1.dp, colors.line),
            ) {
                Column {
                    DreaminaShimmerBox(
                        modifier = Modifier
                            .fillMaxWidth()
                            .aspectRatio(1f),
                        shape = RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp),
                    )
                    Column(
                        modifier = Modifier.padding(11.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        DreaminaShimmerBox(
                            modifier = Modifier
                                .fillMaxWidth(0.72f)
                                .height(16.dp),
                            shape = RoundedCornerShape(6.dp),
                        )
                        DreaminaShimmerBox(
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(32.dp),
                            shape = RoundedCornerShape(9.dp),
                        )
                        DreaminaShimmerBox(
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(32.dp),
                            shape = RoundedCornerShape(9.dp),
                        )
                    }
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
                enter = fadeIn(),
                exit = fadeOut(),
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
                enter = fadeIn() + slideInVertically { it / 2 },
                exit = fadeOut() + slideOutVertically { it / 2 },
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
                        text = "发给 AI 导演",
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
                        text = "用于创作台",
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

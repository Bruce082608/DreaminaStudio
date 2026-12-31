package xyz.dreaminastudio.feature.assets

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AddPhotoAlternate
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ServerConfig

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AssetPickerBottomSheet(
    assets: List<LibraryAsset>,
    serverConfig: ServerConfig,
    selectedIds: Set<String>,
    maxSelection: Int = 9,
    isUploading: Boolean = false,
    onToggleSelect: (LibraryAsset) -> Unit,
    onUploadNew: (List<Uri>, LibraryCategory) -> Unit,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    var selectedCategory by rememberSaveable { mutableStateOf(LibraryCategory.CHARACTER) }

    val pickerMaxItems = remember(maxSelection) { maxSelection.coerceIn(2, 9) }
    val multiImagePicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickMultipleVisualMedia(pickerMaxItems),
    ) { uris ->
        if (uris.isNotEmpty()) {
            val capped = if (maxSelection > 0) uris.take(maxSelection) else uris
            onUploadNew(capped, selectedCategory)
        }
    }
    val launchPhotoPicker = {
        multiImagePicker.launch(
            PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
        )
    }

    val filteredAssets = remember(assets, selectedCategory) {
        AssetsOrdering.filterByCategory(assets, selectedCategory)
    }
    val categoryCounts = remember(assets) {
        LibraryCategory.entries.associateWith { cat ->
            assets.count { it.category == cat }
        }
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "从资产库选择",
        subtitle = "已选 ${selectedIds.size} / $maxSelection 项 · 可跨分类混选参考图",
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            DreaminaSegmentedControl(
                options = LibraryCategory.entries,
                selected = selectedCategory,
                label = { category ->
                    val count = categoryCounts[category] ?: 0
                    if (count > 0) "${category.label} ($count)" else category.label
                },
                onSelect = { selectedCategory = it },
                modifier = Modifier.weight(1f),
            )

            DreaminaSecondaryButton(
                text = if (isUploading) "上传中" else "上传新图",
                onClick = launchPhotoPicker,
                enabled = !isUploading,
                loading = isUploading,
                borderColor = colors.lineHover,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.AddPhotoAlternate,
                        contentDescription = null,
                        modifier = Modifier.size(16.dp),
                    )
                },
            )
        }

        Spacer(modifier = Modifier.height(14.dp))

        if (filteredAssets.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 220.dp, max = 340.dp),
                contentAlignment = Alignment.Center,
            ) {
                DreaminaEmptyState(
                    icon = {
                        Icon(
                            imageVector = Icons.Outlined.Collections,
                            contentDescription = null,
                            modifier = Modifier.size(26.dp),
                        )
                    },
                    title = "暂无${selectedCategory.label}素材",
                    subtitle = "上传图片将自动存入当前分类并可直接勾选使用",
                    actionLabel = "上传新图",
                    onAction = launchPhotoPicker,
                )
            }
        } else {
            LazyVerticalGrid(
                columns = GridCells.Fixed(3),
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 220.dp, max = 380.dp),
                contentPadding = PaddingValues(vertical = 2.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                items(
                    items = filteredAssets,
                    key = { it.id },
                ) { asset ->
                    val isSelected = asset.id in selectedIds
                    val isSelectable = isSelected || selectedIds.size < maxSelection
                    PickerAssetTile(
                        asset = asset,
                        modifier = assetItemMotion(motion),
                        serverConfig = serverConfig,
                        selected = isSelected,
                        enabled = isSelectable,
                        onClick = { onToggleSelect(asset) },
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(16.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            DreaminaSecondaryButton(
                text = "取消",
                onClick = onDismiss,
                modifier = Modifier.height(48.dp),
                borderColor = colors.lineHover,
            )
            DreaminaPrimaryButton(
                text = "确认选择 (${selectedIds.size})",
                onClick = onConfirm,
                enabled = !isUploading,
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@Composable
private fun PickerAssetTile(
    asset: LibraryAsset,
    serverConfig: ServerConfig,
    selected: Boolean,
    enabled: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val targetColor = if (selected) colors.brand else colors.line
    val borderColor = if (motion) {
        animateColorAsState(targetColor, tween(160), label = "pickerTileBorder").value
    } else targetColor
    val targetAlpha = if (enabled) 1f else 0.45f
    val opacity = if (motion) animateFloatAsState(targetAlpha, tween(150), label = "pickerLimit") else null
    val tileShape = RoundedCornerShape(12.dp)

    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier
            .fillMaxWidth()
            .aspectRatio(1f)
            .tactilePress(enabled = enabled)
            .graphicsLayer { alpha = opacity?.value ?: targetAlpha },
        shape = tileShape,
        color = colors.surfaceSubtle,
        border = BorderStroke(if (selected) 2.dp else 1.dp, borderColor),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .clip(tileShape),
        ) {
            AssetThumbnailImage(
                asset = asset,
                serverConfig = serverConfig,
                modifier = Modifier.fillMaxSize(),
            )

            // Bottom editorial caption scrim
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .align(Alignment.BottomCenter)
                    .background(
                        Brush.verticalGradient(
                            colors = listOf(
                                Color.Transparent,
                                Color.Black.copy(alpha = 0.68f),
                            ),
                        ),
                    )
                    .padding(horizontal = 7.dp, vertical = 5.dp),
            ) {
                Text(
                    text = asset.name,
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                    color = Color.White,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            // Indigo checkmark ring indicator
            Box(
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(6.dp)
                    .size(22.dp)
                    .clip(CircleShape)
                    .background(
                        if (selected) colors.brand else Color.Black.copy(alpha = 0.42f),
                    )
                    .border(
                        width = 1.5.dp,
                        color = if (selected) colors.onBrand.copy(alpha = 0.25f) else Color.White.copy(alpha = 0.85f),
                        shape = CircleShape,
                    ),
                contentAlignment = Alignment.Center,
            ) {
                AnimatedVisibility(
                    visible = selected,
                    enter = if (motion) fadeIn(tween(100)) + scaleIn(
                        animationSpec = spring(dampingRatio = 0.6f, stiffness = 700f),
                        initialScale = 0.4f,
                    ) else EnterTransition.None,
                    exit = if (motion) fadeOut(tween(100)) + scaleOut(tween(120), targetScale = 0.5f) else ExitTransition.None,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Check,
                        contentDescription = "已选中",
                        tint = colors.onBrand,
                        modifier = Modifier.size(14.dp),
                    )
                }
            }
        }
    }
}

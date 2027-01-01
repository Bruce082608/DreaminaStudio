package xyz.dreaminastudio.feature.assets

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.studioGive
import xyz.dreaminastudio.core.designsystem.studioItem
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
        action = {
            if (isUploading) {
                Box(Modifier.size(44.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 1.8.dp, color = colors.muted)
                }
            } else {
                StudioRoundButton(StudioIcons.Add, "上传新图", launchPhotoPicker)
            }
        },
    ) {
        DreaminaSegmentedControl(
            options = LibraryCategory.entries,
            selected = selectedCategory,
            label = { category ->
                val count = categoryCounts[category] ?: 0
                if (count > 0) "${category.label} $count" else category.label
            },
            onSelect = { selectedCategory = it },
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(modifier = Modifier.height(12.dp))

        if (filteredAssets.isEmpty()) {
            Box(
                modifier = Modifier.fillMaxWidth().heightIn(min = 240.dp, max = 400.dp),
                contentAlignment = Alignment.Center,
            ) {
                DreaminaEmptyState(
                    icon = { Icon(StudioIcons.Image, contentDescription = null, modifier = Modifier.size(24.dp)) },
                    title = "还没有${selectedCategory.label}素材",
                    subtitle = "上传的图片会存入这一类，并可直接选用。",
                    actionLabel = "上传新图",
                    onAction = launchPhotoPicker,
                )
            }
        } else {
            LazyVerticalGrid(
                columns = GridCells.Fixed(3),
                modifier = Modifier.fillMaxWidth().heightIn(min = 240.dp, max = 400.dp).clip(MaterialTheme.shapes.medium),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                items(items = filteredAssets, key = { it.id }) { asset ->
                    val isSelected = asset.id in selectedIds
                    PickerAssetTile(
                        asset = asset,
                        modifier = studioItem(),
                        serverConfig = serverConfig,
                        selected = isSelected,
                        enabled = isSelected || selectedIds.size < maxSelection,
                        onClick = { onToggleSelect(asset) },
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(16.dp))
        DreaminaPrimaryButton(
            text = if (selectedIds.isEmpty()) "完成" else "使用所选 ${selectedIds.size}/$maxSelection",
            onClick = onConfirm,
            enabled = !isUploading,
            modifier = Modifier.fillMaxWidth(),
        )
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
    val motion = DreaminaTheme.motion
    val shape = MaterialTheme.shapes.medium
    val interactions = remember { MutableInteractionSource() }
    val shown by animateFloatAsState(if (enabled) 1f else 0.45f, motion.tint(), label = "pickable")
    val ring by animateColorAsState(if (selected) colors.ink else colors.ink.copy(alpha = 0f), motion.tint(), label = "picked")
    Box(
        modifier = modifier
            .fillMaxWidth()
            .aspectRatio(1f)
            .studioGive(interactions, 0.95f, enabled && motion.on)
            .graphicsLayer { alpha = shown }
            .clip(shape)
            .toggleable(
                value = selected, interactionSource = interactions, indication = LocalIndication.current, enabled = enabled,
                role = Role.Checkbox, onValueChange = { onClick() },
            )
            .border(2.dp, ring, shape),
    ) {
        AssetThumbnailImage(asset = asset, serverConfig = serverConfig, modifier = Modifier.fillMaxSize())
        Text(
            text = asset.name,
            modifier = Modifier
                .fillMaxWidth()
                .align(Alignment.BottomCenter)
                .background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = 0.6f))))
                .padding(start = 9.dp, end = 9.dp, top = 14.dp, bottom = 7.dp),
            style = MaterialTheme.typography.labelSmall,
            color = Color.White,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Box(
            modifier = Modifier
                .align(Alignment.TopEnd)
                .padding(7.dp)
                .size(22.dp)
                .background(if (selected) colors.ink else Color.Black.copy(alpha = 0.28f), CircleShape)
                .then(if (selected) Modifier else Modifier.border(1.5.dp, Color.White, CircleShape)),
            contentAlignment = Alignment.Center,
        ) {
            if (selected) Icon(StudioIcons.Check, contentDescription = null, tint = colors.onInk, modifier = Modifier.size(14.dp))
        }
    }
}

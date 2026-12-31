package xyz.dreaminastudio.feature.inspiration

import android.net.Uri
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.BrokenImage
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.outlined.MovieCreation
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.InspirationBriefDraft
import xyz.dreaminastudio.core.model.InspirationIdea
import xyz.dreaminastudio.core.model.InspirationInsight
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.feature.assets.AssetPickerBottomSheet
import xyz.dreaminastudio.feature.assets.AssetsOrdering

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DirectorBriefSheet(
    idea: InspirationIdea,
    draft: InspirationBriefDraft,
    selectedAssets: List<LibraryAsset>,
    assetRoleAnnotations: Map<String, String>,
    libraryAssets: List<LibraryAsset>,
    serverConfig: ServerConfig,
    isUploadingAsset: Boolean,
    assetError: String?,
    insights: List<InspirationInsight>,
    sourceUrl: String,
    onUpdateFields: (direction: String?, characters: String?, notes: String?) -> Unit,
    onToggleAsset: (LibraryAsset) -> Unit,
    onUpdateRoleAnnotation: (assetId: String, role: String) -> Unit,
    onUploadNewAssets: (List<Uri>, LibraryCategory) -> Unit,
    onSubmitToDirector: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    var showAssetPicker by rememberSaveable { mutableStateOf(false) }
    var previewExpanded by rememberSaveable { mutableStateOf(true) }

    val selectedAssetIds = remember(selectedAssets) {
        selectedAssets.map { it.id }.toSet()
    }

    val liveBriefPreview = remember(
        idea,
        draft.direction,
        draft.characters,
        draft.notes,
        selectedAssets,
        assetRoleAnnotations,
        insights,
        sourceUrl,
    ) {
        InspirationBriefBuilder.buildDirectorBriefPrompt(
            idea = idea,
            customDirection = draft.direction,
            characters = draft.characters,
            extraNotes = draft.notes,
            selectedAssets = selectedAssets,
            assetRoleAnnotations = assetRoleAnnotations,
            insights = insights,
            sourceUrl = sourceUrl,
        )
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "编辑制作简报",
        subtitle = "所选点子 · ${idea.title}",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 560.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Selected idea summary pill card
            Surface(
                shape = RoundedCornerShape(14.dp),
                color = colors.brandSoft.copy(alpha = 0.65f),
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = idea.premise,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.ink,
                    )
                    if (idea.borrow.isNotBlank()) {
                        Text(
                            text = "叙事借法 · ${idea.borrow}",
                            style = MaterialTheme.typography.labelMedium,
                            color = colors.brandInk,
                        )
                    }
                }
            }

            DreaminaTextField(
                value = draft.direction,
                onValueChange = { if (it.length <= 200) onUpdateFields(it, null, null) },
                label = "给导演的创作方向",
                placeholder = "如：甜蜜互动、俏皮反差、轻松调情",
                singleLine = false,
            )

            DreaminaTextField(
                value = draft.characters,
                onValueChange = { if (it.length <= 100) onUpdateFields(null, it, null) },
                label = "出演角色",
                placeholder = "如：星见雅 × 哲，可写角色关系",
                singleLine = true,
            )

            DreaminaTextField(
                value = draft.notes,
                onValueChange = { if (it.length <= 300) onUpdateFields(null, null, it) },
                label = "补充要求（可选）",
                placeholder = "如：只用一个场景，结尾留一个反转",
                singleLine = false,
            )

            // Reference assets section
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            text = "参考资产 (${selectedAssets.size} / ${InspirationBriefBuilder.MAX_BRIEF_ASSETS})",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                        )
                        Text(
                            text = "角色图可标注对应角色，将随简报一并交给导演",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
                    DreaminaSecondaryButton(
                        text = "从资产库选择",
                        onClick = { showAssetPicker = true },
                        borderColor = colors.lineHover,
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Outlined.Collections,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                        },
                    )
                }

                if (!assetError.isNullOrBlank()) {
                    Text(
                        text = assetError,
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.danger,
                    )
                }

                if (selectedAssets.isEmpty()) {
                    Surface(
                        onClick = { showAssetPicker = true },
                        shape = RoundedCornerShape(12.dp),
                        color = colors.surfaceSubtle,
                        border = BorderStroke(1.dp, colors.line),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 14.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.Collections,
                                contentDescription = null,
                                tint = colors.muted,
                                modifier = Modifier.size(18.dp),
                            )
                            Text(
                                text = "暂未关联角色或场景参考图，点击从资产库选取",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                        }
                    }
                } else {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        selectedAssets.forEach { asset ->
                            BriefAssetRow(
                                asset = asset,
                                serverConfig = serverConfig,
                                roleValue = assetRoleAnnotations[asset.id].orEmpty(),
                                onRoleChange = { onUpdateRoleAnnotation(asset.id, it) },
                                onRemove = { onToggleAsset(asset) },
                            )
                        }
                    }
                }
            }

            // Live Director Brief Preview
            Surface(
                shape = RoundedCornerShape(14.dp),
                color = colors.surfaceSubtle,
                border = BorderStroke(1.dp, colors.line),
            ) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { previewExpanded = !previewExpanded }
                            .padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Text(
                                text = "实时简报预览",
                                style = MaterialTheme.typography.titleSmall,
                                color = colors.ink,
                            )
                            DreaminaStatusBadge(
                                text = "将发送给 AI 导演",
                                tone = BadgeTone.Brand,
                            )
                        }
                        Icon(
                            imageVector = if (previewExpanded) {
                                Icons.Rounded.ExpandLess
                            } else {
                                Icons.Rounded.ExpandMore
                            },
                            contentDescription = if (previewExpanded) "收起预览" else "展开预览",
                            tint = colors.muted,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    AnimatedVisibility(visible = previewExpanded) {
                        Surface(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(start = 12.dp, end = 12.dp, bottom = 12.dp),
                            shape = RoundedCornerShape(10.dp),
                            color = colors.surface,
                            border = BorderStroke(1.dp, colors.lineSoft),
                        ) {
                            Text(
                                text = liveBriefPreview,
                                modifier = Modifier.padding(12.dp),
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                        }
                    }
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
                text = "交给 AI 导演",
                onClick = onSubmitToDirector,
                enabled = !isUploadingAsset,
                loading = isUploadingAsset,
                modifier = Modifier.weight(1f),
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.MovieCreation,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                },
            )
        }
    }

    if (showAssetPicker) {
        AssetPickerBottomSheet(
            assets = libraryAssets,
            serverConfig = serverConfig,
            selectedIds = selectedAssetIds,
            maxSelection = InspirationBriefBuilder.MAX_BRIEF_ASSETS,
            isUploading = isUploadingAsset,
            onToggleSelect = onToggleAsset,
            onUploadNew = onUploadNewAssets,
            onConfirm = { showAssetPicker = false },
            onDismiss = { showAssetPicker = false },
        )
    }
}

@Composable
private fun BriefAssetRow(
    asset: LibraryAsset,
    serverConfig: ServerConfig,
    roleValue: String,
    onRoleChange: (String) -> Unit,
    onRemove: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        shape = RoundedCornerShape(12.dp),
        color = colors.surface,
        border = BorderStroke(1.dp, colors.line),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            BriefAssetThumbnail(
                asset = asset,
                serverConfig = serverConfig,
                modifier = Modifier
                    .size(52.dp)
                    .clip(RoundedCornerShape(10.dp)),
            )
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = asset.name,
                        modifier = Modifier.weight(1f, fill = false),
                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Medium),
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    DreaminaStatusBadge(
                        text = asset.category.label,
                        tone = if (asset.category == LibraryCategory.CHARACTER) {
                            BadgeTone.Brand
                        } else {
                            BadgeTone.Warm
                        },
                    )
                }

                if (asset.category == LibraryCategory.CHARACTER) {
                    OutlinedTextField(
                        value = roleValue,
                        onValueChange = { if (it.length <= 40) onRoleChange(it) },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        placeholder = {
                            Text(
                                text = "对应角色（如：星见雅）",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.faint,
                            )
                        },
                        textStyle = MaterialTheme.typography.bodySmall,
                        shape = RoundedCornerShape(8.dp),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedTextColor = colors.ink,
                            unfocusedTextColor = colors.ink,
                            focusedContainerColor = colors.surfaceSubtle,
                            unfocusedContainerColor = colors.surfaceSubtle,
                            focusedBorderColor = colors.brand,
                            unfocusedBorderColor = colors.lineSoft,
                            cursorColor = colors.brand,
                        ),
                    )
                } else {
                    Text(
                        text = "场景参考 · 作为环境与氛围基调",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }
            }
            Surface(
                onClick = onRemove,
                shape = CircleShape,
                color = colors.surfaceSubtle,
                modifier = Modifier.size(32.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Rounded.Close,
                        contentDescription = "移除 ${asset.name}",
                        tint = colors.muted,
                        modifier = Modifier.size(16.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun BriefAssetThumbnail(
    asset: LibraryAsset,
    serverConfig: ServerConfig,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val colors = DreaminaTheme.colors
    val thumbUrl = remember(asset.id, asset.thumbUrl, serverConfig) {
        AssetsOrdering.resolveThumbnailUrl(asset, serverConfig)
    }
    val request = remember(context, thumbUrl) {
        ImageRequest.Builder(context)
            .data(thumbUrl)
            .crossfade(true)
            .build()
    }
    if (thumbUrl.isBlank()) {
        Box(
            modifier = modifier.background(colors.surfaceSubtle),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = Icons.Outlined.BrokenImage,
                contentDescription = null,
                tint = colors.faint,
                modifier = Modifier.size(20.dp),
            )
        }
    } else {
        SubcomposeAsyncImage(
            model = request,
            contentDescription = asset.name,
            contentScale = ContentScale.Crop,
            modifier = modifier.background(colors.surfaceSubtle),
            loading = {
                DreaminaShimmerBox(
                    modifier = Modifier.fillMaxSize(),
                    shape = RoundedCornerShape(0.dp),
                )
            },
            error = {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .background(colors.surfaceSubtle),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Outlined.BrokenImage,
                        contentDescription = null,
                        tint = colors.faint,
                        modifier = Modifier.size(20.dp),
                    )
                }
            },
            success = { state ->
                Image(
                    painter = state.painter,
                    contentDescription = asset.name,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            },
        )
    }
}

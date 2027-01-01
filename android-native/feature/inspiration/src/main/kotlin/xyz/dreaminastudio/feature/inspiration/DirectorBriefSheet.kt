package xyz.dreaminastudio.feature.inspiration

import android.net.Uri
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
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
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
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioNote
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
    var previewExpanded by rememberSaveable { mutableStateOf(false) }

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

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "制作简报") {
        Column(
            modifier = Modifier.fillMaxWidth().heightIn(max = 600.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            StudioGroup {
                row(
                    idea.title,
                    subtitle = listOf(idea.premise, idea.borrow).filter { it.isNotBlank() }.joinToString("\n"),
                    subtitleLines = 6,
                )
            }
            DreaminaTextField(
                value = draft.direction,
                onValueChange = { if (it.length <= 200) onUpdateFields(it, null, null) },
                label = "创作方向",
                placeholder = "如：甜蜜互动、俏皮反差、轻松调情",
                singleLine = false,
            )
            DreaminaTextField(
                value = draft.characters,
                onValueChange = { if (it.length <= 100) onUpdateFields(null, it, null) },
                label = "出演角色",
                placeholder = "如：星见雅 × 哲，可写角色关系",
            )
            DreaminaTextField(
                value = draft.notes,
                onValueChange = { if (it.length <= 300) onUpdateFields(null, null, it) },
                label = "补充要求（可选）",
                placeholder = "如：只用一个场景，结尾留一个反转",
                singleLine = false,
            )

            StudioGroup {
                row(
                    "参考资产",
                    subtitle = "角色图可以写明对应的角色",
                    value = "${selectedAssets.size}/${InspirationBriefBuilder.MAX_BRIEF_ASSETS}",
                    chevron = true,
                ) { showAssetPicker = true }
                selectedAssets.forEach { asset ->
                    item {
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
            if (!assetError.isNullOrBlank()) StudioNote(assetError, tone = BadgeTone.Danger)

            StudioGroup {
                row(
                    "发送给 AI 导演的内容",
                    trailing = {
                        Icon(
                            if (previewExpanded) StudioIcons.ExpandLess else StudioIcons.ExpandMore,
                            contentDescription = if (previewExpanded) "收起预览" else "展开预览",
                            modifier = Modifier.size(18.dp), tint = colors.muted,
                        )
                    },
                ) { previewExpanded = !previewExpanded }
                if (previewExpanded) {
                    item {
                        Text(
                            text = liveBriefPreview,
                            modifier = Modifier.padding(horizontal = 13.dp, vertical = 12.dp),
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                    }
                }
            }
        }
        Spacer(modifier = Modifier.height(16.dp))
        DreaminaPrimaryButton(
            text = "交给 AI 导演",
            onClick = onSubmitToDirector,
            enabled = !isUploadingAsset,
            loading = isUploadingAsset,
            modifier = Modifier.fillMaxWidth(),
        )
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
    Row(
        modifier = Modifier.fillMaxWidth().padding(start = 12.dp, top = 8.dp, end = 4.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        BriefAssetThumbnail(
            asset = asset,
            serverConfig = serverConfig,
            modifier = Modifier.size(44.dp).clip(MaterialTheme.shapes.small),
        )
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(
                text = asset.name,
                style = MaterialTheme.typography.bodyLarge,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (asset.category == LibraryCategory.CHARACTER) {
                Box(contentAlignment = Alignment.CenterStart) {
                    if (roleValue.isEmpty()) {
                        Text("写上对应的角色，如：星见雅", style = MaterialTheme.typography.bodySmall, color = colors.faint, maxLines = 1)
                    }
                    BasicTextField(
                        value = roleValue,
                        onValueChange = { if (it.length <= 40) onRoleChange(it) },
                        modifier = Modifier.fillMaxWidth().semantics { contentDescription = "${asset.name}对应的角色" },
                        singleLine = true,
                        textStyle = MaterialTheme.typography.bodySmall.copy(color = colors.ink),
                        cursorBrush = SolidColor(colors.ink),
                    )
                }
            } else {
                Text("场景参考", style = MaterialTheme.typography.bodySmall, color = colors.muted)
            }
        }
        Box(
            Modifier.size(40.dp).clip(CircleShape).clickable(onClick = onRemove).semantics { contentDescription = "移除${asset.name}" },
            contentAlignment = Alignment.Center,
        ) { Icon(StudioIcons.Close, contentDescription = null, tint = colors.muted, modifier = Modifier.size(16.dp)) }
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
                imageVector = StudioIcons.BrokenImage,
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
                        imageVector = StudioIcons.BrokenImage,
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

package xyz.dreaminastudio.feature.create

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.outlined.AddPhotoAlternate
import androidx.compose.material.icons.outlined.Audiotrack
import androidx.compose.material.icons.outlined.CloudDone
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.HighQuality
import androidx.compose.material.icons.outlined.Movie
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material.icons.rounded.SwapHoriz
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaCard
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.ReferenceLimits
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import java.util.Locale
import kotlin.math.roundToInt

@Composable
fun ReferenceMediaSection(
    taskType: String,
    limits: ReferenceLimits,
    imageRefs: List<UploadedReferenceItem>,
    videoRefs: List<UploadedReferenceItem>,
    audioRefs: List<UploadedReferenceItem>,
    firstFrameRef: UploadedReferenceItem?,
    lastFrameRef: UploadedReferenceItem?,
    transitionPrompts: List<String>,
    transitionDurations: List<Double>,
    onPickSingleImage: () -> Unit,
    onPickMultipleImages: (remaining: Int) -> Unit,
    onPickFirstFrame: () -> Unit,
    onPickLastFrame: () -> Unit,
    onSwapFrames: () -> Unit,
    onPickVideos: (remaining: Int) -> Unit,
    onPickAudios: () -> Unit,
    onRemoveReference: (kind: String, localKey: String) -> Unit,
    onRetryUpload: (kind: String, localKey: String) -> Unit,
    onMoveMultiframe: (fromIndex: Int, toIndex: Int) -> Unit,
    onUpdateTransitionPrompt: (segmentIndex: Int, prompt: String) -> Unit,
    onUpdateTransitionDuration: (segmentIndex: Int, duration: Double) -> Unit,
    onInsertMention: (tag: String) -> Unit,
    modifier: Modifier = Modifier,
) {
    when (taskType) {
        AgentTaskType.IMAGE2VIDEO.raw,
        AgentTaskType.IMAGE_UPSCALE.raw,
        -> SingleImageReferenceCard(
            item = imageRefs.firstOrNull(),
            isUpscale = taskType == AgentTaskType.IMAGE_UPSCALE.raw,
            onPick = onPickSingleImage,
            onRemove = { key -> onRemoveReference("image", key) },
            onRetry = { key -> onRetryUpload("image", key) },
            modifier = modifier,
        )

        AgentTaskType.FRAMES2VIDEO.raw -> FramesPairSection(
            firstFrame = firstFrameRef,
            lastFrame = lastFrameRef,
            onPickFirst = onPickFirstFrame,
            onPickLast = onPickLastFrame,
            onSwap = onSwapFrames,
            onRemove = { key -> onRemoveReference("image", key) },
            onRetry = { key -> onRetryUpload("image", key) },
            modifier = modifier,
        )

        AgentTaskType.MULTIMODAL2VIDEO.raw -> MultimodalTraySection(
            limits = limits,
            imageRefs = imageRefs,
            videoRefs = videoRefs,
            audioRefs = audioRefs,
            onAddImages = {
                val remByType = limits.imageMax - imageRefs.size
                val remTotal = limits.totalMax - (imageRefs.size + videoRefs.size + audioRefs.size)
                val remaining = minOf(remByType, remTotal).coerceAtLeast(0)
                if (remaining > 0) onPickMultipleImages(remaining)
            },
            onAddVideos = {
                val remByType = limits.videoMax - videoRefs.size
                val remTotal = limits.totalMax - (imageRefs.size + videoRefs.size + audioRefs.size)
                val remaining = minOf(remByType, remTotal).coerceAtLeast(0)
                if (remaining > 0) onPickVideos(remaining)
            },
            onAddAudios = onPickAudios,
            onRemove = onRemoveReference,
            onRetry = onRetryUpload,
            onInsertMention = onInsertMention,
            modifier = modifier,
        )

        AgentTaskType.MULTIFRAME2VIDEO.raw -> MultiframeSection(
            limits = limits,
            imageRefs = imageRefs,
            transitionPrompts = transitionPrompts,
            transitionDurations = transitionDurations,
            onAddImages = {
                val remaining = (limits.imageMax - imageRefs.size).coerceAtLeast(0)
                if (remaining > 0) onPickMultipleImages(remaining)
            },
            onRemove = { key -> onRemoveReference("image", key) },
            onRetry = { key -> onRetryUpload("image", key) },
            onMove = onMoveMultiframe,
            onUpdateTransitionPrompt = onUpdateTransitionPrompt,
            onUpdateTransitionDuration = onUpdateTransitionDuration,
            modifier = modifier,
        )

        AgentTaskType.IMAGE2IMAGE.raw -> Image2ImageStripSection(
            limits = limits,
            imageRefs = imageRefs,
            onAddImages = {
                val remaining = (limits.imageMax - imageRefs.size).coerceAtLeast(0)
                if (remaining > 0) onPickMultipleImages(remaining)
            },
            onRemove = { key -> onRemoveReference("image", key) },
            onRetry = { key -> onRetryUpload("image", key) },
            modifier = modifier,
        )
    }
}

@Composable
private fun SingleImageReferenceCard(
    item: UploadedReferenceItem?,
    isUpscale: Boolean,
    onPick: () -> Unit,
    onRemove: (String) -> Unit,
    onRetry: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val shape = RoundedCornerShape(18.dp)

    Surface(
        onClick = onPick,
        modifier = modifier
            .fillMaxWidth()
            .height(176.dp)
            .tactilePress(),
        shape = shape,
        color = colors.glassSurface,
        border = BorderStroke(
            width = 1.dp,
            color = if (item != null) colors.brandLine else colors.glassBorder,
        ),
    ) {
        if (item == null) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(20.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Surface(
                    modifier = Modifier.size(48.dp),
                    shape = CircleShape,
                    color = colors.brandSoft,
                    border = BorderStroke(1.dp, colors.brandLine),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = if (isUpscale) {
                                Icons.Outlined.HighQuality
                            } else {
                                Icons.Outlined.AddPhotoAlternate
                            },
                            contentDescription = null,
                            modifier = Modifier.size(22.dp),
                            tint = colors.brandInk,
                        )
                    }
                }
                Spacer(modifier = Modifier.height(12.dp))
                Text(
                    text = if (isUpscale) "选择需要高清放大的原图" else "选择参考起始图片",
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = if (isUpscale) {
                        "一键智能超分至 2K / 4K / 8K 细节画质"
                    } else {
                        "支持 JPG / PNG / WebP，点击从相册选取"
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
            }
        } else {
            Box(modifier = Modifier.fillMaxSize()) {
                ReferencePreviewVisual(
                    item = item,
                    modifier = Modifier.fillMaxSize(),
                )
                UploadOverlayScrim(
                    item = item,
                    onRetry = { onRetry(item.localKey) },
                )
                Row(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(10.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    FrostedActionChip(
                        label = "更换",
                        onClick = onPick,
                    )
                    FrostedCloseButton(
                        onClick = { onRemove(item.localKey) },
                    )
                }
                Surface(
                    modifier = Modifier
                        .align(Alignment.BottomStart)
                        .padding(10.dp),
                    shape = CircleShape,
                    color = colors.surfaceGlass,
                ) {
                    Text(
                        text = item.name,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                        style = MaterialTheme.typography.labelSmall,
                        color = Color.White,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
private fun FramesPairSection(
    firstFrame: UploadedReferenceItem?,
    lastFrame: UploadedReferenceItem?,
    onPickFirst: () -> Unit,
    onPickLast: () -> Unit,
    onSwap: () -> Unit,
    onRemove: (String) -> Unit,
    onRetry: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors

    DreaminaCard(
        modifier = modifier.fillMaxWidth(),
        contentPadding = PaddingValues(14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "首尾帧关键画面",
                style = MaterialTheme.typography.titleSmall,
                color = colors.ink,
            )
            DreaminaStatusBadge(
                text = "${listOfNotNull(firstFrame, lastFrame).size} / 2 帧",
                tone = if (firstFrame != null && lastFrame != null) {
                    BadgeTone.Brand
                } else {
                    BadgeTone.Neutral
                },
            )
        }

        Spacer(modifier = Modifier.height(12.dp))

        Box(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                FrameSlotCard(
                    slotLabel = "首帧",
                    item = firstFrame,
                    onPick = onPickFirst,
                    onRemove = { firstFrame?.let { onRemove(it.localKey) } },
                    onRetry = { firstFrame?.let { onRetry(it.localKey) } },
                    modifier = Modifier.weight(1f),
                )
                FrameSlotCard(
                    slotLabel = "尾帧",
                    item = lastFrame,
                    onPick = onPickLast,
                    onRemove = { lastFrame?.let { onRemove(it.localKey) } },
                    onRetry = { lastFrame?.let { onRetry(it.localKey) } },
                    modifier = Modifier.weight(1f),
                )
            }

            Surface(
                onClick = onSwap,
                enabled = firstFrame != null || lastFrame != null,
                modifier = Modifier
                    .align(Alignment.Center)
                    .size(36.dp)
                    .tactilePress(enabled = firstFrame != null || lastFrame != null),
                shape = CircleShape,
                color = colors.surfaceElevated,
                border = BorderStroke(1.dp, colors.lineHover),
                shadowElevation = 4.dp,
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Rounded.SwapHoriz,
                        contentDescription = "交换首尾帧",
                        modifier = Modifier.size(18.dp),
                        tint = if (firstFrame != null || lastFrame != null) {
                            colors.brandInk
                        } else {
                            colors.faint
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun FrameSlotCard(
    slotLabel: String,
    item: UploadedReferenceItem?,
    onPick: () -> Unit,
    onRemove: () -> Unit,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onPick,
        modifier = modifier
            .height(144.dp)
            .tactilePress(),
        shape = RoundedCornerShape(14.dp),
        color = colors.surfaceSubtle,
        border = BorderStroke(1.dp, if (item != null) colors.brandLine else colors.line),
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            if (item == null) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Icon(
                        imageVector = Icons.Outlined.AddPhotoAlternate,
                        contentDescription = null,
                        modifier = Modifier.size(24.dp),
                        tint = colors.brandInk,
                    )
                    Spacer(modifier = Modifier.height(6.dp))
                    Text(
                        text = "添加$slotLabel",
                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Medium),
                        color = colors.ink,
                    )
                }
            } else {
                ReferencePreviewVisual(item = item, modifier = Modifier.fillMaxSize())
                UploadOverlayScrim(item = item, onRetry = onRetry)
                FrostedCloseButton(
                    onClick = onRemove,
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(6.dp),
                )
            }

            Surface(
                modifier = Modifier
                    .align(Alignment.TopStart)
                    .padding(6.dp),
                shape = CircleShape,
                color = if (item != null) colors.surfaceGlass else colors.surface,
                border = if (item == null) BorderStroke(1.dp, colors.line) else null,
            ) {
                Text(
                    text = slotLabel,
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = if (item != null) Color.White else colors.muted,
                )
            }
        }
    }
}

@Composable
private fun MultimodalTraySection(
    limits: ReferenceLimits,
    imageRefs: List<UploadedReferenceItem>,
    videoRefs: List<UploadedReferenceItem>,
    audioRefs: List<UploadedReferenceItem>,
    onAddImages: () -> Unit,
    onAddVideos: () -> Unit,
    onAddAudios: () -> Unit,
    onRemove: (kind: String, localKey: String) -> Unit,
    onRetry: (kind: String, localKey: String) -> Unit,
    onInsertMention: (tag: String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val totalCount = imageRefs.size + videoRefs.size + audioRefs.size

    val limitSummary = buildString {
        append("图 ${imageRefs.size}/${limits.imageMax}")
        if (limits.videoMax > 0) append(" · 视频 ${videoRefs.size}/${limits.videoMax}")
        if (limits.audioMax > 0) append(" · 音频 ${audioRefs.size}/${limits.audioMax}")
    }

    DreaminaCard(
        modifier = modifier.fillMaxWidth(),
        contentPadding = PaddingValues(14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "全能参考素材",
                style = MaterialTheme.typography.titleSmall,
                color = colors.ink,
            )
            DreaminaStatusBadge(
                text = limitSummary,
                tone = if (totalCount > 0) BadgeTone.Brand else BadgeTone.Neutral,
            )
        }

        Spacer(modifier = Modifier.height(10.dp))

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (limits.imageMax > 0) {
                AddMediaPill(
                    icon = Icons.Outlined.AddPhotoAlternate,
                    label = "+ 图片",
                    enabled = imageRefs.size < limits.imageMax && totalCount < limits.totalMax,
                    onClick = onAddImages,
                )
            }
            if (limits.videoMax > 0) {
                AddMediaPill(
                    icon = Icons.Outlined.Movie,
                    label = "+ 视频",
                    enabled = videoRefs.size < limits.videoMax && totalCount < limits.totalMax,
                    onClick = onAddVideos,
                )
            }
            if (limits.audioMax > 0) {
                AddMediaPill(
                    icon = Icons.Outlined.Audiotrack,
                    label = "+ 音频",
                    enabled = audioRefs.size < limits.audioMax && totalCount < limits.totalMax,
                    onClick = onAddAudios,
                )
            }
        }

        if (totalCount > 0) {
            Spacer(modifier = Modifier.height(12.dp))
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                imageRefs.forEachIndexed { idx, item ->
                    val tag = CreateDraftReducer.buildMentionTag("image", idx + 1)
                    MultimodalRefTile(
                        item = item,
                        mentionTag = tag,
                        onTapMention = { onInsertMention(tag) },
                        onRemove = { onRemove("image", item.localKey) },
                        onRetry = { onRetry("image", item.localKey) },
                    )
                }
                videoRefs.forEachIndexed { idx, item ->
                    val tag = CreateDraftReducer.buildMentionTag("video", idx + 1)
                    MultimodalRefTile(
                        item = item,
                        mentionTag = tag,
                        onTapMention = { onInsertMention(tag) },
                        onRemove = { onRemove("video", item.localKey) },
                        onRetry = { onRetry("video", item.localKey) },
                    )
                }
                audioRefs.forEachIndexed { idx, item ->
                    val tag = CreateDraftReducer.buildMentionTag("audio", idx + 1)
                    MultimodalRefTile(
                        item = item,
                        mentionTag = tag,
                        onTapMention = { onInsertMention(tag) },
                        onRemove = { onRemove("audio", item.localKey) },
                        onRetry = { onRetry("audio", item.localKey) },
                    )
                }
            }
        }
    }
}

@Composable
private fun MultimodalRefTile(
    item: UploadedReferenceItem,
    mentionTag: String,
    onTapMention: () -> Unit,
    onRemove: () -> Unit,
    onRetry: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        modifier = Modifier
            .width(96.dp)
            .height(114.dp),
        shape = RoundedCornerShape(14.dp),
        color = colors.surfaceSubtle,
        border = BorderStroke(1.dp, if (item.error != null) colors.dangerLine else colors.line),
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            ReferencePreviewVisual(item = item, modifier = Modifier.fillMaxSize())
            UploadOverlayScrim(item = item, onRetry = onRetry)

            FrostedCloseButton(
                onClick = onRemove,
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(5.dp),
            )

            item.durationSeconds?.takeIf { it > 0.0 }?.let { sec ->
                Surface(
                    modifier = Modifier
                        .align(Alignment.TopStart)
                        .padding(5.dp),
                    shape = CircleShape,
                    color = colors.surfaceGlass,
                ) {
                    Text(
                        text = String.format(Locale.US, "%.1fs", sec),
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                        style = MaterialTheme.typography.labelSmall,
                        color = Color.White,
                    )
                }
            }

            Surface(
                onClick = onTapMention,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(5.dp)
                    .tactilePress(),
                shape = CircleShape,
                color = colors.brandSoft,
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Text(
                    text = mentionTag,
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.brandInk,
                    maxLines = 1,
                )
            }
        }
    }
}

@Composable
private fun MultiframeSection(
    limits: ReferenceLimits,
    imageRefs: List<UploadedReferenceItem>,
    transitionPrompts: List<String>,
    transitionDurations: List<Double>,
    onAddImages: () -> Unit,
    onRemove: (String) -> Unit,
    onRetry: (String) -> Unit,
    onMove: (fromIndex: Int, toIndex: Int) -> Unit,
    onUpdateTransitionPrompt: (segmentIndex: Int, prompt: String) -> Unit,
    onUpdateTransitionDuration: (segmentIndex: Int, duration: Double) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val totalDuration = transitionDurations.sum()

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        DreaminaCard(
            modifier = Modifier.fillMaxWidth(),
            contentPadding = PaddingValues(14.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column {
                    Text(
                        text = "智能多帧序列",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    Text(
                        text = "上传 2-${limits.imageMax} 张关键帧，按顺序生成连贯故事",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    DreaminaStatusBadge(
                        text = "${imageRefs.size}/${limits.imageMax} 帧",
                        tone = if (imageRefs.size >= 2) BadgeTone.Brand else BadgeTone.Neutral,
                    )
                    if (transitionDurations.isNotEmpty()) {
                        DreaminaStatusBadge(
                            text = "总 ${totalDuration.roundToInt()}s",
                            tone = if (totalDuration >= 2.0) BadgeTone.Success else BadgeTone.Warm,
                        )
                    }
                }
            }

            Spacer(modifier = Modifier.height(12.dp))

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                imageRefs.forEachIndexed { idx, item ->
                    Surface(
                        modifier = Modifier
                            .width(96.dp)
                            .height(122.dp),
                        shape = RoundedCornerShape(14.dp),
                        color = colors.surfaceSubtle,
                        border = BorderStroke(1.dp, colors.line),
                    ) {
                        Box(modifier = Modifier.fillMaxSize()) {
                            ReferencePreviewVisual(item = item, modifier = Modifier.fillMaxSize())
                            UploadOverlayScrim(item = item, onRetry = { onRetry(item.localKey) })

                            Surface(
                                modifier = Modifier
                                    .align(Alignment.TopStart)
                                    .padding(5.dp),
                                shape = CircleShape,
                                color = colors.surfaceGlass,
                            ) {
                                Text(
                                    text = "#${idx + 1}",
                                    modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
                                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                    color = Color.White,
                                )
                            }

                            FrostedCloseButton(
                                onClick = { onRemove(item.localKey) },
                                modifier = Modifier
                                    .align(Alignment.TopEnd)
                                    .padding(5.dp),
                            )

                            Row(
                                modifier = Modifier
                                    .align(Alignment.BottomCenter)
                                    .fillMaxWidth()
                                    .padding(5.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                            ) {
                                MiniCircleControl(
                                    icon = Icons.AutoMirrored.Rounded.ArrowBack,
                                    enabled = idx > 0,
                                    onClick = { onMove(idx, idx - 1) },
                                )
                                MiniCircleControl(
                                    icon = Icons.AutoMirrored.Rounded.ArrowForward,
                                    enabled = idx < imageRefs.lastIndex,
                                    onClick = { onMove(idx, idx + 1) },
                                )
                            }
                        }
                    }
                }

                if (imageRefs.size < limits.imageMax) {
                    AddTileCard(
                        label = "添加帧",
                        width = 96.dp,
                        height = 122.dp,
                        onClick = onAddImages,
                    )
                }
            }
        }

        if (imageRefs.size == 2) {
            val segDuration = transitionDurations.firstOrNull() ?: 3.0
            DreaminaCard(
                modifier = Modifier.fillMaxWidth(),
                contentPadding = PaddingValues(14.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "图1 → 图2 过渡时长",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                        )
                        Text(
                            text = "2 帧模式由下方主提示词框描述运镜与过渡",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
                    DurationStepperControl(
                        durationSeconds = segDuration,
                        onChange = { next -> onUpdateTransitionDuration(0, next) },
                    )
                }
            }
        } else if (imageRefs.size >= 3) {
            val segmentCount = imageRefs.size - 1
            for (segIdx in 0 until segmentCount) {
                val promptValue = transitionPrompts.getOrElse(segIdx) { "" }
                val segDuration = transitionDurations.getOrElse(segIdx) { 3.0 }
                DreaminaCard(
                    modifier = Modifier.fillMaxWidth(),
                    contentPadding = PaddingValues(14.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        DreaminaStatusBadge(
                            text = "图${segIdx + 1} → 图${segIdx + 2}",
                            tone = BadgeTone.Brand,
                        )
                        DurationStepperControl(
                            durationSeconds = segDuration,
                            onChange = { next -> onUpdateTransitionDuration(segIdx, next) },
                        )
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = colors.surfaceSubtle,
                        border = BorderStroke(1.dp, colors.line),
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 12.dp, vertical = 10.dp),
                        ) {
                            if (promptValue.isEmpty()) {
                                Text(
                                    text = "描述从图${segIdx + 1}过渡到图${segIdx + 2}的镜头与动作…",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = colors.faint,
                                )
                            }
                            BasicTextField(
                                value = promptValue,
                                onValueChange = { onUpdateTransitionPrompt(segIdx, it) },
                                modifier = Modifier.fillMaxWidth(),
                                textStyle = MaterialTheme.typography.bodyMedium.copy(color = colors.ink),
                                cursorBrush = SolidColor(colors.brand),
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun Image2ImageStripSection(
    limits: ReferenceLimits,
    imageRefs: List<UploadedReferenceItem>,
    onAddImages: () -> Unit,
    onRemove: (String) -> Unit,
    onRetry: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    DreaminaCard(
        modifier = modifier.fillMaxWidth(),
        contentPadding = PaddingValues(14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "参考原图",
                style = MaterialTheme.typography.titleSmall,
                color = colors.ink,
            )
            DreaminaStatusBadge(
                text = "${imageRefs.size} / ${limits.imageMax} 张",
                tone = if (imageRefs.isNotEmpty()) BadgeTone.Brand else BadgeTone.Neutral,
            )
        }

        Spacer(modifier = Modifier.height(12.dp))

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            imageRefs.forEachIndexed { idx, item ->
                Surface(
                    modifier = Modifier
                        .width(92.dp)
                        .height(110.dp),
                    shape = RoundedCornerShape(14.dp),
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Box(modifier = Modifier.fillMaxSize()) {
                        ReferencePreviewVisual(item = item, modifier = Modifier.fillMaxSize())
                        UploadOverlayScrim(item = item, onRetry = { onRetry(item.localKey) })
                        Surface(
                            modifier = Modifier
                                .align(Alignment.TopStart)
                                .padding(5.dp),
                            shape = CircleShape,
                            color = colors.surfaceGlass,
                        ) {
                            Text(
                                text = "图${idx + 1}",
                                modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
                                style = MaterialTheme.typography.labelSmall,
                                color = Color.White,
                            )
                        }
                        FrostedCloseButton(
                            onClick = { onRemove(item.localKey) },
                            modifier = Modifier
                                .align(Alignment.TopEnd)
                                .padding(5.dp),
                        )
                    }
                }
            }

            if (imageRefs.size < limits.imageMax) {
                AddTileCard(
                    label = "添加图片",
                    width = 92.dp,
                    height = 110.dp,
                    onClick = onAddImages,
                )
            }
        }
    }
}

@Composable
private fun ReferencePreviewVisual(
    item: UploadedReferenceItem,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    if (item.mediaType == "audio") {
        Column(
            modifier = modifier
                .background(colors.brandSoft)
                .padding(10.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Icon(
                imageVector = Icons.Outlined.Audiotrack,
                contentDescription = null,
                modifier = Modifier.size(26.dp),
                tint = colors.brandInk,
            )
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = item.name,
                style = MaterialTheme.typography.labelSmall,
                color = colors.brandInk,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    } else if (!item.localUriString.isNullOrBlank()) {
        AsyncImage(
            model = item.localUriString,
            contentDescription = item.name,
            modifier = modifier,
            contentScale = ContentScale.Crop,
        )
    } else {
        Column(
            modifier = modifier
                .background(colors.surfaceSubtle)
                .padding(10.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Icon(
                imageVector = if (item.mediaType == "video") {
                    Icons.Outlined.Movie
                } else {
                    Icons.Outlined.CloudDone
                },
                contentDescription = null,
                modifier = Modifier.size(24.dp),
                tint = colors.brandInk,
            )
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = item.name,
                style = MaterialTheme.typography.labelSmall,
                color = colors.muted,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun UploadOverlayScrim(
    item: UploadedReferenceItem,
    onRetry: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    if (item.isUploading) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(colors.scrimDark),
            contentAlignment = Alignment.Center,
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                CircularProgressIndicator(
                    progress = { item.uploadProgress.coerceIn(0.05f, 1f) },
                    modifier = Modifier.size(28.dp),
                    strokeWidth = 2.5.dp,
                    color = Color.White,
                    trackColor = Color.White.copy(alpha = 0.25f),
                )
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "${(item.uploadProgress * 100).roundToInt()}%",
                    style = MaterialTheme.typography.labelSmall,
                    color = Color.White,
                )
            }
        }
    } else if (!item.error.isNullOrBlank()) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(colors.danger.copy(alpha = 0.88f))
                .clickable(onClick = onRetry)
                .padding(8.dp),
            contentAlignment = Alignment.Center,
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Icon(
                    imageVector = Icons.Outlined.ErrorOutline,
                    contentDescription = null,
                    modifier = Modifier.size(20.dp),
                    tint = Color.White,
                )
                Spacer(modifier = Modifier.height(3.dp))
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Refresh,
                        contentDescription = null,
                        modifier = Modifier.size(12.dp),
                        tint = Color.White,
                    )
                    Text(
                        text = "点击重试",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = Color.White,
                    )
                }
            }
        }
    }
}

@Composable
private fun AddMediaPill(
    icon: ImageVector,
    label: String,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = Modifier.tactilePress(enabled = enabled),
        shape = CircleShape,
        color = if (enabled) colors.brandSoft else colors.surfaceSubtle,
        border = BorderStroke(1.dp, if (enabled) colors.brandLine else colors.lineSoft),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                modifier = Modifier.size(15.dp),
                tint = if (enabled) colors.brandInk else colors.faint,
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                color = if (enabled) colors.brandInk else colors.faint,
            )
        }
    }
}

@Composable
private fun AddTileCard(
    label: String,
    width: androidx.compose.ui.unit.Dp,
    height: androidx.compose.ui.unit.Dp,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier
            .width(width)
            .height(height)
            .tactilePress(),
        shape = RoundedCornerShape(14.dp),
        color = colors.surfaceSubtle,
        border = BorderStroke(1.dp, colors.lineHover),
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(8.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Surface(
                modifier = Modifier.size(32.dp),
                shape = CircleShape,
                color = colors.brandSoft,
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Rounded.Add,
                        contentDescription = label,
                        modifier = Modifier.size(18.dp),
                        tint = colors.brandInk,
                    )
                }
            }
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                color = colors.ink,
            )
        }
    }
}

@Composable
private fun FrostedActionChip(
    label: String,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = colors.surfaceGlass,
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.18f)),
    ) {
        Text(
            text = label,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
            color = Color.White,
        )
    }
}

@Composable
private fun FrostedCloseButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = modifier.size(24.dp),
        shape = CircleShape,
        color = colors.surfaceGlass,
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.18f)),
    ) {
        Box(contentAlignment = Alignment.Center) {
            Icon(
                imageVector = Icons.Rounded.Close,
                contentDescription = "移除",
                modifier = Modifier.size(13.dp),
                tint = Color.White,
            )
        }
    }
}

@Composable
private fun MiniCircleControl(
    icon: ImageVector,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = Modifier.size(24.dp),
        shape = CircleShape,
        color = if (enabled) colors.surfaceGlass else colors.surfaceGlass.copy(alpha = 0.35f),
    ) {
        Box(contentAlignment = Alignment.Center) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                modifier = Modifier.size(13.dp),
                tint = if (enabled) Color.White else Color.White.copy(alpha = 0.35f),
            )
        }
    }
}

@Composable
private fun DurationStepperControl(
    durationSeconds: Double,
    onChange: (Double) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val current = durationSeconds.roundToInt().coerceIn(1, 8)
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Surface(
            onClick = { if (current > 1) onChange((current - 1).toDouble()) },
            enabled = current > 1,
            modifier = Modifier.size(28.dp),
            shape = CircleShape,
            color = colors.surfaceSubtle,
            border = BorderStroke(1.dp, colors.line),
        ) {
            Box(contentAlignment = Alignment.Center) {
                Icon(
                    imageVector = Icons.Rounded.Remove,
                    contentDescription = "减少时长",
                    modifier = Modifier.size(15.dp),
                    tint = if (current > 1) colors.ink else colors.faint,
                )
            }
        }
        Text(
            text = "${current}s",
            style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
            color = colors.ink,
        )
        Surface(
            onClick = { if (current < 8) onChange((current + 1).toDouble()) },
            enabled = current < 8,
            modifier = Modifier.size(28.dp),
            shape = CircleShape,
            color = colors.surfaceSubtle,
            border = BorderStroke(1.dp, colors.line),
        ) {
            Box(contentAlignment = Alignment.Center) {
                Icon(
                    imageVector = Icons.Rounded.Add,
                    contentDescription = "增加时长",
                    modifier = Modifier.size(15.dp),
                    tint = if (current < 8) colors.ink else colors.faint,
                )
            }
        }
    }
}

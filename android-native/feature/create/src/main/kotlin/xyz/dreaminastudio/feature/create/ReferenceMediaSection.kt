package xyz.dreaminastudio.feature.create

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import java.util.Locale
import kotlin.math.roundToInt
import xyz.dreaminastudio.core.designsystem.DreaminaCard
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioHeroes
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.rememberHeroSpot
import xyz.dreaminastudio.core.designsystem.studioFill
import xyz.dreaminastudio.core.designsystem.studioHeroSpot
import xyz.dreaminastudio.core.media.FullscreenImagePreviewDialog
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.ReferenceLimits
import xyz.dreaminastudio.core.model.UploadedReferenceItem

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

// ---------- One layout per kind of task ----------

@Composable
private fun SingleImageReferenceCard(
    item: UploadedReferenceItem?,
    isUpscale: Boolean,
    onPick: () -> Unit,
    onRemove: (String) -> Unit,
    onRetry: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val size = modifier.fillMaxWidth().height(196.dp)
    if (item == null) {
        AddTile(
            label = if (isUpscale) "选择要放大的图片" else "选择起始图片",
            note = if (isUpscale) "放大到 2K、4K 或 8K" else "JPG、PNG 或 WebP",
            onClick = onPick,
            modifier = size,
        )
    } else {
        MediaTile(item, { onRemove(item.localKey) }, { onRetry(item.localKey) }, size) {
            TileLabel("更换", Modifier.align(Alignment.BottomStart), description = "更换图片", onClick = onPick)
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
    val canSwap = firstFrame != null || lastFrame != null
    Box(modifier = modifier.fillMaxWidth()) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(Triple("首帧", firstFrame, onPickFirst), Triple("尾帧", lastFrame, onPickLast)).forEach { (label, item, pick) ->
                val size = Modifier.weight(1f).height(164.dp)
                if (item == null) {
                    AddTile(label, pick, size)
                } else {
                    MediaTile(item, { onRemove(item.localKey) }, { onRetry(item.localKey) }, size) {
                        TileLabel("$label · 更换", Modifier.align(Alignment.BottomStart), description = "更换$label", onClick = pick)
                    }
                }
            }
        }
        if (canSwap) {
            StudioRoundButton(
                StudioIcons.SwapHoriz, "交换首尾帧", onSwap,
                modifier = Modifier.align(Alignment.Center), container = colors.surfaceOpaque, outlined = true, size = 40.dp, iconSize = 18.dp,
            )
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
    val totalCount = imageRefs.size + videoRefs.size + audioRefs.size
    val items = imageRefs.map { Triple("image", it, "@" + it.imageRole) } +
        videoRefs.mapIndexed { index, item -> Triple("video", item, CreateDraftReducer.buildMentionTag("video", index + 1)) } +
        audioRefs.mapIndexed { index, item -> Triple("audio", item, CreateDraftReducer.buildMentionTag("audio", index + 1)) }

    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionHead(
            "参考素材",
            listOfNotNull(
                "图 ${imageRefs.size}/${limits.imageMax}",
                if (limits.videoMax > 0) "视频 ${videoRefs.size}/${limits.videoMax}" else null,
                if (limits.audioMax > 0) "音频 ${audioRefs.size}/${limits.audioMax}" else null,
            ).joinToString(" · "),
        )
        if (items.isNotEmpty()) {
            TileRow {
                items.forEach { (kind, item, tag) ->
                    MediaTile(item, { onRemove(kind, item.localKey) }, { onRetry(kind, item.localKey) }, StripTile) {
                        item.durationSeconds?.takeIf { it > 0.0 }?.let { seconds ->
                            TileLabel(String.format(Locale.US, "%.1f 秒", seconds), Modifier.align(Alignment.TopStart))
                        }
                        TileLabel(tag, Modifier.align(Alignment.BottomStart), description = "在提示词里引用 $tag") { onInsertMention(tag) }
                    }
                }
            }
        }
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val room = totalCount < limits.totalMax
            if (limits.imageMax > 0) AddPill("图片", room && imageRefs.size < limits.imageMax, onAddImages)
            if (limits.videoMax > 0) AddPill("视频", room && videoRefs.size < limits.videoMax, onAddVideos)
            if (limits.audioMax > 0) AddPill("音频", room && audioRefs.size < limits.audioMax, onAddAudios)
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
    Column(modifier = modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionHead(
            "关键帧",
            listOfNotNull(
                "${imageRefs.size}/${limits.imageMax}",
                if (transitionDurations.isNotEmpty()) "共 ${transitionDurations.sum().roundToInt()} 秒" else null,
            ).joinToString(" · "),
        )
        TileRow {
            imageRefs.forEachIndexed { index, item ->
                MediaTile(item, { onRemove(item.localKey) }, { onRetry(item.localKey) }, StripTile) {
                    TileLabel("${index + 1}", Modifier.align(Alignment.TopStart))
                    Row(Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(6.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                        TileButton(StudioIcons.ArrowBack, "第 ${index + 1} 张往前移", enabled = index > 0) { onMove(index, index - 1) }
                        TileButton(StudioIcons.ArrowForward, "第 ${index + 1} 张往后移", enabled = index < imageRefs.lastIndex) {
                            onMove(index, index + 1)
                        }
                    }
                }
            }
            if (imageRefs.size < limits.imageMax) AddTile("添加", onAddImages, StripTile)
        }
        if (imageRefs.size < 2) {
            Text(
                "上传 2 到 ${limits.imageMax} 张，按顺序连成一段视频。",
                modifier = Modifier.padding(horizontal = 4.dp), style = MaterialTheme.typography.bodySmall, color = colors.muted,
            )
        }
        for (segment in 0 until imageRefs.size - 1) {
            TransitionCard(
                segment = segment,
                seconds = transitionDurations.getOrElse(segment) { 3.0 },
                onSeconds = { onUpdateTransitionDuration(segment, it) },
                prompt = if (imageRefs.size == 2) null else transitionPrompts.getOrElse(segment) { "" },
                onPrompt = { onUpdateTransitionPrompt(segment, it) },
            )
        }
    }
}

/** How one key frame becomes the next. With only two frames the main prompt describes it. */
@Composable
private fun TransitionCard(
    segment: Int,
    seconds: Double,
    onSeconds: (Double) -> Unit,
    prompt: String?,
    onPrompt: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val current = seconds.roundToInt().coerceIn(1, 8)
    DreaminaCard(Modifier.fillMaxWidth(), contentPadding = PaddingValues(start = 14.dp, top = 8.dp, end = 8.dp, bottom = 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("第 ${segment + 1} 张到第 ${segment + 2} 张", style = MaterialTheme.typography.bodyMedium, color = colors.ink)
                if (prompt == null) Text("过渡写在下方提示词里", style = MaterialTheme.typography.bodySmall, color = colors.muted)
            }
            StudioRoundButton(
                StudioIcons.Remove, "减少时长", { onSeconds((current - 1).toDouble()) },
                enabled = current > 1, container = colors.surfaceOpaque, size = 36.dp, iconSize = 16.dp,
            )
            Text(
                "$current 秒", modifier = Modifier.width(48.dp), textAlign = TextAlign.Center,
                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"), color = colors.ink,
            )
            StudioRoundButton(
                StudioIcons.Add, "增加时长", { onSeconds((current + 1).toDouble()) },
                enabled = current < 8, container = colors.surfaceOpaque, size = 36.dp, iconSize = 16.dp,
            )
        }
        if (prompt != null) {
            Box(Modifier.fillMaxWidth().padding(top = 8.dp, end = 6.dp, bottom = 6.dp)) {
                if (prompt.isEmpty()) {
                    Text("描述这段的镜头与动作", style = MaterialTheme.typography.bodyMedium, color = colors.faint)
                }
                BasicTextField(
                    value = prompt,
                    onValueChange = onPrompt,
                    modifier = Modifier.fillMaxWidth().semantics { contentDescription = "第 ${segment + 1} 段过渡描述" },
                    textStyle = MaterialTheme.typography.bodyMedium.copy(color = colors.ink),
                    cursorBrush = SolidColor(colors.ink),
                )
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
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionHead("参考图", "${imageRefs.size}/${limits.imageMax}")
        TileRow {
            imageRefs.forEachIndexed { index, item ->
                MediaTile(item, { onRemove(item.localKey) }, { onRetry(item.localKey) }, StripTile) {
                    TileLabel("图${index + 1}", Modifier.align(Alignment.BottomStart))
                }
            }
            if (imageRefs.size < limits.imageMax) AddTile("添加", onAddImages, StripTile)
        }
    }
}

// ---------- Shared parts ----------

private val StripTile = Modifier.size(width = 100.dp, height = 124.dp)

@Composable
private fun SectionHead(title: String, count: String) {
    val colors = DreaminaTheme.colors
    Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, modifier = Modifier.weight(1f), style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Normal), color = colors.muted)
        Text(count, style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"), color = colors.muted)
    }
}

@Composable
private fun TileRow(content: @Composable RowScope.() -> Unit) {
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp), content = content)
}

@Composable
private fun AddTile(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, note: String? = null) {
    val colors = DreaminaTheme.colors
    Column(
        modifier = modifier.clip(MaterialTheme.shapes.medium).background(studioFill()).clickable(onClick = onClick).padding(10.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Icon(StudioIcons.Add, contentDescription = null, modifier = Modifier.size(20.dp), tint = colors.ink)
        Spacer(Modifier.height(7.dp))
        Text(label, style = MaterialTheme.typography.bodyMedium, color = colors.ink, maxLines = 1)
        if (note != null) Text(note, style = MaterialTheme.typography.bodySmall, color = colors.muted, maxLines = 1)
    }
}

/** One reference. Tapping a picture opens it over the whole screen. */
@Composable
private fun MediaTile(
    item: UploadedReferenceItem,
    onRemove: () -> Unit,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
    overlay: @Composable BoxScope.() -> Unit = {},
) {
    val picture = item.localUriString?.takeIf { item.mediaType == "image" && it.isNotBlank() }
    val heroes = LocalStudioHeroes.current
    val spot = rememberHeroSpot(item.localKey)
    var previewing by remember(item.localKey) { mutableStateOf(false) }
    if (previewing && picture != null) FullscreenImagePreviewDialog(picture, onDismiss = { previewing = false })
    Box(
        modifier.studioHeroSpot(spot).clip(MaterialTheme.shapes.medium).background(studioFill())
            .clickable(enabled = picture != null, onClickLabel = "预览") {
                heroes.leave(spot, picture)
                previewing = true
            },
    ) {
        ReferencePreviewVisual(item = item, modifier = Modifier.fillMaxSize())
        UploadOverlayScrim(item = item, onRetry = onRetry)
        overlay()
        TileButton(StudioIcons.Close, "移除${item.name}", modifier = Modifier.align(Alignment.TopEnd).padding(6.dp), onClick = onRemove)
    }
}

@Composable
private fun TileLabel(text: String, modifier: Modifier = Modifier, description: String? = null, onClick: (() -> Unit)? = null) {
    Text(
        text = text,
        modifier = modifier
            .padding(6.dp)
            .clip(CircleShape)
            .background(DreaminaTheme.colors.surfaceGlass)
            .then(if (onClick != null) Modifier.clickable(onClickLabel = description, onClick = onClick) else Modifier)
            .padding(horizontal = 8.dp, vertical = 4.dp),
        style = MaterialTheme.typography.labelSmall,
        color = Color.White,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
private fun TileButton(icon: ImageVector, description: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    Box(
        modifier = modifier
            .size(26.dp)
            .graphicsLayer { alpha = if (enabled) 1f else 0.4f }
            .clip(CircleShape)
            .background(DreaminaTheme.colors.surfaceGlass)
            .clickable(enabled = enabled, onClick = onClick)
            .semantics { contentDescription = description },
        contentAlignment = Alignment.Center,
    ) { Icon(icon, contentDescription = null, modifier = Modifier.size(14.dp), tint = Color.White) }
}

@Composable
private fun AddPill(label: String, enabled: Boolean, onClick: () -> Unit) {
    val colors = DreaminaTheme.colors
    StudioPillButton(
        label, onClick, enabled = enabled, icon = StudioIcons.Add, height = 36.dp, container = studioFill(), contentColor = colors.ink,
    )
}

@Composable
private fun ReferencePreviewVisual(
    item: UploadedReferenceItem,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    if (item.mediaType != "audio" && !item.localUriString.isNullOrBlank()) {
        AsyncImage(
            model = item.localUriString,
            contentDescription = item.name,
            modifier = modifier,
            contentScale = ContentScale.Crop,
        )
        return
    }
    Column(
        modifier = modifier.padding(12.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Icon(
            imageVector = when (item.mediaType) {
                "audio" -> StudioIcons.Audiotrack
                "video" -> StudioIcons.Movie
                else -> StudioIcons.Image
            },
            contentDescription = null,
            modifier = Modifier.size(20.dp),
            tint = colors.muted,
        )
        Spacer(modifier = Modifier.height(5.dp))
        Text(
            text = item.name,
            style = MaterialTheme.typography.labelSmall,
            color = colors.muted,
            textAlign = TextAlign.Center,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun UploadOverlayScrim(
    item: UploadedReferenceItem,
    onRetry: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    if (item.isUploading) {
        Box(modifier = Modifier.fillMaxSize().background(colors.scrimDark), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(
                progress = { item.uploadProgress.coerceIn(0.05f, 1f) },
                modifier = Modifier.size(28.dp).semantics { contentDescription = "正在上传" },
                strokeWidth = 2.dp,
                color = Color.White,
                trackColor = Color.White.copy(alpha = 0.25f),
            )
        }
    } else if (!item.error.isNullOrBlank()) {
        Column(
            modifier = Modifier.fillMaxSize().background(colors.dangerSoft).clickable(onClick = onRetry).padding(8.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Text("上传失败", style = MaterialTheme.typography.labelMedium, color = colors.dangerInk)
            Text("点击重试", style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium), color = colors.dangerInk)
        }
    }
}

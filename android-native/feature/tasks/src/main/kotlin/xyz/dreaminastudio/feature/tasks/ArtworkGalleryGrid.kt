package xyz.dreaminastudio.feature.tasks

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import java.util.Locale
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.ServerConfig

@Composable
fun ArtworkGalleryCard(
    run: AgentRun,
    contract: CreationContract,
    serverConfig: ServerConfig,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val aspectRatio = remember(run.id, run.ratio, run.width, run.height, run.mediaType, run.taskType) {
        TasksFormatters.parseCardAspectRatio(run)
    }
    val previewUrl = remember(run.id, run.previewUrl, run.finalVideoUrl, run.scenes, serverConfig) {
        TasksFormatters.resolvePreviewUrl(run, serverConfig)
    }
    val isVideo = remember(run.mediaType, run.taskType) { TasksFormatters.isVideoRun(run) }
    val mediaCount = remember(run.scenes, run.finalVideoUrl) { TasksFormatters.mediaCount(run) }
    val isFailed = run.status == "failed"
    val isCancelled = run.status == "cancelled"
    val title = TasksFormatters.runTitle(run)
    val tag = when {
        run.taskType == "video_finalize" -> "正片"
        run.taskType == "video_upscale" -> "超分"
        run.creationMode == "director" -> "AI 导演"
        else -> null
    }
    val imageRequest = remember(context, previewUrl) {
        previewUrl?.let { url -> ImageRequest.Builder(context).data(url).crossfade(false).build() }
    }
    val shape = MaterialTheme.shapes.medium
    Column(
        modifier = modifier.fillMaxWidth().tactilePress().clickable(
            interactionSource = remember { MutableInteractionSource() }, indication = null, onClickLabel = "打开作品", onClick = onClick,
        ),
    ) {
        Box(
            modifier = Modifier.fillMaxWidth()
                .aspectRatio(if (isFailed) 1f else aspectRatio)
                .clip(shape)
                .background(colors.surfaceSoft),
            contentAlignment = Alignment.Center,
        ) {
            if (isFailed) {
                Column(
                    modifier = Modifier.padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text("生成失败", style = MaterialTheme.typography.titleSmall, color = colors.dangerInk)
                    run.displayError?.let { message ->
                        Text(
                            text = message,
                            style = MaterialTheme.typography.labelMedium,
                            color = colors.muted,
                            textAlign = TextAlign.Center,
                            maxLines = 3,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            } else {
                if (imageRequest != null) {
                    SubcomposeAsyncImage(
                        model = imageRequest,
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                        loading = { DreaminaShimmerBox(modifier = Modifier.fillMaxSize(), shape = shape) },
                        error = { ArtworkFallbackTile(isVideo) },
                    )
                } else {
                    ArtworkFallbackTile(isVideo)
                }
                val corner = when {
                    isCancelled -> "已取消"
                    isVideo && run.duration > 0 -> String.format(Locale.US, "%d:%02d", run.duration / 60, run.duration % 60)
                    isVideo -> "视频"
                    mediaCount > 1 -> "$mediaCount 张"
                    else -> null
                }
                if (corner != null) {
                    Text(
                        text = corner,
                        modifier = Modifier.align(Alignment.BottomEnd).padding(8.dp)
                            .background(colors.scrimDark, CircleShape)
                            .padding(horizontal = 8.dp, vertical = 2.5.dp),
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = Color.White,
                        maxLines = 1,
                    )
                }
            }
        }
        Text(
            text = title,
            modifier = Modifier.padding(start = 2.dp, end = 2.dp, top = 8.dp),
            style = MaterialTheme.typography.bodyMedium,
            color = colors.ink,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = listOfNotNull(tag, TasksFormatters.modelBadgeLabel(contract, run), run.resolution.ifBlank { run.ratio })
                .filter { it.isNotBlank() }.joinToString(" · "),
            modifier = Modifier.padding(horizontal = 2.dp),
            style = MaterialTheme.typography.labelMedium,
            color = colors.muted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun ArtworkFallbackTile(isVideo: Boolean) {
    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Icon(
            imageVector = if (isVideo) StudioIcons.MovieCreation else StudioIcons.Collections,
            contentDescription = "暂无预览",
            modifier = Modifier.size(24.dp),
            tint = DreaminaTheme.colors.faint,
        )
    }
}

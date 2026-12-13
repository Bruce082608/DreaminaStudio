package xyz.dreaminastudio.feature.tasks

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.MovieCreation
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.ServerConfig
import java.util.Locale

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
        previewUrl?.let { url -> ImageRequest.Builder(context).data(url).crossfade(true).build() }
    }
    val shape = RoundedCornerShape(12.dp)
    Surface(
        onClick = onClick,
        modifier = modifier.fillMaxWidth().tactilePress(),
        color = Color.Transparent,
        shape = shape,
    ) {
        Column {
            Box(
                modifier = Modifier.fillMaxWidth()
                    .aspectRatio(if (isFailed) 1f else aspectRatio)
                    .clip(shape)
                    .background(if (isFailed) colors.dangerSoft else colors.surfaceSubtle),
                contentAlignment = Alignment.Center,
            ) {
                if (isFailed) {
                    Column(
                        modifier = Modifier.padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Icon(Icons.Outlined.ErrorOutline, contentDescription = null, tint = colors.dangerInk)
                        Text("生成失败", style = MaterialTheme.typography.labelLarge, color = colors.dangerInk)
                        if (!run.error.isNullOrBlank()) {
                            Text(
                                text = run.error.orEmpty(),
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.dangerInk,
                                textAlign = TextAlign.Center,
                                maxLines = 2,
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
                    if (isCancelled || isVideo || mediaCount > 1) {
                        Row(
                            modifier = Modifier.align(Alignment.BottomEnd).padding(6.dp)
                                .background(colors.scrimDark, RoundedCornerShape(6.dp))
                                .padding(horizontal = 6.dp, vertical = 3.dp),
                            horizontalArrangement = Arrangement.spacedBy(3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            if (!isCancelled) {
                                Icon(
                                    imageVector = if (isVideo) Icons.Rounded.PlayArrow else Icons.Outlined.Collections,
                                    contentDescription = if (isVideo) "视频" else null,
                                    modifier = Modifier.size(14.dp),
                                    tint = Color.White,
                                )
                            }
                            Text(
                                text = when {
                                    isCancelled -> "已取消"
                                    !isVideo -> "$mediaCount 张"
                                    run.duration > 0 -> String.format(Locale.US, "%02d:%02d", run.duration / 60, run.duration % 60)
                                    else -> "视频"
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = Color.White,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }
            }
            Text(
                text = title,
                modifier = Modifier.padding(start = 2.dp, end = 2.dp, top = 7.dp),
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Medium,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = listOfNotNull(tag, TasksFormatters.modelBadgeLabel(contract, run), run.resolution.ifBlank { run.ratio })
                    .filter { it.isNotBlank() }.joinToString(" · "),
                modifier = Modifier.padding(start = 2.dp, end = 2.dp, top = 2.dp, bottom = 4.dp),
                style = MaterialTheme.typography.labelSmall,
                color = colors.muted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun ArtworkFallbackTile(isVideo: Boolean) {
    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Icon(
            imageVector = if (isVideo) Icons.Outlined.MovieCreation else Icons.Outlined.Collections,
            contentDescription = "暂无预览",
            modifier = Modifier.size(28.dp),
            tint = DreaminaTheme.colors.muted,
        )
    }
}

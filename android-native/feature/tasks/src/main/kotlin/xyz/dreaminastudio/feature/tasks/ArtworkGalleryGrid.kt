package xyz.dreaminastudio.feature.tasks

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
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
    val isDirector = run.creationMode == "director"
    val followUpTag = when {
        run.taskType == "video_finalize" -> "正片"
        run.taskType == "video_upscale" -> "超分"
        else -> null
    }

    val imageRequest = remember(context, previewUrl) {
        previewUrl?.let { url ->
            ImageRequest.Builder(context)
                .data(url)
                .crossfade(true)
                .build()
        }
    }

    val cardShape = RoundedCornerShape(18.dp)

    Surface(
        onClick = onClick,
        modifier = modifier
            .fillMaxWidth()
            .tactilePress(),
        shape = cardShape,
        color = colors.surfaceSubtle,
        shadowElevation = if (colors.isDark) 4.dp else 2.dp,
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(aspectRatio)
                .clip(cardShape)
                .background(colors.surfaceSubtle),
        ) {
            if (isFailed) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(10.dp),
                    verticalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.ErrorOutline,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                            tint = colors.danger.copy(alpha = 0.80f),
                        )
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            if (isDirector) {
                                OverlayPill(
                                    text = "AI 导演",
                                    containerColor = colors.surfaceSoft,
                                    textColor = colors.warmInk,
                                    borderColor = colors.line,
                                )
                            }
                            OverlayPill(
                                text = "失败",
                                containerColor = colors.surfaceSoft,
                                textColor = colors.danger,
                                borderColor = colors.dangerLine.copy(alpha = 0.55f),
                            )
                        }
                    }

                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth()
                            .padding(vertical = 4.dp),
                        contentAlignment = Alignment.CenterStart,
                    ) {
                        Text(
                            text = run.error?.trim()?.takeIf { it.isNotEmpty() } ?: "生成失败，点击查看详情",
                            style = MaterialTheme.typography.labelSmall.copy(lineHeight = 15.sp),
                            color = colors.muted,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }

                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            text = TasksFormatters.runTitle(run),
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = colors.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = TasksFormatters.modelBadgeLabel(contract, run),
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.muted,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f, fill = false),
                            )
                            val metaRight = run.resolution.ifBlank { run.ratio }
                            if (metaRight.isNotBlank()) {
                                Spacer(modifier = Modifier.width(6.dp))
                                Text(
                                    text = metaRight,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = colors.faint,
                                    maxLines = 1,
                                )
                            }
                        }
                    }
                }

                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .border(
                            width = 0.8.dp,
                            color = colors.line,
                            shape = cardShape,
                        ),
                )
            } else {
                if (imageRequest != null) {
                    SubcomposeAsyncImage(
                        model = imageRequest,
                        contentDescription = TasksFormatters.runTitle(run),
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                        loading = {
                            DreaminaShimmerBox(
                                modifier = Modifier.fillMaxSize(),
                                shape = RoundedCornerShape(0.dp),
                            )
                        },
                        error = {
                            ArtworkFallbackTile(isFailed = false, isVideo = isVideo, errorText = run.error)
                        },
                        success = { state ->
                            Image(
                                painter = state.painter,
                                contentDescription = TasksFormatters.runTitle(run),
                                contentScale = ContentScale.Crop,
                                modifier = Modifier.fillMaxSize(),
                            )
                        },
                    )
                } else {
                    ArtworkFallbackTile(
                        isFailed = false,
                        isVideo = isVideo,
                        errorText = run.error,
                    )
                }

                // Floating mini frosted glass pills at top-right
                Row(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(8.dp),
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    when {
                        followUpTag != null -> {
                            OverlayPill(
                                text = followUpTag,
                                containerColor = Color(0xBD4F56D3),
                                textColor = Color.White,
                            )
                        }
                        isDirector -> {
                            OverlayPill(
                                text = "AI 导演",
                                containerColor = Color(0x9E141418),
                                textColor = Color(0xFFFFE0A7),
                            )
                        }
                    }

                    when {
                        isCancelled -> {
                            OverlayPill(
                                text = "已取消",
                                containerColor = Color(0x8F141418),
                                textColor = Color.White.copy(alpha = 0.90f),
                            )
                        }
                        isVideo -> {
                            val label = if (run.duration > 0) {
                                formatDurationPill(run.duration)
                            } else {
                                "视频"
                            }
                            OverlayPill(
                                text = label,
                                containerColor = Color(0x8F141418),
                                textColor = Color.White,
                                icon = {
                                    Icon(
                                        imageVector = Icons.Rounded.PlayArrow,
                                        contentDescription = null,
                                        modifier = Modifier.size(12.dp),
                                        tint = Color.White,
                                    )
                                },
                            )
                        }
                        mediaCount > 1 -> {
                            OverlayPill(
                                text = "$mediaCount 张",
                                containerColor = Color(0x8F141418),
                                textColor = Color.White,
                                icon = {
                                    Icon(
                                        imageVector = Icons.Outlined.Collections,
                                        contentDescription = null,
                                        modifier = Modifier.size(11.dp),
                                        tint = Color.White,
                                    )
                                },
                            )
                        }
                    }
                }

                // Smooth bottom dark scrim with crisp 1-line white prompt title + model name
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .align(Alignment.BottomCenter)
                        .background(
                            Brush.verticalGradient(
                                0.0f to Color.Transparent,
                                0.42f to Color(0x7309090B),
                                1.0f to Color(0xD409090B),
                            ),
                        )
                        .padding(horizontal = 10.dp, vertical = 9.dp),
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            text = TasksFormatters.runTitle(run),
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = Color.White,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = TasksFormatters.modelBadgeLabel(contract, run),
                                style = MaterialTheme.typography.labelSmall,
                                color = Color.White.copy(alpha = 0.80f),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f, fill = false),
                            )

                            val metaRight = run.resolution.ifBlank { run.ratio }
                            if (metaRight.isNotBlank()) {
                                Spacer(modifier = Modifier.width(6.dp))
                                Text(
                                    text = metaRight,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = Color.White.copy(alpha = 0.64f),
                                    maxLines = 1,
                                )
                            }
                        }
                    }
                }

                // Ultra-thin 0.6.dp specular inner highlight
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .border(
                            width = 0.6.dp,
                            brush = Brush.verticalGradient(
                                colors = listOf(
                                    colors.glassHighlight,
                                    Color.White.copy(alpha = 0.16f),
                                ),
                            ),
                            shape = cardShape,
                        ),
                )
            }
        }
    }
}

private fun formatDurationPill(seconds: Int): String {
    val safe = seconds.coerceAtLeast(0)
    val mins = safe / 60
    val secs = safe % 60
    return String.format(Locale.US, "%02d:%02d", mins, secs)
}

@Composable
private fun OverlayPill(
    text: String,
    containerColor: Color,
    textColor: Color,
    borderColor: Color = Color.White.copy(alpha = 0.18f),
    icon: (@Composable () -> Unit)? = null,
) {
    Surface(
        shape = CircleShape,
        color = containerColor,
        border = BorderStroke(0.5.dp, borderColor),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            if (icon != null) icon()
            Text(
                text = text,
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                color = textColor,
                maxLines = 1,
            )
        }
    }
}

@Composable
private fun ArtworkFallbackTile(
    isFailed: Boolean,
    isVideo: Boolean,
    errorText: String?,
) {
    val colors = DreaminaTheme.colors
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(if (isFailed) colors.dangerSoft else colors.surfaceSubtle)
            .padding(14.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Icon(
                imageVector = when {
                    isFailed -> Icons.Outlined.ErrorOutline
                    isVideo -> Icons.Outlined.MovieCreation
                    else -> Icons.Outlined.Collections
                },
                contentDescription = null,
                modifier = Modifier.size(28.dp),
                tint = if (isFailed) colors.dangerInk else colors.faint,
            )
            if (isFailed && !errorText.isNullOrBlank()) {
                Spacer(modifier = Modifier.height(6.dp))
                Text(
                    text = errorText,
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.dangerInk,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

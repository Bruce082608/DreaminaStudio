package xyz.dreaminastudio.feature.tasks

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Autorenew
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import kotlin.math.roundToInt

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun InFlightTaskCard(
    run: AgentRun,
    contract: CreationContract,
    nowEpochMs: Long,
    onCancel: () -> Unit,
    onToggleAutoRetry: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val liveProgress = CreationEngine.computeLiveProgress(run, nowEpochMs = nowEpochMs)
    val percentInt = liveProgress.roundToInt().coerceIn(0, 99)
    val stageLabel = TasksFormatters.stageLabel(run)
    val queueText = TasksFormatters.queuePositionText(run)

    val infiniteTransition = rememberInfiniteTransition(label = "inFlightPulse")
    val pulseScale by infiniteTransition.animateFloat(
        initialValue = 0.85f,
        targetValue = 1.45f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1000, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "pulseScale",
    )
    val pulseAlpha by infiniteTransition.animateFloat(
        initialValue = 0.65f,
        targetValue = 0.15f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1000, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "pulseAlpha",
    )

    val cardShape = RoundedCornerShape(20.dp)
    DreaminaGlassCard(
        modifier = modifier
            .fillMaxWidth()
            .shadow(
                elevation = if (colors.isDark) 10.dp else 6.dp,
                shape = cardShape,
                ambientColor = Color.Black.copy(alpha = if (colors.isDark) 0.35f else 0.08f),
                spotColor = colors.brand.copy(alpha = 0.22f),
                clip = false,
            )
            .border(
                width = 1.dp,
                brush = Brush.linearGradient(
                    colors = listOf(
                        colors.glassHighlight,
                        colors.brand.copy(alpha = 0.45f),
                        colors.brandLine,
                    ),
                ),
                shape = cardShape,
            ),
        shape = cardShape,
        containerColor = colors.glassSurfaceStrong,
        contentPadding = PaddingValues(16.dp),
    ) {
        // Top status + queue + tabular percent
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.weight(1f),
            ) {
                Box(
                    modifier = Modifier.size(16.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Box(
                        modifier = Modifier
                            .size(12.dp)
                            .graphicsLayer {
                                scaleX = pulseScale
                                scaleY = pulseScale
                                alpha = pulseAlpha
                            }
                            .clip(CircleShape)
                            .background(colors.brand),
                    )
                    Box(
                        modifier = Modifier
                            .size(7.dp)
                            .clip(CircleShape)
                            .background(colors.brand),
                    )
                }

                DreaminaShimmerText(
                    text = if (run.retryPending) "自动重试排队中" else stageLabel,
                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                    baseColor = colors.brandInk,
                    highlightColor = if (colors.isDark) {
                        Color.White.copy(alpha = 0.9f)
                    } else {
                        colors.brand.copy(alpha = 0.42f)
                    },
                    active = true,
                )

                if (queueText != null) {
                    DreaminaStatusBadge(
                        text = queueText,
                        tone = BadgeTone.Warm,
                    )
                }
            }

            Text(
                text = "$percentInt%",
                style = MaterialTheme.typography.titleSmall.copy(
                    fontWeight = FontWeight.SemiBold,
                    fontFeatureSettings = "tnum",
                ),
                color = colors.brandInk,
            )
        }

        Spacer(modifier = Modifier.height(10.dp))

        Text(
            text = TasksFormatters.runTitle(run),
            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
            color = colors.ink,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )

        Spacer(modifier = Modifier.height(8.dp))

        // Meta tags row
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            MetaChip(text = TasksFormatters.modelBadgeLabel(contract, run))
            if (run.ratio.isNotBlank()) {
                MetaChip(text = run.ratio)
            }
            if (run.resolution.isNotBlank()) {
                MetaChip(text = run.resolution)
            }
            if (run.duration > 0 && TasksFormatters.isVideoRun(run)) {
                MetaChip(text = "${run.duration}s")
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        DreaminaLiveProgressBar(
            progress = (liveProgress / 100f).coerceIn(0.03f, 0.99f),
            active = true,
            height = 7.dp,
        )

        Spacer(modifier = Modifier.height(12.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val autoRetry = run.autoRetry
            if (autoRetry != null && (autoRetry.canStart || autoRetry.enabled)) {
                val enabled = autoRetry.enabled
                Surface(
                    onClick = { onToggleAutoRetry(!enabled) },
                    modifier = Modifier.tactilePress(),
                    shape = CircleShape,
                    color = if (enabled) colors.brandSoft else colors.surfaceSubtle,
                    border = BorderStroke(1.dp, if (enabled) colors.brandLine else colors.line),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Autorenew,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                            tint = if (enabled) colors.brandInk else colors.muted,
                        )
                        Text(
                            text = if (enabled) {
                                if (autoRetry.attempts > 0) "自动重试中 (${autoRetry.attempts})" else "自动重试已开启"
                            } else {
                                "开启自动重试"
                            },
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontWeight = if (enabled) FontWeight.SemiBold else FontWeight.Medium,
                            ),
                            color = if (enabled) colors.brandInk else colors.muted,
                        )
                    }
                }
            } else {
                Text(
                    text = TasksFormatters.formatRelativeTime(run.createdAt),
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.faint,
                )
            }

            Surface(
                onClick = onCancel,
                modifier = Modifier.tactilePress(),
                shape = CircleShape,
                color = colors.dangerSoft,
                border = BorderStroke(1.dp, colors.dangerLine),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 11.dp, vertical = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Close,
                        contentDescription = null,
                        modifier = Modifier.size(14.dp),
                        tint = colors.dangerInk,
                    )
                    Text(
                        text = "取消任务",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.dangerInk,
                    )
                }
            }
        }
    }
}

@Composable
private fun MetaChip(text: String) {
    val colors = DreaminaTheme.colors
    Surface(
        shape = RoundedCornerShape(6.dp),
        color = colors.surfaceSubtle,
        border = BorderStroke(0.5.dp, colors.line),
    ) {
        Text(
            text = text,
            modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.dp),
            style = MaterialTheme.typography.labelSmall,
            color = colors.muted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

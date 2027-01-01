package xyz.dreaminastudio.feature.tasks

import androidx.compose.animation.core.animateIntAsState
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlin.math.roundToInt
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.studioFill
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine

/** A running task: what it is, how far it is, and a way to stop it. */
@Composable
fun InFlightTaskCard(
    run: AgentRun,
    contract: CreationContract,
    nowEpochMs: Long,
    onCancel: () -> Unit,
    onManageRetry: () -> Unit,
    modifier: Modifier = Modifier,
    shape: Shape = MaterialTheme.shapes.medium,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.motion
    val liveProgress = CreationEngine.computeLiveProgress(run, nowEpochMs = nowEpochMs)
    val percentInt by animateIntAsState(liveProgress.roundToInt().coerceIn(0, 99), motion.page(), label = "percent")
    val stageLabel = if (run.retryPending) "自动重试排队中" else TasksFormatters.stageLabel(run)
    val meta = listOfNotNull(
        TasksFormatters.modelBadgeLabel(contract, run),
        run.ratio,
        run.resolution,
        if (run.duration > 0 && TasksFormatters.isVideoRun(run)) "${run.duration}s" else null,
        TasksFormatters.formatRelativeTime(run.createdAt),
    ).filter { it.isNotBlank() }.joinToString(" · ")
    val retries = run.autoRetryRootId != null || run.autoRetry?.enabled == true ||
        run.idempotencyKey?.startsWith("studio-plan:") == true

    Surface(modifier = modifier.fillMaxWidth(), shape = shape, color = studioFill()) {
        Column(Modifier.padding(start = 14.dp, top = 12.dp, end = 14.dp, bottom = 5.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(
                    text = TasksFormatters.runTitle(run),
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyLarge,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = "$percentInt%",
                    style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"),
                    color = colors.muted,
                )
            }
            Text(
                text = listOfNotNull(stageLabel, TasksFormatters.queuePositionText(run)).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.height(10.dp))
            DreaminaLiveProgressBar(
                progress = (liveProgress / 100f).coerceIn(0.03f, 0.99f),
                active = motion.on,
                height = 3.dp,
                trackColor = colors.line,
            )
            Row(modifier = Modifier.fillMaxWidth().heightIn(min = 40.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = meta,
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (retries) CardAction("自动重试", onManageRetry)
                CardAction("取消", onCancel, Modifier.offset(x = 10.dp))
            }
        }
    }
}

@Composable
private fun CardAction(text: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Text(
        text = text,
        modifier = modifier.clip(CircleShape).clickable(onClick = onClick).padding(horizontal = 10.dp, vertical = 9.dp),
        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Medium),
        color = DreaminaTheme.colors.ink,
        maxLines = 1,
    )
}

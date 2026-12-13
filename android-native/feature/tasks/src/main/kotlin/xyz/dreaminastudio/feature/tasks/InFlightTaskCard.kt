package xyz.dreaminastudio.feature.tasks

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import kotlin.math.roundToInt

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
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val liveProgress = CreationEngine.computeLiveProgress(run, nowEpochMs = nowEpochMs)
    val percentInt = liveProgress.roundToInt().coerceIn(0, 99)
    val stageLabel = if (run.retryPending) "自动重试排队中" else TasksFormatters.stageLabel(run)
    val queueText = TasksFormatters.queuePositionText(run)
    val meta = listOfNotNull(
        TasksFormatters.modelBadgeLabel(contract, run),
        run.ratio,
        run.resolution,
        if (run.duration > 0 && TasksFormatters.isVideoRun(run)) "${run.duration}s" else null,
    ).filter { it.isNotBlank() }.joinToString(" · ")

    Surface(modifier = modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = colors.surface) {
        Column(Modifier.padding(start = 14.dp, top = 12.dp, end = 14.dp, bottom = 2.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = listOfNotNull(stageLabel, queueText).joinToString(" · "),
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.labelLarge,
                    color = colors.brandInk,
                )
                val percentStyle = MaterialTheme.typography.titleSmall.copy(fontFeatureSettings = "tnum")
                if (motion) {
                    AnimatedContent(
                        targetState = percentInt,
                        contentAlignment = Alignment.CenterEnd,
                        transitionSpec = {
                            val direction = if (targetState > initialState) 1 else -1
                            (slideInVertically(tween(200)) { direction * it / 2 } + fadeIn(tween(180))) togetherWith
                                (slideOutVertically(tween(150)) { -direction * it / 2 } + fadeOut(tween(130)))
                        },
                        label = "taskProgress",
                    ) { value -> Text("$value%", style = percentStyle, color = colors.brandInk) }
                } else {
                    Text("$percentInt%", style = percentStyle, color = colors.brandInk)
                }
            }
            Spacer(Modifier.height(8.dp))
            DreaminaLiveProgressBar(
                progress = (liveProgress / 100f).coerceIn(0.03f, 0.99f),
                active = motion,
                height = 5.dp,
            )
            Spacer(Modifier.height(10.dp))
            Text(
                text = TasksFormatters.runTitle(run),
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Medium,
                color = colors.ink,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            Text(text = meta, style = MaterialTheme.typography.labelMedium, color = colors.muted)
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                val retry = run.autoRetry
                if (retry != null && (retry.canStart || retry.enabled)) {
                    Row(
                        modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                            .toggleable(value = retry.enabled, role = Role.Checkbox, onValueChange = onToggleAutoRetry),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Checkbox(checked = retry.enabled, onCheckedChange = null)
                        Text(
                            text = if (retry.enabled && retry.attempts > 0) "自动重试 (${retry.attempts})" else "自动重试",
                            style = MaterialTheme.typography.labelMedium,
                            color = if (retry.enabled) colors.brandInk else colors.muted,
                        )
                    }
                } else {
                    Text(
                        text = TasksFormatters.formatRelativeTime(run.createdAt),
                        modifier = Modifier.weight(1f),
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }
                TextButton(onClick = onCancel) {
                    Text("取消任务", style = MaterialTheme.typography.labelMedium, color = colors.dangerInk)
                }
            }
        }
    }
}

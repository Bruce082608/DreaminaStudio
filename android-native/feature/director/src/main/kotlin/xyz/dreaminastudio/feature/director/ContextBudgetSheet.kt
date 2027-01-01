package xyz.dreaminastudio.feature.director

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.util.Locale
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.model.DirectorContextUsage
import xyz.dreaminastudio.core.model.StudioContextEstimator

/** How much of the model's memory the open conversation uses. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ContextBudgetSheet(
    contextUsage: DirectorContextUsage?,
    draftInput: String,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val usage = remember(contextUsage, draftInput) {
        StudioContextEstimator.computeComposerContext(contextUsage, draftInput)
    }
    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "上下文占用") {
        if (usage == null) {
            StudioGroup { row("还没有统计", subtitle = "发出第一条消息后，这里会显示这个对话用了多少上下文。") }
            return@DreaminaBottomSheet
        }
        val percent = usage.percent.coerceIn(0.0, 100.0)
        StudioGroup {
            item {
                Column(
                    Modifier.fillMaxWidth().padding(start = 12.6.dp, end = 15.dp, top = 14.dp, bottom = 16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Row(verticalAlignment = Alignment.Bottom) {
                        Text(
                            "${String.format(Locale.US, "%.1f", percent)}%",
                            modifier = Modifier.weight(1f),
                            style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.SemiBold, fontFeatureSettings = "tnum"),
                            color = if (percent >= 90.0) colors.warmInk else colors.ink,
                        )
                        Text(
                            "${StudioContextEstimator.formatCompactTokens(usage.used)} / ${StudioContextEstimator.formatCompactTokens(usage.max)}",
                            style = MaterialTheme.typography.bodySmall, color = colors.muted,
                        )
                    }
                    DreaminaLiveProgressBar(progress = (percent / 100.0).toFloat(), active = false)
                }
            }
            row("模型窗口上限", value = "${StudioContextEstimator.formatCompactTokens(usage.window)} tokens")
            row("预留给回复", value = "${StudioContextEstimator.formatCompactTokens(usage.reserved)} tokens")
            row("省略的较早轮次", value = if (usage.omittedTurns > 0) "${usage.omittedTurns} 轮" else "没有")
            row("统计方式", value = if (usage.calibrated) "已校准（${usage.samples} 次）" else "本地估算")
        }
        Text(
            text = if (usage.omittedTurns > 0) {
                "较早的 ${usage.omittedTurns} 轮不再发给模型，完整记录仍保存在这个对话里。"
            } else {
                "数字包含正在输入的草稿。预留部分用来保证回复能写完整。"
            },
            modifier = Modifier.padding(start = 13.dp, end = 13.dp, top = 10.dp),
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
        )
    }
}

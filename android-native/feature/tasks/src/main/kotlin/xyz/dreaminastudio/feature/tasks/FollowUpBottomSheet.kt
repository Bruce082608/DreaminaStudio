package xyz.dreaminastudio.feature.tasks

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import java.util.Locale
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FollowUpBottomSheet(
    sheetState: FollowUpSheetState,
    contract: CreationContract,
    creditBalance: Int,
    onUpdateUpscaleOption: (resolution: String, mode: String) -> Unit,
    onSubmit: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val isFinalize = sheetState.kind == FollowUpKind.FINALIZE
    val run = sheetState.run
    val finalResolution = contract.novel.finalizeResolution.ifBlank { "1080p" }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = if (isFinalize) "转为 $finalResolution 正片" else "视频超分",
    ) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())) {
            StudioGroup {
                row(
                    TasksFormatters.runTitle(run),
                    subtitle = listOfNotNull(
                        if (run.duration > 0) "${run.duration} 秒" else null,
                        if (run.resolution.isNotBlank()) "原画质 ${run.resolution}" else null,
                    ).joinToString(" · ").ifBlank { null },
                )
            }
            if (isFinalize) {
                val model = CreationEngine.modelDisplayName(contract, "text2video", contract.novel.finalModelFor(run.jimengModel))
                SheetNote("使用 $model 重新生成高清正片，保持原来的构图与动作。")
                Spacer(Modifier.height(18.dp))
            } else {
                Spacer(Modifier.height(18.dp))
                if (sheetState.availableModes.isNotEmpty()) {
                    StudioGroup {
                        sheetState.availableModes.forEach { mode ->
                            row(
                                CreationEngine.videoUpscaleModeLabels[mode] ?: mode,
                                selected = sheetState.selectedMode == mode,
                                enabled = !sheetState.isSubmitting,
                            ) { onUpdateUpscaleOption(sheetState.selectedResolution, mode) }
                        }
                    }
                    Spacer(Modifier.height(18.dp))
                }
                when {
                    sheetState.availableResolutions.isEmpty() -> {
                        SheetNote("当前版本没有更高的清晰度，请换一个超分版本。")
                        Spacer(Modifier.height(18.dp))
                    }
                    else -> {
                        StudioGroup {
                            sheetState.availableResolutions.forEach { resolution ->
                                row(
                                    resolution.uppercase(Locale.US),
                                    selected = sheetState.selectedResolution == resolution,
                                    enabled = !sheetState.isSubmitting,
                                ) { onUpdateUpscaleOption(resolution, sheetState.selectedMode) }
                            }
                        }
                        Spacer(Modifier.height(18.dp))
                    }
                }
            }

            StudioGroup {
                row(
                    "预计消耗",
                    subtitle = "余额 $creditBalance 积分",
                    trailing = {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (sheetState.isQuoting) {
                                CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 1.8.dp, color = colors.muted)
                            }
                            if (!sheetState.isQuoting || sheetState.quoteCredits != null) {
                                Text(
                                    text = sheetState.quoteCredits?.let { "$it 积分" } ?: "--",
                                    style = MaterialTheme.typography.bodyLarge.copy(fontFeatureSettings = "tnum"),
                                    color = colors.ink,
                                )
                            }
                        }
                    },
                )
            }
            if (!sheetState.quoteError.isNullOrBlank()) SheetNote(sheetState.quoteError)
            if (!sheetState.submitError.isNullOrBlank()) {
                Spacer(Modifier.height(12.dp))
                StudioNote(sheetState.submitError, tone = BadgeTone.Danger)
            }

            Spacer(Modifier.height(22.dp))
            DreaminaPrimaryButton(
                text = "提交",
                onClick = onSubmit,
                enabled = !sheetState.isSubmitting && (isFinalize || sheetState.selectedResolution.isNotBlank()),
                loading = sheetState.isSubmitting,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

@Composable
private fun SheetNote(text: String) {
    Text(
        text, modifier = Modifier.padding(start = 13.dp, end = 13.dp, top = 9.dp),
        style = MaterialTheme.typography.bodySmall, color = DreaminaTheme.colors.muted,
    )
}

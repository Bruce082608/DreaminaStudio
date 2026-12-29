package xyz.dreaminastudio.feature.tasks

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoFixHigh
import androidx.compose.material.icons.outlined.Hd
import androidx.compose.material.icons.rounded.Toll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import java.util.Locale

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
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
    val title = if (isFinalize) {
        "样片转正片 (${contract.novel.finalizeResolution.ifBlank { "1080p" }})"
    } else {
        "视频超分"
    }
    val subtitle = buildString {
        append(TasksFormatters.runTitle(run))
        if (run.duration > 0) append(" · ${run.duration}s")
        if (run.resolution.isNotBlank()) append(" · 原画质 ${run.resolution}")
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = title,
        subtitle = subtitle,
    ) {
        if (isFinalize) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                color = colors.brandSoft,
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Row(
                    modifier = Modifier.padding(14.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        imageVector = Icons.Outlined.AutoFixHigh,
                        contentDescription = null,
                        tint = colors.brandInk,
                        modifier = Modifier.size(20.dp),
                    )
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "升级至 ${contract.novel.finalizeResolution.ifBlank { "1080p" }} 精修正片",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.brandInk,
                        )
                        Spacer(modifier = Modifier.height(2.dp))
                        Text(
                            text = "使用 ${CreationEngine.modelDisplayName(contract, "text2video", contract.novel.finalModelFor(run.jimengModel))} 保持原分镜构图与动态细节重绘成高清正片。",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                    }
                }
            }
        } else {
            // Mode pills
            if (sheetState.availableModes.isNotEmpty()) {
                Text(
                    text = "超分版本",
                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.ink,
                )
                Spacer(modifier = Modifier.height(8.dp))
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    sheetState.availableModes.forEach { mode ->
                        val label = CreationEngine.videoUpscaleModeLabels[mode] ?: mode
                        DreaminaSelectablePill(
                            enabled = !sheetState.isSubmitting,
                            selected = sheetState.selectedMode == mode,
                            label = label,
                            onClick = {
                                onUpdateUpscaleOption(sheetState.selectedResolution, mode)
                            },
                        )
                    }
                }
                Spacer(modifier = Modifier.height(16.dp))
            }

            // Target resolution pills
            Text(
                text = "目标清晰度",
                style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                color = colors.ink,
            )
            Spacer(modifier = Modifier.height(8.dp))
            if (sheetState.availableResolutions.isEmpty()) {
                Text(
                    text = "当前模式暂无更高清晰度可选，请切换超分版本。",
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
            } else {
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    sheetState.availableResolutions.forEach { res ->
                        DreaminaSelectablePill(
                            enabled = !sheetState.isSubmitting,
                            selected = sheetState.selectedResolution == res,
                            label = res.uppercase(Locale.US),
                            leadingContent = {
                                Icon(
                                    imageVector = Icons.Outlined.Hd,
                                    contentDescription = null,
                                    modifier = Modifier.size(14.dp),
                                )
                            },
                            onClick = {
                                onUpdateUpscaleOption(res, sheetState.selectedMode)
                            },
                        )
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(16.dp))

        // Live credit quote card
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(14.dp),
            color = colors.goldSoft,
            border = BorderStroke(1.dp, colors.warmLine),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 14.dp, vertical = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Toll,
                        contentDescription = null,
                        tint = colors.goldWarm,
                        modifier = Modifier.size(18.dp),
                    )
                    Column {
                        Text(
                            text = "预计消耗积分",
                            style = MaterialTheme.typography.labelMedium,
                            color = colors.warmInk,
                        )
                        Text(
                            text = "当前余额 $creditBalance 积分",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
                }

                if (sheetState.isQuoting && sheetState.quoteCredits == null) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(18.dp),
                        strokeWidth = 2.dp,
                        color = colors.goldWarm,
                    )
                } else {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        if (sheetState.isQuoting) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(14.dp),
                                strokeWidth = 2.dp,
                                color = colors.goldWarm,
                            )
                        }
                        Text(
                            text = sheetState.quoteCredits?.let { "$it 积分" } ?: "--",
                            style = MaterialTheme.typography.titleMedium.copy(
                                fontWeight = FontWeight.SemiBold,
                                fontFeatureSettings = "tnum",
                            ),
                            color = colors.warmInk,
                        )
                    }
                }
            }
        }

        if (!sheetState.quoteError.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = sheetState.quoteError,
                style = MaterialTheme.typography.labelSmall,
                color = colors.muted,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }

        if (!sheetState.submitError.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(10.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.dangerSoft,
                border = BorderStroke(1.dp, colors.dangerLine),
            ) {
                Text(
                    text = sheetState.submitError,
                    modifier = Modifier.padding(10.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.dangerInk,
                )
            }
        }

        Spacer(modifier = Modifier.height(18.dp))

        val canSubmit = !sheetState.isSubmitting &&
            (isFinalize || sheetState.selectedResolution.isNotBlank())

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            DreaminaSecondaryButton(
                text = "取消",
                onClick = onDismiss,
                enabled = !sheetState.isSubmitting,
                modifier = Modifier.weight(1f),
            )
            DreaminaPrimaryButton(
                text = "确认提交",
                onClick = onSubmit,
                enabled = canSubmit,
                loading = sheetState.isSubmitting,
                modifier = Modifier.weight(1.4f),
            )
        }
    }
}

package xyz.dreaminastudio.feature.create

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaProviderIcon
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.ModelAvailabilityResponse

internal fun resolveProviderIconKey(providerKey: String): String = when (providerKey.trim().lowercase()) {
    "novel" -> "jimeng"
    else -> providerKey
}

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
fun ModelChannelPickerSheet(
    contract: CreationContract,
    availability: ModelAvailabilityResponse?,
    taskType: String,
    selectedModel: String,
    isAdmin: Boolean,
    onSelectModel: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val visibleModels = remember(contract, taskType, isAdmin) {
        CreationEngine.getTaskModels(contract, taskType)
            .filter { CreationEngine.isModelVisibleTo(contract, it, isAdmin) }
    }

    val groupedByProvider = remember(visibleModels, contract) {
        visibleModels.groupBy { CreationEngine.modelProvider(contract, it) }
    }

    val visibleProviderGroups = remember(groupedByProvider, isAdmin) {
        CreationEngine.modelProviderGroups.filter { group ->
            (group.key != "comfyui" || isAdmin) && !groupedByProvider[group.key].isNullOrEmpty()
        }
    }

    val initialProviderKey = remember(selectedModel, contract, visibleProviderGroups) {
        val current = CreationEngine.modelProvider(contract, selectedModel)
        if (visibleProviderGroups.any { it.key == current }) {
            current
        } else {
            visibleProviderGroups.firstOrNull()?.key ?: "jimeng"
        }
    }

    var activeProviderKey by remember(initialProviderKey) { mutableStateOf(initialProviderKey) }
    val activeProviderGroup = visibleProviderGroups.firstOrNull { it.key == activeProviderKey }
        ?: visibleProviderGroups.firstOrNull()
    val providerModels = groupedByProvider[activeProviderGroup?.key].orEmpty()

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "选择生成通道与模型",
        subtitle = "不同通道支持的参数规格与计价方式有所差异",
    ) {
        if (visibleProviderGroups.size > 1) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                visibleProviderGroups.forEach { group ->
                    val count = groupedByProvider[group.key]?.size ?: 0
                    DreaminaSelectablePill(
                        selected = activeProviderGroup?.key == group.key,
                        label = "${group.label} ($count)",
                        leadingContent = {
                            DreaminaProviderIcon(
                                provider = resolveProviderIconKey(group.key),
                                size = 16.dp,
                            )
                        },
                        onClick = { activeProviderKey = group.key },
                    )
                }
            }
            Spacer(modifier = Modifier.height(10.dp))
        }

        if (activeProviderGroup != null) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                color = colors.glassSurface,
                border = BorderStroke(
                    width = 1.dp,
                    brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
                ),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    DreaminaProviderIcon(
                        provider = resolveProviderIconKey(activeProviderGroup.key),
                        size = 18.dp,
                    )
                    Text(
                        text = activeProviderGroup.description,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
            }
            Spacer(modifier = Modifier.height(12.dp))
        }

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 380.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            providerModels.forEach { modelId ->
                val isSelected = modelId == selectedModel
                val isAvailable = CreationEngine.isModelAvailable(taskType, modelId, availability)
                val lockMessage = CreationEngine.modelLockMessage(taskType, modelId, availability)
                val displayName = CreationEngine.modelDisplayName(contract, taskType, modelId)
                val resolutions = CreationEngine.getTaskResolutions(contract, taskType, modelId)
                val durationRange = CreationEngine.getTaskDurationRange(contract, taskType, modelId)
                val hint = modelQualityHint(modelId)
                val cardProviderKey = activeProviderGroup?.key
                    ?: CreationEngine.modelProvider(contract, modelId)

                Surface(
                    onClick = {
                        if (isAvailable) {
                            onSelectModel(modelId)
                            onDismiss()
                        }
                    },
                    enabled = isAvailable,
                    modifier = Modifier
                        .fillMaxWidth()
                        .tactilePress(enabled = isAvailable),
                    shape = RoundedCornerShape(18.dp),
                    color = when {
                        !isAvailable -> colors.surfaceSubtle.copy(alpha = 0.7f)
                        isSelected -> colors.brandSoft
                        else -> colors.glassSurface
                    },
                    border = BorderStroke(
                        width = if (isSelected) 1.5.dp else 1.dp,
                        color = when {
                            !isAvailable -> colors.lineSoft
                            isSelected -> colors.brand
                            else -> colors.glassBorder
                        },
                    ),
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 14.dp, vertical = 12.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Row(
                                modifier = Modifier.weight(1f),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                Surface(
                                    modifier = Modifier.size(36.dp),
                                    shape = RoundedCornerShape(11.dp),
                                    color = when {
                                        !isAvailable -> colors.surfaceSubtle
                                        isSelected -> colors.surfaceElevated
                                        else -> colors.surfaceSoft
                                    },
                                    border = BorderStroke(
                                        0.75.dp,
                                        if (isSelected) colors.brandLine else colors.lineSoft,
                                    ),
                                ) {
                                    Box(contentAlignment = Alignment.Center) {
                                        DreaminaProviderIcon(
                                            provider = resolveProviderIconKey(cardProviderKey),
                                            size = 20.dp,
                                        )
                                    }
                                }

                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = displayName,
                                        style = MaterialTheme.typography.titleSmall.copy(
                                            fontWeight = FontWeight.SemiBold,
                                        ),
                                        color = if (isAvailable) colors.ink else colors.faint,
                                    )
                                    if (lockMessage != null) {
                                        Spacer(modifier = Modifier.height(2.dp))
                                        Text(
                                            text = lockMessage,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = colors.muted,
                                        )
                                    } else if (hint.isNotEmpty()) {
                                        Spacer(modifier = Modifier.height(2.dp))
                                        Text(
                                            text = hint,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = if (isAvailable) colors.muted else colors.faint,
                                        )
                                    }
                                }
                            }

                            if (!isAvailable) {
                                DreaminaStatusBadge(
                                    text = if (lockMessage != null) "维护中" else "已下架",
                                    tone = if (lockMessage != null) BadgeTone.Neutral else BadgeTone.Danger,
                                )
                            } else if (isSelected) {
                                Surface(
                                    modifier = Modifier.size(26.dp),
                                    shape = CircleShape,
                                    color = colors.brand,
                                ) {
                                    Box(contentAlignment = Alignment.Center) {
                                        Icon(
                                            imageVector = Icons.Rounded.Check,
                                            contentDescription = "已选中",
                                            modifier = Modifier.size(15.dp),
                                            tint = colors.onBrand,
                                        )
                                    }
                                }
                            }
                        }

                        if (resolutions.isNotEmpty() || durationRange != null) {
                            Spacer(modifier = Modifier.height(10.dp))
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                resolutions.forEach { res ->
                                    DreaminaStatusBadge(
                                        text = res.uppercase(),
                                        tone = if (isSelected) BadgeTone.Brand else BadgeTone.Neutral,
                                    )
                                }
                                if (durationRange != null) {
                                    val durLabel = if (durationRange.first == durationRange.last) {
                                        "${durationRange.first}s"
                                    } else {
                                        "${durationRange.first}–${durationRange.last}s"
                                    }
                                    DreaminaStatusBadge(
                                        text = "时长 $durLabel",
                                        tone = BadgeTone.Neutral,
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun modelQualityHint(modelId: String): String = when {
    modelId.contains("draft") -> "低成本样片 · 支持一键转正片"
    modelId.contains("fast") || modelId.contains("flash") || modelId.contains("highspeed") ->
        "极速出片 · 适合快速试错迭代"
    modelId.contains("mini") || modelId.contains("lite") ->
        "轻量经济 · 积分消耗更低"
    modelId.contains("vip") || modelId.contains("pro") || modelId.contains("max") ->
        "旗舰高质 · 细腻动态与画质细节"
    modelId.contains("2.5") || modelId == "5.5" ->
        "新一代引擎 · 更大时长与参考容量"
    modelId.contains("local") ->
        "本地 ComfyUI 工作流 · 管理员专属"
    else -> "标准均衡 · 画面稳定与动态兼顾"
}

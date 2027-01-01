package xyz.dreaminastudio.feature.create

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalSheetClose
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.sheetScroll
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.ModelAvailabilityResponse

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

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "模型") {
        val close = LocalSheetClose.current
        if (visibleProviderGroups.size > 1) {
            Row(
                modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                visibleProviderGroups.forEach { group ->
                    DreaminaSelectablePill(
                        selected = activeProviderGroup?.key == group.key,
                        label = group.label,
                        onClick = { activeProviderKey = group.key },
                    )
                }
            }
            Spacer(Modifier.height(12.dp))
        }
        Column(Modifier.fillMaxWidth().sheetScroll(520.dp)) {
            StudioGroup {
                providerModels.forEach { modelId ->
                    val available = CreationEngine.isModelAvailable(taskType, modelId, availability)
                    val lockMessage = CreationEngine.modelLockMessage(taskType, modelId, availability)
                    val resolutions = CreationEngine.getTaskResolutions(contract, taskType, modelId)
                    val duration = CreationEngine.getTaskDurationRange(contract, taskType, modelId)
                    val specs = listOfNotNull(
                        resolutions.takeIf { it.isNotEmpty() }?.joinToString(" / ") { it.uppercase() },
                        duration?.let { if (it.first == it.last) "${it.first} 秒" else "${it.first}–${it.last} 秒" },
                    ).joinToString(" · ")
                    row(
                        title = CreationEngine.modelDisplayName(contract, taskType, modelId),
                        subtitle = lockMessage ?: listOf(modelQualityHint(modelId), specs).filter { it.isNotBlank() }.joinToString("\n"),
                        subtitleLines = 3,
                        selected = modelId == selectedModel,
                        enabled = available,
                        badge = when {
                            available -> null
                            lockMessage != null -> "维护中"
                            else -> "已下架"
                        },
                        onClick = {
                            onSelectModel(modelId)
                            close()
                        },
                    )
                }
            }
            activeProviderGroup?.description?.takeIf { it.isNotBlank() }?.let { note ->
                Text(
                    note, modifier = Modifier.padding(start = 13.dp, end = 13.dp, top = 9.dp),
                    style = MaterialTheme.typography.bodySmall, color = DreaminaTheme.colors.muted,
                )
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

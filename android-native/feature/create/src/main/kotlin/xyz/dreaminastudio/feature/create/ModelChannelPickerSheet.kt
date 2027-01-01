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
                    row(
                        title = CreationEngine.modelDisplayName(contract, taskType, modelId),
                        subtitle = lockMessage,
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

package xyz.dreaminastudio.feature.auth

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalSheetClose
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ServerPreset
import xyz.dreaminastudio.core.model.ServerProbeResult
import xyz.dreaminastudio.core.network.ServerConfigStore

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ServerConfigBottomSheet(
    currentConfig: ServerConfig,
    presets: List<ServerPreset> = ServerConfigStore.PRESETS,
    onProbe: suspend (String) -> ServerProbeResult,
    onSave: (rawUrl: String, apiPrefix: String?) -> Result<ServerConfig>,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()

    var urlInput by remember(currentConfig) { mutableStateOf(currentConfig.serverUrl) }
    var selectedPrefix by remember(currentConfig) { mutableStateOf<String?>(currentConfig.apiPrefix) }
    var isProbing by remember { mutableStateOf(false) }
    var probeResult by remember { mutableStateOf<ServerProbeResult?>(null) }
    var validationError by remember { mutableStateOf<String?>(null) }

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "服务器") {
        val close = LocalSheetClose.current
        StudioGroup {
            presets.forEach { preset ->
                row(
                    preset.label,
                    subtitle = "${preset.serverUrl}${preset.apiPrefix}",
                    selected = urlInput.trim().equals(preset.serverUrl, ignoreCase = true) &&
                        (selectedPrefix ?: preset.apiPrefix) == preset.apiPrefix,
                ) {
                    urlInput = preset.serverUrl
                    selectedPrefix = preset.apiPrefix
                    probeResult = null
                    validationError = null
                }
            }
        }
        Spacer(Modifier.height(12.dp))
        DreaminaTextField(
            value = urlInput,
            onValueChange = {
                urlInput = it
                // Clear explicit prefix when user edits custom URL so probe/save can auto-infer.
                selectedPrefix = null
                probeResult = null
                validationError = null
            },
            label = "自定义地址",
            placeholder = "https://",
            isError = validationError != null,
            supportingText = validationError ?: when (selectedPrefix) {
                "" -> "直接连接，不加 /api 前缀"
                "/api" -> "通过 /api 前缀连接"
                else -> "会自动判断是否需要 /api 前缀"
            },
        )
        Text(
            "更换服务器会退出当前账号，需要重新登录。",
            modifier = Modifier.padding(start = 13.dp, end = 13.dp, top = 2.dp),
            style = MaterialTheme.typography.bodySmall,
            color = DreaminaTheme.colors.muted,
        )
        probeResult?.let { result ->
            StudioNote(
                text = listOf(result.message, result.healthUrl).filter { it.isNotBlank() }.joinToString("\n"),
                modifier = Modifier.padding(top = 12.dp),
                tone = if (result.ok) BadgeTone.Neutral else BadgeTone.Danger,
            )
        }
        Spacer(Modifier.height(20.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            DreaminaSecondaryButton(
                text = if (isProbing) "测试中" else "测试连接",
                onClick = {
                    validationError = null
                    scope.launch {
                        isProbing = true
                        val result = onProbe(urlInput)
                        isProbing = false
                        probeResult = result
                        if (result.ok) {
                            urlInput = result.serverUrl
                            selectedPrefix = result.apiPrefix
                        }
                    }
                },
                modifier = Modifier.weight(1f),
                loading = isProbing,
                enabled = !isProbing,
            )
            DreaminaPrimaryButton(
                text = "保存",
                onClick = {
                    onSave(urlInput, selectedPrefix)
                        .onSuccess { close() }
                        .onFailure { err -> validationError = err.message ?: "服务器地址无效" }
                },
                modifier = Modifier.weight(1f),
                enabled = !isProbing,
            )
        }
    }
}

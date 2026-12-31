package xyz.dreaminastudio.feature.auth

import androidx.compose.ui.res.stringResource
import xyz.dreaminastudio.core.designsystem.R as DesignR
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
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
    val colors = DreaminaTheme.colors
    val scope = rememberCoroutineScope()

    var urlInput by remember(currentConfig) { mutableStateOf(currentConfig.serverUrl) }
    var selectedPrefix by remember(currentConfig) { mutableStateOf<String?>(currentConfig.apiPrefix) }
    var isProbing by remember { mutableStateOf(false) }
    var probeResult by remember { mutableStateOf<ServerProbeResult?>(null) }
    var validationError by remember { mutableStateOf<String?>(null) }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "服务器设置",
        subtitle = "更换${stringResource(DesignR.string.product_name)}服务器会退出当前账号，需重新登录",
    ) {
        Text(
            text = "快速预设",
            style = MaterialTheme.typography.labelLarge,
            color = colors.muted,
        )
        Spacer(modifier = Modifier.height(8.dp))

        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            presets.forEach { preset ->
                val isSelected = urlInput.trim().equals(preset.serverUrl, ignoreCase = true) &&
                    (selectedPrefix ?: preset.apiPrefix) == preset.apiPrefix
                Surface(
                    onClick = {
                        urlInput = preset.serverUrl
                        selectedPrefix = preset.apiPrefix
                        probeResult = null
                        validationError = null
                    },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                    color = if (isSelected) colors.brandSoft else colors.surfaceSubtle,
                    border = BorderStroke(1.dp, if (isSelected) colors.brandLine else colors.line),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = preset.label,
                                style = MaterialTheme.typography.titleSmall,
                                color = if (isSelected) colors.brandInk else colors.ink,
                            )
                            Spacer(modifier = Modifier.height(2.dp))
                            Text(
                                text = "${preset.serverUrl}${preset.apiPrefix}",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                        }
                        if (isSelected) {
                            DreaminaStatusBadge(text = "当前选择", tone = BadgeTone.Brand)
                        }
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(16.dp))

        DreaminaTextField(
            value = urlInput,
            onValueChange = {
                urlInput = it
                // Clear explicit prefix when user edits custom URL so probe/save can auto-infer.
                selectedPrefix = null
                probeResult = null
                validationError = null
            },
            label = "自定义服务器地址",
            placeholder = "例如 https://dreamer3.com 或 http://10.0.2.2:8000",
            leadingIcon = {
                Icon(
                    imageVector = Icons.Outlined.Dns,
                    contentDescription = null,
                    tint = colors.muted,
                )
            },
            isError = validationError != null,
            supportingText = validationError ?: when (selectedPrefix) {
                "" -> "接口模式：直连 FastAPI（无 /api 前缀）"
                "/api" -> "接口模式：Nginx /api 代理前缀"
                else -> "将自动探测 /api 与根路径接口"
            },
        )

        if (probeResult != null) {
            val result = probeResult!!
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = if (result.ok) colors.successSoft else colors.dangerSoft,
                border = BorderStroke(1.dp, if (result.ok) colors.successLine else colors.dangerLine),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        imageVector = if (result.ok) Icons.Outlined.CheckCircle else Icons.Outlined.ErrorOutline,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                        tint = if (result.ok) colors.success else colors.dangerInk,
                    )
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = result.message,
                            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                            color = if (result.ok) colors.success else colors.dangerInk,
                        )
                        if (result.healthUrl.isNotBlank()) {
                            Text(
                                text = result.healthUrl,
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.muted,
                            )
                        }
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(18.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            DreaminaSecondaryButton(
                text = if (isProbing) "测试中…" else "测试连接",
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
                text = "保存配置",
                onClick = {
                    val saved = onSave(urlInput, selectedPrefix)
                    saved.onSuccess {
                        onDismiss()
                    }.onFailure { err ->
                        validationError = err.message ?: "服务器地址无效"
                    }
                },
                modifier = Modifier.weight(1f),
                enabled = !isProbing,
            )
        }
    }
}

package xyz.dreaminastudio.feature.profile

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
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
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.PhoneAndroid
import androidx.compose.material.icons.outlined.Security
import androidx.compose.material.icons.outlined.VerifiedUser
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaCard
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaRatioIcon
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.AccountSettings
import xyz.dreaminastudio.core.model.AccountSettingsUpdate
import xyz.dreaminastudio.core.model.CreationContractState
import xyz.dreaminastudio.core.model.CreationDefaults
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.LoginEvent
import xyz.dreaminastudio.core.model.NotificationPreferences

private val SUPPORTED_DEFAULT_TASK_TYPES = listOf(
    "text2video",
    "image2video",
    "frames2video",
    "multimodal2video",
    "text2image",
    "image2image",
)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun CreationDefaultsSheet(
    settings: AccountSettings?,
    contractState: CreationContractState,
    isSaving: Boolean,
    bannerMessage: String?,
    errorMessage: String?,
    onSave: (AccountSettingsUpdate) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val contract = contractState.contract
    val initial = settings ?: AccountSettings()

    var taskType by remember(settings) {
        mutableStateOf(
            initial.creationDefaults.taskType.takeIf { it in SUPPORTED_DEFAULT_TASK_TYPES }
                ?: "text2video",
        )
    }
    var ratio by remember(settings) { mutableStateOf(initial.creationDefaults.ratio) }
    var resolution by remember(settings) { mutableStateOf(initial.creationDefaults.resolution) }
    var duration by remember(settings) { mutableIntStateOf(initial.creationDefaults.duration) }
    var taskCompleted by remember(settings) { mutableStateOf(initial.notifications.taskCompleted) }
    var taskFailed by remember(settings) { mutableStateOf(initial.notifications.taskFailed) }
    var lowBalance by remember(settings) { mutableStateOf(initial.notifications.lowBalance) }
    var thresholdText by remember(settings) {
        mutableStateOf(initial.lowBalanceThreshold.coerceAtLeast(0).toString())
    }

    val effectiveModel = remember(contract, contractState.availability, taskType, initial.creationDefaults.model) {
        val supported = CreationEngine.getTaskModels(contract, taskType)
        val storedModel = initial.creationDefaults.model
        if (!storedModel.isNullOrBlank() && storedModel in supported) {
            storedModel
        } else {
            CreationEngine.getDefaultTaskModel(contract, taskType, contractState.availability)
        }
    }

    val validRatios = remember(contract, taskType, effectiveModel) {
        CreationEngine.getTaskRatios(contract, taskType, effectiveModel).ifEmpty {
            if (CreationEngine.taskMediaKind(taskType).raw == "image") {
                contract.imageRatioOptions.ifEmpty { listOf("16:9", "1:1", "3:4", "9:16") }
            } else {
                contract.videoRatioOptions.ifEmpty { listOf("16:9", "9:16", "1:1", "4:3", "3:4") }
            }
        }
    }

    val validResolutions = remember(contract, taskType, effectiveModel) {
        CreationEngine.getTaskResolutions(contract, taskType, effectiveModel).ifEmpty {
            if (CreationEngine.taskMediaKind(taskType).raw == "image") {
                listOf("2k", "4k")
            } else {
                listOf("720p", "1080p")
            }
        }
    }

    val durationRange = remember(contract, taskType, effectiveModel) {
        CreationEngine.getTaskDurationRange(contract, taskType, effectiveModel)
    }

    LaunchedEffect(taskType, validRatios, validResolutions, durationRange) {
        if (validRatios.isNotEmpty() && ratio !in validRatios) {
            ratio = validRatios.first()
        }
        if (validResolutions.isNotEmpty() && resolution !in validResolutions) {
            resolution = validResolutions.first()
        }
        if (durationRange != null && duration !in durationRange) {
            duration = duration.coerceIn(durationRange.first, durationRange.last)
        }
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "创作与导演预设",
        subtitle = "同步至云端，新建创作任务与 AI 导演会自动套用此默认规格",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 560.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            SheetInlineFeedback(bannerMessage = bannerMessage, errorMessage = errorMessage)

            // Default task type
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = "默认任务类型",
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    SUPPORTED_DEFAULT_TASK_TYPES.forEach { candidate ->
                        DreaminaSelectablePill(
                            selected = taskType == candidate,
                            label = CreationEngine.taskLabel(candidate),
                            onClick = { taskType = candidate },
                        )
                    }
                }
            }

            // Default ratio
            if (validRatios.isNotEmpty()) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = "默认画幅比例",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        validRatios.forEach { option ->
                            DreaminaSelectablePill(
                                selected = ratio == option,
                                label = option,
                                onClick = { ratio = option },
                                leadingContent = {
                                    DreaminaRatioIcon(ratio = option, size = 14.dp)
                                },
                            )
                        }
                    }
                }
            }

            // Default resolution
            if (validResolutions.isNotEmpty()) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = "默认清晰度",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        validResolutions.forEach { res ->
                            DreaminaSelectablePill(
                                selected = resolution == res,
                                label = res.uppercase(),
                                onClick = { resolution = res },
                            )
                        }
                    }
                }
            }

            // Duration stepper for video task types
            if (durationRange != null) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column {
                            Text(
                                text = "默认视频时长",
                                style = MaterialTheme.typography.titleSmall,
                                color = colors.ink,
                            )
                            Text(
                                text = "当前模型支持 ${durationRange.first}–${durationRange.last} 秒",
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.muted,
                            )
                        }

                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            Surface(
                                onClick = {
                                    if (duration > durationRange.first) duration -= 1
                                },
                                enabled = duration > durationRange.first,
                                modifier = Modifier.size(34.dp),
                                shape = CircleShape,
                                color = colors.surfaceSubtle,
                                border = BorderStroke(1.dp, colors.line),
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        imageVector = Icons.Rounded.Remove,
                                        contentDescription = "减少时长",
                                        modifier = Modifier.size(16.dp),
                                        tint = if (duration > durationRange.first) colors.ink else colors.faint,
                                    )
                                }
                            }
                            Text(
                                text = "${duration}s",
                                style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                                color = colors.ink,
                            )
                            Surface(
                                onClick = {
                                    if (duration < durationRange.last) duration += 1
                                },
                                enabled = duration < durationRange.last,
                                modifier = Modifier.size(34.dp),
                                shape = CircleShape,
                                color = colors.surfaceSubtle,
                                border = BorderStroke(1.dp, colors.line),
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        imageVector = Icons.Rounded.Add,
                                        contentDescription = "增加时长",
                                        modifier = Modifier.size(16.dp),
                                        tint = if (duration < durationRange.last) colors.ink else colors.faint,
                                    )
                                }
                            }
                        }
                    }
                }
            }

            HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)

            // Notification Preferences
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = "消息提醒偏好",
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                SettingSwitchRow(
                    title = "任务完成通知",
                    subtitle = "视频或图片生成完成后推送消息",
                    checked = taskCompleted,
                    onCheckedChange = { taskCompleted = it },
                )
                SettingSwitchRow(
                    title = "任务失败提醒",
                    subtitle = "生成异常或超时时及时提醒",
                    checked = taskFailed,
                    onCheckedChange = { taskFailed = it },
                )
                SettingSwitchRow(
                    title = "低积分余额预警",
                    subtitle = "当可用积分低于阈值时触发提醒",
                    checked = lowBalance,
                    onCheckedChange = { lowBalance = it },
                )

                if (lowBalance) {
                    DreaminaTextField(
                        value = thresholdText,
                        onValueChange = { raw ->
                            thresholdText = raw.filter { it.isDigit() }.take(6)
                        },
                        label = "低余额预警阈值（积分）",
                        placeholder = "100",
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    )
                }
            }

            Spacer(modifier = Modifier.height(4.dp))

            DreaminaPrimaryButton(
                text = if (isSaving) "保存中…" else "保存预设",
                onClick = {
                    val threshold = thresholdText.toIntOrNull()?.coerceAtLeast(0) ?: initial.lowBalanceThreshold
                    val clampedDuration = if (durationRange != null) {
                        duration.coerceIn(durationRange.first, durationRange.last)
                    } else {
                        initial.creationDefaults.duration
                    }
                    onSave(
                        AccountSettingsUpdate(
                            creationDefaults = CreationDefaults(
                                taskType = taskType,
                                model = initial.creationDefaults.model?.takeIf {
                                    it in CreationEngine.getTaskModels(contract, taskType)
                                },
                                ratio = ratio,
                                resolution = resolution,
                                duration = clampedDuration,
                                folderKey = initial.creationDefaults.folderKey,
                            ),
                            directorDefaults = initial.directorDefaults,
                            notifications = NotificationPreferences(
                                taskCompleted = taskCompleted,
                                taskFailed = taskFailed,
                                lowBalance = lowBalance,
                            ),
                            lowBalanceThreshold = threshold,
                        ),
                    )
                },
                modifier = Modifier.fillMaxWidth(),
                loading = isSaving,
                enabled = !isSaving,
            )
        }
    }
}

@Composable
private fun SettingSwitchRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                color = colors.ink,
            )
            Text(
                text = subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
            )
        }
        Switch(
            checked = checked,
            onCheckedChange = onCheckedChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = colors.onBrand,
                checkedTrackColor = colors.brand,
                uncheckedThumbColor = colors.muted,
                uncheckedTrackColor = colors.surfaceSoft,
            ),
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AccountPasswordSheet(
    currentName: String,
    isUpdating: Boolean,
    bannerMessage: String?,
    errorMessage: String?,
    onSaveProfile: (name: String?, currentPassword: String?, newPassword: String?) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    var name by rememberSaveable(currentName) { mutableStateOf(currentName) }
    var currentPassword by rememberSaveable { mutableStateOf("") }
    var newPassword by rememberSaveable { mutableStateOf("") }
    var confirmPassword by rememberSaveable { mutableStateOf("") }
    var showPasswords by remember { mutableStateOf(false) }
    var localError by remember { mutableStateOf<String?>(null) }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "账号昵称与密码",
        subtitle = "修改您的显示昵称或更新登录密码",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 520.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SheetInlineFeedback(
                bannerMessage = bannerMessage,
                errorMessage = localError ?: errorMessage,
            )

            DreaminaTextField(
                value = name,
                onValueChange = {
                    name = it
                    localError = null
                },
                label = "账号昵称",
                placeholder = "至少 2 个字符",
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.Person,
                        contentDescription = null,
                        tint = colors.muted,
                    )
                },
            )

            HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)

            Text(
                text = "修改登录密码（不改密码可留空）",
                style = MaterialTheme.typography.labelLarge,
                color = colors.muted,
            )

            val visualTransformation = if (showPasswords) {
                VisualTransformation.None
            } else {
                PasswordVisualTransformation()
            }

            DreaminaTextField(
                value = currentPassword,
                onValueChange = {
                    currentPassword = it
                    localError = null
                },
                label = "当前密码",
                visualTransformation = visualTransformation,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.Lock,
                        contentDescription = null,
                        tint = colors.muted,
                    )
                },
                trailingIcon = {
                    IconButton(onClick = { showPasswords = !showPasswords }) {
                        Icon(
                            imageVector = if (showPasswords) Icons.Outlined.VisibilityOff else Icons.Outlined.Visibility,
                            contentDescription = "切换密码可见性",
                            tint = colors.muted,
                        )
                    }
                },
            )

            DreaminaTextField(
                value = newPassword,
                onValueChange = {
                    newPassword = it
                    localError = null
                },
                label = "新密码",
                placeholder = "至少 8 位字符",
                visualTransformation = visualTransformation,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.Lock,
                        contentDescription = null,
                        tint = colors.muted,
                    )
                },
            )

            DreaminaTextField(
                value = confirmPassword,
                onValueChange = {
                    confirmPassword = it
                    localError = null
                },
                label = "确认新密码",
                placeholder = "再次输入新密码",
                visualTransformation = visualTransformation,
                isError = confirmPassword.isNotEmpty() && confirmPassword != newPassword,
                supportingText = if (confirmPassword.isNotEmpty() && confirmPassword != newPassword) {
                    "两次输入的新密码不一致"
                } else {
                    null
                },
            )

            Spacer(modifier = Modifier.height(4.dp))

            DreaminaPrimaryButton(
                text = if (isUpdating) "保存中…" else "保存修改",
                onClick = {
                    val trimmedName = name.trim()
                    val wantsNameChange = trimmedName != currentName.trim()
                    val wantsPasswordChange = newPassword.isNotEmpty() || currentPassword.isNotEmpty()

                    when {
                        trimmedName.length < 2 -> {
                            localError = "昵称至少需要 2 个字符"
                        }
                        wantsPasswordChange && currentPassword.isEmpty() -> {
                            localError = "修改密码请输入当前密码"
                        }
                        wantsPasswordChange && newPassword.length < 8 -> {
                            localError = "新密码至少需要 8 位字符"
                        }
                        wantsPasswordChange && newPassword != confirmPassword -> {
                            localError = "两次输入的新密码不一致"
                        }
                        !wantsNameChange && !wantsPasswordChange -> {
                            localError = "未检测到任何资料改动"
                        }
                        else -> {
                            onSaveProfile(
                                if (wantsNameChange) trimmedName else null,
                                if (wantsPasswordChange) currentPassword else null,
                                if (wantsPasswordChange) newPassword else null,
                            )
                        }
                    }
                },
                modifier = Modifier.fillMaxWidth(),
                loading = isUpdating,
                enabled = !isUpdating,
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun TwoFactorAuthSheet(
    uiState: ProfileCenterUiState,
    onLoadStatus: () -> Unit,
    onSetupMfa: () -> Unit,
    onEnableMfa: (String) -> Unit,
    onDisableMfa: (password: String, code: String) -> Unit,
    onShowMessage: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current

    LaunchedEffect(Unit) {
        onLoadStatus()
    }

    val isEnabled = uiState.mfaStatus?.enabled ?: uiState.user.totpEnabled
    val recoveryRemaining = uiState.mfaStatus?.recoveryRemaining ?: 0
    val requiredForRole = uiState.mfaStatus?.requiredForRole == true
    val setup = uiState.mfaSetup

    var confirmCode by rememberSaveable { mutableStateOf("") }
    var disablePassword by rememberSaveable { mutableStateOf("") }
    var disableCode by rememberSaveable { mutableStateOf("") }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "两步验证 (2FA)",
        subtitle = "通过 TOTP 动态验证码（如 Google Authenticator / 1Password）保护账号安全",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 560.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SheetInlineFeedback(
                bannerMessage = uiState.bannerMessage,
                errorMessage = uiState.errorMessage,
            )

            // Current MFA status card
            DreaminaCard(
                modifier = Modifier.fillMaxWidth(),
                containerColor = if (isEnabled) colors.successSoft else colors.surfaceSubtle,
                borderColor = if (isEnabled) colors.successLine else colors.line,
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.VerifiedUser,
                            contentDescription = null,
                            tint = if (isEnabled) colors.success else colors.muted,
                        )
                        Column {
                            Text(
                                text = if (isEnabled) "两步验证已开启" else "两步验证未开启",
                                style = MaterialTheme.typography.titleSmall,
                                color = colors.ink,
                            )
                            Text(
                                text = if (isEnabled) {
                                    "剩余备用恢复码：$recoveryRemaining 个"
                                } else {
                                    "开启后登录需额外验证 6 位动态口令"
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                        }
                    }
                    if (requiredForRole) {
                        DreaminaStatusBadge(text = "管理员必选", tone = BadgeTone.Warm)
                    }
                }
            }

            if (!isEnabled) {
                if (setup == null) {
                    DreaminaPrimaryButton(
                        text = if (uiState.isMfaBusy) "正在生成密钥…" else "开始配置两步验证",
                        onClick = onSetupMfa,
                        modifier = Modifier.fillMaxWidth(),
                        loading = uiState.isMfaBusy,
                        enabled = !uiState.isMfaBusy,
                    )
                } else {
                    // Secret key box
                    DreaminaCard(modifier = Modifier.fillMaxWidth()) {
                        Text(
                            text = "1. 在验证器中添加密钥",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                        )
                        Spacer(modifier = Modifier.height(8.dp))
                        Surface(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(10.dp),
                            color = colors.surfaceSubtle,
                            border = BorderStroke(1.dp, colors.line),
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 12.dp, vertical = 10.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = setup.secret,
                                    style = MaterialTheme.typography.bodyMedium.copy(
                                        fontFamily = FontFamily.Monospace,
                                        fontWeight = FontWeight.SemiBold,
                                    ),
                                    color = colors.ink,
                                    modifier = Modifier.weight(1f),
                                )
                                IconButton(
                                    onClick = {
                                        if (copyToClipboard(context, "2FA Secret", setup.secret)) {
                                            onShowMessage("已复制 2FA 密钥")
                                        }
                                    },
                                ) {
                                    Icon(
                                        imageVector = Icons.Outlined.ContentCopy,
                                        contentDescription = "复制密钥",
                                        modifier = Modifier.size(18.dp),
                                        tint = colors.brandInk,
                                    )
                                }
                            }
                        }

                        if (setup.otpauthUri.isNotBlank()) {
                            Spacer(modifier = Modifier.height(8.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                DreaminaSecondaryButton(
                                    text = "复制 otpauth 链接",
                                    onClick = {
                                        if (copyToClipboard(context, "otpauth URI", setup.otpauthUri)) {
                                            onShowMessage("已复制 otpauth 链接")
                                        }
                                    },
                                    modifier = Modifier.weight(1f),
                                    leadingIcon = {
                                        Icon(
                                            imageVector = Icons.Outlined.ContentCopy,
                                            contentDescription = null,
                                            modifier = Modifier.size(15.dp),
                                        )
                                    },
                                )
                                DreaminaSecondaryButton(
                                    text = "拉起验证器",
                                    onClick = {
                                        val launched = openExternalUrl(context, setup.otpauthUri)
                                        if (!launched) {
                                            onShowMessage("未检测到支持 otpauth:// 的应用，请手动复制密钥")
                                        }
                                    },
                                    leadingIcon = {
                                        Icon(
                                            imageVector = Icons.AutoMirrored.Outlined.OpenInNew,
                                            contentDescription = null,
                                            modifier = Modifier.size(15.dp),
                                        )
                                    },
                                )
                            }
                        }
                    }

                    // Recovery codes box
                    if (setup.recoveryCodes.isNotEmpty()) {
                        DreaminaCard(
                            modifier = Modifier.fillMaxWidth(),
                            containerColor = colors.warmSoft,
                            borderColor = colors.warmLine,
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = "2. 保存备用恢复码",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = colors.warmInk,
                                )
                                DreaminaSecondaryButton(
                                    text = "全部复制",
                                    onClick = {
                                        val joined = setup.recoveryCodes.joinToString("\n")
                                        if (copyToClipboard(context, "Recovery Codes", joined)) {
                                            onShowMessage("已复制全部备用恢复码")
                                        }
                                    },
                                )
                            }
                            Spacer(modifier = Modifier.height(6.dp))
                            Text(
                                text = "当验证器丢失时可使用以下一次性恢复码登录，请离线妥善保管。",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                            Spacer(modifier = Modifier.height(8.dp))
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                setup.recoveryCodes.forEach { code ->
                                    Surface(
                                        shape = RoundedCornerShape(8.dp),
                                        color = colors.surface,
                                        border = BorderStroke(1.dp, colors.warmLine),
                                    ) {
                                        Text(
                                            text = code,
                                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                                            style = MaterialTheme.typography.labelMedium.copy(
                                                fontFamily = FontFamily.Monospace,
                                            ),
                                            color = colors.ink,
                                        )
                                    }
                                }
                            }
                        }
                    }

                    // Confirm 6-digit TOTP
                    DreaminaCard(modifier = Modifier.fillMaxWidth()) {
                        Text(
                            text = "3. 输入 6 位动态验证码以启用",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                        )
                        Spacer(modifier = Modifier.height(8.dp))
                        DreaminaTextField(
                            value = confirmCode,
                            onValueChange = { raw ->
                                confirmCode = raw.filter { it.isDigit() }.take(6)
                            },
                            label = "6 位动态验证码",
                            placeholder = "000000",
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        )
                        Spacer(modifier = Modifier.height(10.dp))
                        DreaminaPrimaryButton(
                            text = if (uiState.isMfaBusy) "验证中…" else "确认并开启 2FA",
                            onClick = { onEnableMfa(confirmCode) },
                            modifier = Modifier.fillMaxWidth(),
                            loading = uiState.isMfaBusy,
                            enabled = !uiState.isMfaBusy && confirmCode.length == 6,
                        )
                    }
                }
            } else {
                // Disable 2FA flow
                DreaminaCard(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = "关闭两步验证",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "关闭前需验证您的登录密码以及当前动态口令或备用恢复码。",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    DreaminaTextField(
                        value = disablePassword,
                        onValueChange = { disablePassword = it },
                        label = "登录密码",
                        visualTransformation = PasswordVisualTransformation(),
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    DreaminaTextField(
                        value = disableCode,
                        onValueChange = { disableCode = it.trim().take(16) },
                        label = "动态验证码或备用恢复码",
                        placeholder = "6 位数字或恢复码",
                    )
                    Spacer(modifier = Modifier.height(12.dp))
                    DreaminaSecondaryButton(
                        text = if (uiState.isMfaBusy) "处理中…" else "确认关闭两步验证",
                        onClick = { onDisableMfa(disablePassword, disableCode) },
                        modifier = Modifier.fillMaxWidth(),
                        loading = uiState.isMfaBusy,
                        enabled = !uiState.isMfaBusy,
                        contentColor = colors.dangerInk,
                        borderColor = colors.dangerLine,
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LoginDevicesSheet(
    loginEvents: List<LoginEvent>,
    isLoading: Boolean,
    isRevoking: Boolean,
    bannerMessage: String?,
    errorMessage: String?,
    onRefresh: () -> Unit,
    onRevokeOtherSessions: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors

    LaunchedEffect(Unit) {
        onRefresh()
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "登录设备与会话",
        subtitle = "查看近期账号登录历史，或一键使其他设备上的登录态失效",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 540.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SheetInlineFeedback(bannerMessage = bannerMessage, errorMessage = errorMessage)

            DreaminaCard(
                modifier = Modifier.fillMaxWidth(),
                containerColor = colors.dangerSoft,
                borderColor = colors.dangerLine,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Security,
                        contentDescription = null,
                        tint = colors.dangerInk,
                    )
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "会话安全控制",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.dangerInk,
                        )
                        Text(
                            text = "若发现陌生 IP 或设备登录，可立即注销除当前手机外的所有会话。",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                    }
                }
                Spacer(modifier = Modifier.height(10.dp))
                DreaminaSecondaryButton(
                    text = if (isRevoking) "正在下线其他设备…" else "下线所有其他设备",
                    onClick = onRevokeOtherSessions,
                    modifier = Modifier.fillMaxWidth(),
                    loading = isRevoking,
                    enabled = !isRevoking,
                    contentColor = colors.dangerInk,
                    borderColor = colors.dangerLine,
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "近期登录记录",
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                if (isLoading) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(16.dp),
                        strokeWidth = 2.dp,
                        color = colors.brand,
                    )
                }
            }

            if (!isLoading && loginEvents.isEmpty()) {
                DreaminaCard(
                    modifier = Modifier.fillMaxWidth(),
                    containerColor = colors.surfaceSubtle,
                    borderColor = colors.lineSoft,
                ) {
                    DreaminaEmptyState(
                        icon = {
                            Icon(
                                imageVector = Icons.Outlined.Devices,
                                contentDescription = null,
                                modifier = Modifier.size(24.dp),
                            )
                        },
                        title = "暂无登录记录",
                        subtitle = "后续账号登录 IP 与终端信息将展示在这里",
                    )
                }
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    loginEvents.forEach { event ->
                        LoginEventRowCard(event = event)
                    }
                }
            }
        }
    }
}

@Composable
private fun LoginEventRowCard(event: LoginEvent) {
    val colors = DreaminaTheme.colors
    val deviceSummary = ProfileFormatters.formatUserAgent(event.userAgent)
    val isMobile = deviceSummary.contains("Android") || deviceSummary.contains("iPhone")

    DreaminaCard(
        modifier = Modifier.fillMaxWidth(),
        containerColor = colors.surface,
        borderColor = colors.lineSoft,
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .background(colors.brandSoft, CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = if (isMobile) Icons.Outlined.PhoneAndroid else Icons.Outlined.Devices,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                    tint = colors.brandInk,
                )
            }

            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = deviceSummary,
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    DreaminaStatusBadge(
                        text = ProfileFormatters.loginMethodLabel(event.method),
                        tone = BadgeTone.Neutral,
                    )
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = if (event.ip.isNotBlank()) "IP: ${event.ip}" else "IP 未知",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                    Text(
                        text = ProfileFormatters.formatDateTime(event.createdAt),
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.faint,
                    )
                }
                if (event.userAgent.isNotBlank()) {
                    Text(
                        text = event.userAgent,
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.faint,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

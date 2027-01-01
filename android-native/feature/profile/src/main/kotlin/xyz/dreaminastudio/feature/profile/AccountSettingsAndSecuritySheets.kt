package xyz.dreaminastudio.feature.profile

import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaRatioIcon
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioInnerButton
import xyz.dreaminastudio.core.designsystem.switchRow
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

internal fun profileSettingsUpdate(
    settings: AccountSettings?,
    creationEdited: Boolean,
    creation: CreationDefaults,
    notifications: NotificationPreferences,
    thresholdText: String,
): AccountSettingsUpdate? {
    val initial = settings ?: return null
    return initial.profileUpdate(
        creationDefaults = creation.takeIf { creationEdited },
        notifications = notifications,
        lowBalanceThreshold = thresholdText.toIntOrNull() ?: initial.lowBalanceThreshold,
    ).takeUnless { it == AccountSettingsUpdate() }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun CreationDefaultsSheet(
    settings: AccountSettings?,
    contractState: CreationContractState,
    isRefreshing: Boolean,
    onRefresh: () -> Unit,
    isSaving: Boolean,
    bannerMessage: String?,
    errorMessage: String?,
    onSave: (AccountSettingsUpdate) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val contract = contractState.contract
    val initial = settings ?: AccountSettings()

    // Contract changes may clamp displayed options without a user edit.
    var creationEdited by remember(settings) { mutableStateOf(false) }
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

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "创作预设与通知") {
        if (settings == null) {
            DreaminaSecondaryButton(
                text = if (isRefreshing) "正在读取设置…" else "未能读取设置，点击重试",
                loading = isRefreshing,
                onClick = onRefresh,
                modifier = Modifier.fillMaxWidth(),
            )
            return@DreaminaBottomSheet
        }
        Column(modifier = Modifier.fillMaxWidth().heightIn(max = 600.dp).verticalScroll(rememberScrollState())) {
            SheetInlineFeedback(bannerMessage = bannerMessage, errorMessage = errorMessage)

            SheetHeading("默认任务类型")
            ChoicePills(SUPPORTED_DEFAULT_TASK_TYPES, taskType, { CreationEngine.taskLabel(it) }) { candidate ->
                if (taskType != candidate) creationEdited = true
                taskType = candidate
            }

            if (validRatios.isNotEmpty()) {
                SheetHeading("画幅")
                ChoicePills(validRatios, ratio, { it }, icon = { DreaminaRatioIcon(ratio = it, size = 14.dp) }) { option ->
                    if (ratio != option) creationEdited = true
                    ratio = option
                }
            }

            if (validResolutions.isNotEmpty()) {
                SheetHeading("清晰度")
                ChoicePills(validResolutions, resolution, { it.uppercase() }) { option ->
                    if (resolution != option) creationEdited = true
                    resolution = option
                }
            }

            if (durationRange != null) {
                Spacer(Modifier.height(14.dp))
                StudioGroup {
                    row(
                        "视频时长",
                        subtitle = "${durationRange.first} 到 ${durationRange.last} 秒",
                        trailing = {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                StudioInnerButton(
                                    StudioIcons.Remove, "减少时长",
                                    { creationEdited = true; duration -= 1 }, enabled = duration > durationRange.first,
                                )
                                Text(
                                    "$duration 秒",
                                    modifier = Modifier.width(56.dp),
                                    style = MaterialTheme.typography.bodyLarge.copy(fontFeatureSettings = "tnum"),
                                    color = colors.ink,
                                    textAlign = TextAlign.Center,
                                )
                                StudioInnerButton(
                                    StudioIcons.Add, "增加时长",
                                    { creationEdited = true; duration += 1 }, enabled = duration < durationRange.last,
                                )
                            }
                        },
                    )
                }
            }

            Spacer(Modifier.height(10.dp))
            SheetHeading("通知")
            StudioGroup {
                switchRow("任务完成", taskCompleted) { taskCompleted = it }
                switchRow("任务失败或超时", taskFailed) { taskFailed = it }
                switchRow("积分余额不足", lowBalance) { lowBalance = it }
            }
            if (lowBalance) {
                Spacer(Modifier.height(12.dp))
                DreaminaTextField(
                    value = thresholdText,
                    onValueChange = { raw -> thresholdText = raw.filter { it.isDigit() }.take(6) },
                    label = "余额低于多少积分时提醒",
                    placeholder = "100",
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
            }
            SheetHint("设置会同步到你的其他设备。")
            Spacer(Modifier.height(20.dp))

            val original = initial.creationDefaults
            val update = profileSettingsUpdate(
                settings = settings,
                creationEdited = creationEdited,
                creation = original.copy(
                    taskType = taskType,
                    model = original.model?.takeIf {
                        taskType == original.taskType || it in CreationEngine.getTaskModels(contract, taskType)
                    },
                    ratio = ratio,
                    resolution = resolution,
                    duration = durationRange?.let { duration.coerceIn(it) } ?: original.duration,
                ),
                notifications = NotificationPreferences(taskCompleted, taskFailed, lowBalance),
                thresholdText = thresholdText,
            )
            DreaminaPrimaryButton(
                text = "保存",
                onClick = { update?.let(onSave) },
                modifier = Modifier.fillMaxWidth(),
                loading = isSaving,
                enabled = !isSaving && update != null,
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun <T> ChoicePills(
    options: List<T>,
    selected: T,
    label: (T) -> String,
    icon: (@Composable (T) -> Unit)? = null,
    onSelect: (T) -> Unit,
) {
    FlowRow(
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalArrangement = Arrangement.spacedBy((-4).dp),
    ) {
        options.forEach { option ->
            DreaminaSelectablePill(
                selected = option == selected,
                label = label(option),
                onClick = { onSelect(option) },
                leadingContent = icon?.let { draw -> { draw(option) } },
            )
        }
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

    val visualTransformation = if (showPasswords) VisualTransformation.None else PasswordVisualTransformation()
    val mismatch = confirmPassword.isNotEmpty() && confirmPassword != newPassword

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "昵称与密码") {
        Column(
            modifier = Modifier.fillMaxWidth().heightIn(max = 600.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SheetInlineFeedback(bannerMessage = bannerMessage, errorMessage = localError ?: errorMessage)
            DreaminaTextField(
                value = name,
                onValueChange = { name = it; localError = null },
                label = "昵称",
                placeholder = "至少 2 个字符",
            )
            SheetHeading("修改密码，不改可以留空")
            DreaminaTextField(
                value = currentPassword,
                onValueChange = { currentPassword = it; localError = null },
                label = "当前密码",
                visualTransformation = visualTransformation,
                trailingIcon = {
                    IconButton(onClick = { showPasswords = !showPasswords }) {
                        Icon(
                            imageVector = if (showPasswords) StudioIcons.VisibilityOff else StudioIcons.Visibility,
                            contentDescription = if (showPasswords) "隐藏密码" else "显示密码",
                            modifier = Modifier.size(20.dp),
                            tint = colors.muted,
                        )
                    }
                },
            )
            DreaminaTextField(
                value = newPassword,
                onValueChange = { newPassword = it; localError = null },
                label = "新密码",
                placeholder = "至少 8 位字符",
                visualTransformation = visualTransformation,
            )
            DreaminaTextField(
                value = confirmPassword,
                onValueChange = { confirmPassword = it; localError = null },
                label = "再次输入新密码",
                visualTransformation = visualTransformation,
                isError = mismatch,
                supportingText = if (mismatch) "两次输入的新密码不一致" else null,
            )
            Spacer(modifier = Modifier.height(4.dp))

            DreaminaPrimaryButton(
                text = "保存",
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

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "两步验证") {
        Column(
            modifier = Modifier.fillMaxWidth().heightIn(max = 620.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SheetInlineFeedback(bannerMessage = uiState.bannerMessage, errorMessage = uiState.errorMessage)
            StudioGroup {
                row(
                    if (isEnabled) "已开启" else "未开启",
                    subtitle = if (isEnabled) "还剩 $recoveryRemaining 个备用恢复码" else "开启后，登录时还要输入验证器里的 6 位数字",
                    badge = if (requiredForRole) "管理员必选" else null,
                )
            }

            if (isEnabled) {
                SheetHeading("关闭两步验证")
                DreaminaTextField(
                    value = disablePassword,
                    onValueChange = { disablePassword = it },
                    label = "登录密码",
                    visualTransformation = PasswordVisualTransformation(),
                )
                DreaminaTextField(
                    value = disableCode,
                    onValueChange = { disableCode = it.trim().take(16) },
                    label = "动态验证码或备用恢复码",
                    placeholder = "6 位数字或恢复码",
                )
                DreaminaSecondaryButton(
                    text = "关闭两步验证",
                    onClick = { onDisableMfa(disablePassword, disableCode) },
                    modifier = Modifier.fillMaxWidth(),
                    loading = uiState.isMfaBusy,
                    enabled = !uiState.isMfaBusy,
                    contentColor = colors.dangerInk,
                )
            } else if (setup == null) {
                DreaminaPrimaryButton(
                    text = if (uiState.isMfaBusy) "正在生成密钥…" else "开始设置",
                    onClick = onSetupMfa,
                    modifier = Modifier.fillMaxWidth(),
                    loading = uiState.isMfaBusy,
                    enabled = !uiState.isMfaBusy,
                )
            } else {
                SheetHeading("第 1 步：在验证器里添加密钥")
                StudioGroup {
                    row(
                        setup.secret,
                        trailing = { Icon(StudioIcons.ContentCopy, "复制密钥", Modifier.size(18.dp), tint = colors.muted) },
                    ) { if (copyToClipboard(context, "2FA Secret", setup.secret)) onShowMessage("已复制密钥") }
                    if (setup.otpauthUri.isNotBlank()) {
                        row("复制验证器链接") {
                            if (copyToClipboard(context, "otpauth URI", setup.otpauthUri)) onShowMessage("已复制验证器链接")
                        }
                        row("打开验证器应用", chevron = true) {
                            if (!openExternalUrl(context, setup.otpauthUri)) onShowMessage("没有找到验证器应用，请手动复制密钥")
                        }
                    }
                }

                if (setup.recoveryCodes.isNotEmpty()) {
                    SheetHeading("第 2 步：保存备用恢复码")
                    StudioGroup {
                        item {
                            Text(
                                text = setup.recoveryCodes.chunked(2).joinToString("\n") { it.joinToString("    ") },
                                modifier = Modifier.padding(horizontal = 13.dp, vertical = 12.dp),
                                style = MaterialTheme.typography.bodyMedium.copy(fontFamily = FontFamily.Monospace),
                                color = colors.ink,
                            )
                        }
                        row("全部复制") {
                            if (copyToClipboard(context, "Recovery Codes", setup.recoveryCodes.joinToString("\n"))) {
                                onShowMessage("已复制全部备用恢复码")
                            }
                        }
                    }
                    SheetHint("验证器丢失时，每个恢复码可以登录一次，请离线保存好。")
                }

                SheetHeading("第 3 步：输入验证器里的 6 位数字")
                DreaminaTextField(
                    value = confirmCode,
                    onValueChange = { raw -> confirmCode = raw.filter { it.isDigit() }.take(6) },
                    label = "动态验证码",
                    placeholder = "000000",
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
                DreaminaPrimaryButton(
                    text = "开启两步验证",
                    onClick = { onEnableMfa(confirmCode) },
                    modifier = Modifier.fillMaxWidth(),
                    loading = uiState.isMfaBusy,
                    enabled = !uiState.isMfaBusy && confirmCode.length == 6,
                )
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
    LaunchedEffect(Unit) {
        onRefresh()
    }

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "登录设备") {
        Column(
            modifier = Modifier.fillMaxWidth().heightIn(max = 600.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            SheetInlineFeedback(bannerMessage = bannerMessage, errorMessage = errorMessage)
            StudioGroup {
                row(
                    if (isRevoking) "正在下线其他设备…" else "下线所有其他设备",
                    danger = true,
                    enabled = !isRevoking,
                    onClick = onRevokeOtherSessions,
                )
            }
            if (loginEvents.isEmpty()) {
                if (isLoading) SheetHint("正在读取登录记录…") else SheetHint("还没有登录记录。")
            } else {
                SheetHeading("最近登录")
                StudioGroup {
                    loginEvents.forEach { event ->
                        row(
                            ProfileFormatters.formatUserAgent(event.userAgent),
                            subtitle = listOf(
                                ProfileFormatters.loginMethodLabel(event.method),
                                ProfileFormatters.formatDateTime(event.createdAt),
                                event.ip.ifBlank { "IP 未知" },
                            ).joinToString(" · "),
                        )
                    }
                }
            }
        }
    }
}

package xyz.dreaminastudio.feature.auth

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioFill
import xyz.dreaminastudio.core.designsystem.R as DesignR
import xyz.dreaminastudio.core.designsystem.StudioBackButton
import xyz.dreaminastudio.core.designsystem.StudioCheck
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioLogo
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioNote

/** One quiet page: the mark, what this step is, its fields and a black button. */
@Composable
fun AuthScreen(
    viewModel: AuthViewModel,
    modifier: Modifier = Modifier,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val serverConfig by viewModel.serverConfig.collectAsStateWithLifecycle()
    var showServerSheet by remember { mutableStateOf(false) }

    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val focus = LocalFocusManager.current
    val mode = uiState.mode
    val busy = uiState.isSubmitting || uiState.isSendingCode
    val duration = if (motion) 240 else 0
    val fieldEnter = fadeIn(tween(duration)) + expandVertically(tween(duration), expandFrom = Alignment.Top)
    val fieldExit = fadeOut(tween(duration / 2)) + shrinkVertically(tween(duration), shrinkTowards = Alignment.Top)
    val open: (AuthMode) -> Unit = { next ->
        focus.clearFocus()
        viewModel.switchMode(next)
    }
    BackHandler(enabled = mode != AuthMode.LOGIN && !busy) { open(AuthMode.LOGIN) }

    CompositionLocalProvider(LocalStudioFill provides colors.card) { BoxWithConstraints(
        modifier = modifier.fillMaxSize().background(colors.bg).statusBarsPadding().navigationBarsPadding().imePadding(),
    ) {
        val pageHeight = maxHeight
        Column(
            modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).heightIn(min = pageHeight),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(
                modifier = Modifier.widthIn(max = 480.dp).fillMaxWidth().padding(horizontal = StudioMetrics.PageMargin),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Box(Modifier.fillMaxWidth().padding(top = StudioMetrics.TopBarAbove).height(StudioMetrics.RoundButton)) {
                    if (mode != AuthMode.LOGIN) StudioBackButton({ if (!busy) open(AuthMode.LOGIN) })
                }
                Spacer(Modifier.height(if (mode == AuthMode.LOGIN) (pageHeight * 0.1f).coerceAtMost(84.dp) else 12.dp))
                StudioLogo(size = 52.dp)
                Spacer(Modifier.height(16.dp))
                Text(
                    text = when (mode) {
                        AuthMode.LOGIN -> "欢迎回到${stringResource(DesignR.string.product_name)}"
                        AuthMode.REGISTER -> "创建账号"
                        AuthMode.RESET -> "重置密码"
                    },
                    modifier = Modifier.semantics { heading() },
                    style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Normal),
                    color = colors.ink,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(28.dp))

                val message = uiState.errorMessage?.takeIf { it.isNotBlank() } ?: uiState.infoMessage?.takeIf { it.isNotBlank() }
                AnimatedVisibility(visible = message != null, enter = fieldEnter, exit = fieldExit) {
                    StudioNote(
                        text = message.orEmpty(),
                        modifier = Modifier.padding(bottom = 12.dp),
                        tone = if (uiState.errorMessage.isNullOrBlank()) BadgeTone.Neutral else BadgeTone.Danger,
                    )
                }

                AnimatedVisibility(visible = mode == AuthMode.REGISTER, enter = fieldEnter, exit = fieldExit) {
                    DreaminaTextField(
                        value = uiState.name,
                        onValueChange = viewModel::onNameChange,
                        label = "昵称",
                        placeholder = "至少 2 个字符",
                        modifier = Modifier.padding(bottom = 12.dp),
                        enabled = !uiState.isSubmitting,
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next),
                    )
                }

                DreaminaTextField(
                    value = uiState.email,
                    onValueChange = viewModel::onEmailChange,
                    label = "邮箱地址",
                    placeholder = "name@example.com",
                    enabled = !busy,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next),
                )
                Spacer(Modifier.height(12.dp))
                DreaminaTextField(
                    value = uiState.password,
                    onValueChange = viewModel::onPasswordChange,
                    label = if (mode == AuthMode.RESET) "新密码" else "密码",
                    placeholder = if (mode != AuthMode.LOGIN) "至少 8 位字符" else "请输入密码",
                    enabled = !uiState.isSubmitting,
                    trailingIcon = {
                        IconButton(onClick = viewModel::togglePasswordVisibility) {
                            Icon(
                                imageVector = if (uiState.passwordVisible) StudioIcons.VisibilityOff else StudioIcons.Visibility,
                                contentDescription = if (uiState.passwordVisible) "隐藏密码" else "显示密码",
                                modifier = Modifier.size(20.dp),
                                tint = colors.muted,
                            )
                        }
                    },
                    visualTransformation = if (uiState.passwordVisible) VisualTransformation.None else PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Password,
                        imeAction = if (mode == AuthMode.LOGIN && !uiState.mfaRequired) ImeAction.Done else ImeAction.Next,
                    ),
                    keyboardActions = KeyboardActions(
                        onDone = { if (mode == AuthMode.LOGIN && !uiState.mfaRequired) viewModel.submit() },
                    ),
                )

                AnimatedVisibility(visible = mode != AuthMode.LOGIN, enter = fieldEnter, exit = fieldExit) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(top = 12.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        DreaminaTextField(
                            value = uiState.verificationCode,
                            onValueChange = viewModel::onVerificationCodeChange,
                            label = "验证码",
                            placeholder = "6 位数字",
                            modifier = Modifier.weight(1f),
                            enabled = !uiState.isSubmitting,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Done),
                            keyboardActions = KeyboardActions(onDone = { viewModel.submit() }),
                        )
                        DreaminaSecondaryButton(
                            text = when {
                                uiState.isSendingCode -> "发送中"
                                uiState.codeCountdownSeconds > 0 -> "${uiState.codeCountdownSeconds} 秒后重发"
                                else -> "获取验证码"
                            },
                            onClick = viewModel::requestVerificationCode,
                            modifier = Modifier.height(56.dp),
                            enabled = !busy && uiState.codeCountdownSeconds == 0,
                            loading = uiState.isSendingCode,
                        )
                    }
                }

                AnimatedVisibility(visible = mode == AuthMode.LOGIN && uiState.mfaRequired, enter = fieldEnter, exit = fieldExit) {
                    Column(Modifier.padding(top = 12.dp)) {
                        DreaminaTextField(
                            value = uiState.totpCode,
                            onValueChange = viewModel::onTotpCodeChange,
                            label = "两步验证码或恢复码",
                            placeholder = "6 位数字或恢复码",
                            supportingText = "这个账号开启了两步验证，请输入验证器应用里的 6 位数字，或一个备用恢复码。",
                            enabled = !uiState.isSubmitting,
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                            keyboardActions = KeyboardActions(onDone = { viewModel.submit() }),
                        )
                        AuthLink("换个账号登录", viewModel::cancelMfaStep, Modifier.align(Alignment.End))
                    }
                }

                if (mode == AuthMode.LOGIN) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Row(
                            modifier = Modifier.height(48.dp).clip(CircleShape).toggleable(
                                value = uiState.rememberPassword,
                                enabled = !uiState.isSubmitting,
                                role = Role.Checkbox,
                                onValueChange = viewModel::onRememberPasswordChange,
                            ).padding(horizontal = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(9.dp),
                        ) {
                            StudioCheck(uiState.rememberPassword)
                            Text("记住密码", style = MaterialTheme.typography.bodyMedium, color = colors.ink)
                        }
                        Spacer(Modifier.weight(1f))
                        AuthLink("忘记密码", { open(AuthMode.RESET) }, enabled = !uiState.isSubmitting)
                    }
                }

                Spacer(Modifier.height(if (mode == AuthMode.LOGIN) 10.dp else 20.dp))
                DreaminaPrimaryButton(
                    text = when {
                        mode == AuthMode.LOGIN && uiState.isSubmitting -> "正在登录…"
                        mode == AuthMode.LOGIN && uiState.mfaRequired -> "验证并登录"
                        mode == AuthMode.LOGIN -> "登录"
                        mode == AuthMode.REGISTER -> if (uiState.isSubmitting) "正在注册…" else "完成注册"
                        else -> if (uiState.isSubmitting) "正在重置…" else "重置密码"
                    },
                    onClick = viewModel::submit,
                    modifier = Modifier.fillMaxWidth(),
                    loading = uiState.isSubmitting,
                )
                if (mode == AuthMode.LOGIN) {
                    Spacer(Modifier.height(10.dp))
                    DreaminaSecondaryButton(
                        text = "注册新账号",
                        onClick = { open(AuthMode.REGISTER) },
                        modifier = Modifier.fillMaxWidth(),
                        enabled = !uiState.isSubmitting,
                    )
                }
            }

            AuthLink(
                text = serverConfig.apiBaseUrl,
                onClick = { showServerSheet = true },
                modifier = Modifier.padding(top = 24.dp, bottom = 6.dp).semantics { contentDescription = "切换服务器" },
                enabled = !busy,
            )
        }
    } }

    if (showServerSheet) {
        ServerConfigBottomSheet(
            currentConfig = serverConfig,
            onProbe = viewModel::probeServer,
            onSave = viewModel::saveServerConfig,
            onDismiss = { showServerSheet = false },
        )
    }
}

@Composable
private fun AuthLink(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true) {
    Text(
        text = text,
        modifier = modifier.clip(CircleShape).clickable(enabled = enabled, onClick = onClick).padding(horizontal = 12.dp, vertical = 12.dp),
        style = MaterialTheme.typography.bodyMedium,
        color = DreaminaTheme.colors.muted,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
}

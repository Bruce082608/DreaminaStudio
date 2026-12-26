package xyz.dreaminastudio.feature.auth

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.snap
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ime
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import xyz.dreaminastudio.core.designsystem.studioEntrance
import xyz.dreaminastudio.core.designsystem.studioPulse
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.Email
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme

@Composable
fun AuthScreen(
    viewModel: AuthViewModel,
    modifier: Modifier = Modifier,
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val serverConfig by viewModel.serverConfig.collectAsStateWithLifecycle()
    var showServerSheet by remember { mutableStateOf(false) }

    val colors = DreaminaTheme.colors
    val scrollState = rememberScrollState()
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val focus = LocalFocusManager.current
    val editing = WindowInsets.ime.getBottom(LocalDensity.current) > 0
    val duration = if (motion) 380 else 0
    val fieldEnter = fadeIn(tween(duration)) + expandVertically(tween(duration), expandFrom = Alignment.Top)
    val fieldExit = fadeOut(tween(duration / 2)) + shrinkVertically(tween(duration), shrinkTowards = Alignment.Top)

    BoxWithConstraints(
        modifier = modifier.fillMaxSize().background(colors.surface.copy(alpha = 1f)),
    ) {
        val compact = uiState.mode != AuthMode.LOGIN || uiState.mfaRequired
        val extra = if (compact) 152.dp else 40.dp
        val coverHeight by animateDpAsState(
            targetValue = (maxHeight - 384.dp - extra).coerceIn(238.dp, 560.dp),
            animationSpec = if (motion) tween(duration) else snap(),
            label = "authCoverHeight",
        )
        Column(
            modifier = Modifier
                .fillMaxSize()
                .imePadding()
                .navigationBarsPadding()
                .verticalScroll(scrollState),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            AuthScene(
                mode = uiState.mode,
                scroll = scrollState,
                editing = editing || showServerSheet,
                modifier = Modifier.fillMaxWidth().height(coverHeight),
            )

            Column(
                modifier = Modifier.widthIn(max = 500.dp).fillMaxWidth().padding(horizontal = 24.dp),
            ) {
                if (uiState.mode == AuthMode.RESET) {
                    TextButton(
                        enabled = !uiState.isSubmitting && !uiState.isSendingCode,
                        onClick = { focus.clearFocus(); viewModel.switchMode(AuthMode.LOGIN) },
                    ) { Text("返回登录") }
                } else DreaminaSegmentedControl(
                    options = listOf(AuthMode.LOGIN, AuthMode.REGISTER),
                    selected = uiState.mode,
                    label = { it.label },
                    onSelect = { mode ->
                        if (mode != uiState.mode && !uiState.isSubmitting) {
                            focus.clearFocus()
                            viewModel.switchMode(mode)
                        }
                    },
                    modifier = Modifier.fillMaxWidth().studioEntrance(80),
                )

                Spacer(modifier = Modifier.height(16.dp))

                // Crisp animated error & info banners
                val bannerState: Pair<Boolean, String>? = when {
                    !uiState.errorMessage.isNullOrBlank() -> true to uiState.errorMessage.orEmpty()
                    !uiState.infoMessage.isNullOrBlank() -> false to uiState.infoMessage.orEmpty()
                    else -> null
                }
                AnimatedContent(
                    targetState = bannerState,
                    transitionSpec = {
                        fieldEnter togetherWith fieldExit
                    },
                    label = "authFeedbackBanner",
                ) { state ->
                    if (state != null) {
                        val (isError, text) = state
                        Surface(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(bottom = 14.dp),
                            shape = RoundedCornerShape(12.dp),
                            color = if (isError) colors.dangerSoft else colors.brandSoft,
                            border = BorderStroke(1.dp, if (isError) colors.dangerLine else colors.brandLine),
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Icon(
                                    imageVector = if (isError) Icons.Outlined.ErrorOutline else Icons.Outlined.Info,
                                    contentDescription = null,
                                    modifier = Modifier.size(18.dp),
                                    tint = if (isError) colors.dangerInk else colors.brandInk,
                                )
                                Text(
                                    text = text,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = if (isError) colors.dangerInk else colors.brandInk,
                                )
                            }
                        }
                    }
                }

                AnimatedVisibility(
                    visible = uiState.mode == AuthMode.REGISTER,
                    enter = fieldEnter,
                    exit = fieldExit,
                ) {
                    Column {
                        DreaminaTextField(
                            value = uiState.name,
                            onValueChange = viewModel::onNameChange,
                            label = "昵称",
                            placeholder = "至少 2 个字符",
                            enabled = !uiState.isSubmitting,
                            leadingIcon = {
                                Icon(
                                    imageVector = Icons.Outlined.Person,
                                    contentDescription = null,
                                    tint = colors.muted,
                                )
                            },
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next),
                        )
                        Spacer(modifier = Modifier.height(12.dp))
                    }
                }

                DreaminaTextField(
                    modifier = Modifier.studioEntrance(125),
                    value = uiState.email,
                    onValueChange = viewModel::onEmailChange,
                    label = "邮箱地址",
                    placeholder = "name@example.com",
                    enabled = !uiState.isSubmitting && !uiState.isSendingCode,
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Outlined.Email,
                            contentDescription = null,
                            tint = colors.muted,
                        )
                    },
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Email,
                        imeAction = ImeAction.Next,
                    ),
                )

                Spacer(modifier = Modifier.height(12.dp))

                DreaminaTextField(
                    modifier = Modifier.studioEntrance(170),
                    value = uiState.password,
                    onValueChange = viewModel::onPasswordChange,
                    label = if (uiState.mode == AuthMode.RESET) "新密码" else "密码",
                    placeholder = if (uiState.mode != AuthMode.LOGIN) "至少 8 位字符" else "请输入密码",
                    enabled = !uiState.isSubmitting,
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Outlined.Lock,
                            contentDescription = null,
                            tint = colors.muted,
                        )
                    },
                    trailingIcon = {
                        IconButton(onClick = viewModel::togglePasswordVisibility) {
                            Icon(
                                imageVector = if (uiState.passwordVisible) {
                                    Icons.Outlined.VisibilityOff
                                } else {
                                    Icons.Outlined.Visibility
                                },
                                contentDescription = if (uiState.passwordVisible) "隐藏密码" else "显示密码",
                                tint = colors.muted,
                            )
                        }
                    },
                    visualTransformation = if (uiState.passwordVisible) {
                        VisualTransformation.None
                    } else {
                        PasswordVisualTransformation()
                    },
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Password,
                        imeAction = if (uiState.mode == AuthMode.LOGIN && !uiState.mfaRequired) {
                            ImeAction.Done
                        } else {
                            ImeAction.Next
                        },
                    ),
                    keyboardActions = KeyboardActions(
                        onDone = {
                            if (uiState.mode == AuthMode.LOGIN && !uiState.mfaRequired) {
                                viewModel.submit()
                            }
                        },
                    ),
                )

                if (uiState.mode == AuthMode.LOGIN) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(
                            modifier = Modifier.height(48.dp).toggleable(
                                value = uiState.rememberPassword,
                                enabled = !uiState.isSubmitting,
                                role = Role.Checkbox,
                                onValueChange = viewModel::onRememberPasswordChange,
                            ),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(checked = uiState.rememberPassword, onCheckedChange = null)
                            Spacer(Modifier.width(8.dp))
                            Text("记住密码", style = MaterialTheme.typography.bodyMedium)
                        }
                        TextButton(
                            enabled = !uiState.isSubmitting,
                            onClick = { focus.clearFocus(); viewModel.switchMode(AuthMode.RESET) },
                        ) { Text("忘记密码") }
                    }
                }

                AnimatedVisibility(
                    visible = uiState.mode != AuthMode.LOGIN,
                    enter = fieldEnter,
                    exit = fieldExit,
                ) {
                    Column {
                        Spacer(modifier = Modifier.height(12.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            verticalAlignment = Alignment.Top,
                        ) {
                            DreaminaTextField(
                                value = uiState.verificationCode,
                                onValueChange = viewModel::onVerificationCodeChange,
                                label = "验证码",
                                placeholder = "6 位数字",
                                modifier = Modifier.weight(1f),
                                enabled = !uiState.isSubmitting,
                                keyboardOptions = KeyboardOptions(
                                    keyboardType = KeyboardType.Number,
                                    imeAction = ImeAction.Done,
                                ),
                                keyboardActions = KeyboardActions(onDone = { viewModel.submit() }),
                            )

                            DreaminaSecondaryButton(
                                text = when {
                                    uiState.isSendingCode -> "发送中"
                                    uiState.codeCountdownSeconds > 0 -> "${uiState.codeCountdownSeconds}s"
                                    else -> "获取验证码"
                                },
                                onClick = viewModel::requestVerificationCode,
                                modifier = Modifier
                                    .padding(top = 6.dp)
                                    .height(54.dp),
                                enabled = !uiState.isSendingCode && uiState.codeCountdownSeconds == 0 && !uiState.isSubmitting,
                                loading = uiState.isSendingCode,
                            )
                        }
                    }
                }

                // Inline 2FA TOTP step when backend responds with X-MFA-Required
                AnimatedContent(
                    targetState = uiState.mode == AuthMode.LOGIN && uiState.mfaRequired,
                    transitionSpec = {
                        fieldEnter togetherWith fieldExit
                    },
                    label = "authMfaTransition",
                ) { showMfa ->
                    if (showMfa) {
                        Column(modifier = Modifier.padding(top = 14.dp)) {
                            Surface(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(12.dp),
                                color = colors.warmSoft,
                                border = BorderStroke(1.dp, colors.warmLine),
                            ) {
                                Column(modifier = Modifier.padding(12.dp)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                    ) {
                                        Icon(
                                            imageVector = Icons.Outlined.Shield,
                                            contentDescription = null,
                                            modifier = Modifier.size(16.dp),
                                            tint = colors.warmInk,
                                        )
                                        Text(
                                            text = "已开启两步验证（2FA）",
                                            style = MaterialTheme.typography.titleSmall,
                                            color = colors.warmInk,
                                        )
                                    }
                                    Spacer(modifier = Modifier.height(4.dp))
                                    Text(
                                        text = "请输入验证器应用中的 6 位动态数字，或输入备用恢复码",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = colors.warmInk,
                                    )
                                }
                            }

                            Spacer(modifier = Modifier.height(10.dp))

                            DreaminaTextField(
                                value = uiState.totpCode,
                                onValueChange = viewModel::onTotpCodeChange,
                                label = "两步验证码 / 恢复码",
                                placeholder = "6 位数字或恢复码",
                                enabled = !uiState.isSubmitting,
                                leadingIcon = {
                                    Icon(
                                        imageVector = Icons.Outlined.Shield,
                                        contentDescription = null,
                                        tint = colors.muted,
                                    )
                                },
                                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                                keyboardActions = KeyboardActions(onDone = { viewModel.submit() }),
                            )

                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.End,
                            ) {
                                TextButton(onClick = viewModel::cancelMfaStep) {
                                    Text(
                                        text = "取消两步验证",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = colors.muted,
                                    )
                                }
                            }
                        }
                    }
                }

                Spacer(modifier = Modifier.height(if (uiState.mode == AuthMode.LOGIN) 8.dp else 20.dp))

                DreaminaPrimaryButton(
                    text = when {
                        uiState.isSubmitting && uiState.mode == AuthMode.LOGIN -> "正在登录…"
                        uiState.isSubmitting && uiState.mode == AuthMode.REGISTER -> "正在注册…"
                        uiState.mode == AuthMode.LOGIN && uiState.mfaRequired -> "验证并登录"
                        uiState.mode == AuthMode.LOGIN -> "登录工作台"
                        uiState.mode == AuthMode.RESET -> if (uiState.isSubmitting) "正在重置…" else "重置密码"
                        else -> "完成注册"
                    },
                    onClick = viewModel::submit,
                    modifier = Modifier.fillMaxWidth().height(54.dp).studioEntrance(215).studioPulse(uiState.mode),
                    loading = uiState.isSubmitting,
                )
            }

            TextButton(
                enabled = !uiState.isSubmitting && !uiState.isSendingCode,
                onClick = { showServerSheet = true },
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp).studioEntrance(255),
            ) {
                Icon(Icons.Outlined.Dns, contentDescription = "切换服务器", tint = colors.muted, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(8.dp))
                Text(
                    text = serverConfig.apiBaseUrl,
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }

    if (showServerSheet) {
        ServerConfigBottomSheet(
            currentConfig = serverConfig,
            onProbe = viewModel::probeServer,
            onSave = viewModel::saveServerConfig,
            onDismiss = { showServerSheet = false },
        )
    }
}

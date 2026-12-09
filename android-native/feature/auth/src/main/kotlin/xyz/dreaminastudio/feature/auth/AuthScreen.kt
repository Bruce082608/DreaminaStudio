package xyz.dreaminastudio.feature.auth

import android.os.Build
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.Email
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Key
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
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
import androidx.compose.ui.draw.blur
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import xyz.dreaminastudio.core.designsystem.DreaminaAuthWallpaperRes
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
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

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(colors.bg),
    ) {
        AuthCinemaBackdrop(
            isDark = colors.isDark,
            glowPrimary = colors.ambientGlowPrimary,
            glowSecondary = colors.ambientGlowSecondary,
            modifier = Modifier.fillMaxSize(),
        )

        Column(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .navigationBarsPadding()
                .imePadding()
                .verticalScroll(scrollState)
                .padding(horizontal = 20.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            // Top bar with frosted glass brand emblem and Server pill
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    DreaminaGlassCard(
                        shape = RoundedCornerShape(13.dp),
                        containerColor = colors.glassSurfaceStrong,
                        contentPadding = PaddingValues(9.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(22.dp)
                                .background(
                                    brush = Brush.linearGradient(
                                        colors = listOf(
                                            colors.ambientGlowPrimary,
                                            colors.ambientGlowSecondary,
                                        ),
                                    ),
                                    shape = RoundedCornerShape(7.dp),
                                ),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.AutoAwesome,
                                contentDescription = null,
                                modifier = Modifier.size(14.dp),
                                tint = Color.White,
                            )
                        }
                    }
                    Column(modifier = Modifier.weight(1f, fill = false)) {
                        DreaminaShimmerText(
                            text = "Dreamina Studio",
                            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                            baseColor = colors.ink,
                            highlightColor = colors.brandInk,
                        )
                        Text(
                            text = "即梦影视创作工作台",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }

                Spacer(modifier = Modifier.width(10.dp))

                DreaminaGlassCard(
                    onClick = { showServerSheet = true },
                    shape = CircleShape,
                    containerColor = colors.glassSurfaceStrong,
                    contentPadding = PaddingValues(horizontal = 13.dp, vertical = 8.dp),
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Dns,
                            contentDescription = "服务器设置",
                            modifier = Modifier.size(15.dp),
                            tint = colors.brandInk,
                        )
                        Text(
                            text = "服务器",
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = colors.ink,
                        )
                    }
                }
            }

            Spacer(modifier = Modifier.height(24.dp))

            // Main frosted glass auth container
            DreaminaGlassCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(26.dp),
                containerColor = colors.glassSurfaceStrong,
                contentPadding = PaddingValues(22.dp),
            ) {
                AnimatedContent(
                    targetState = uiState.mode,
                    transitionSpec = {
                        (fadeIn(tween(220)) + slideInVertically(tween(220)) { it / 8 }) togetherWith
                            fadeOut(tween(140))
                    },
                    label = "authHeaderTransition",
                ) { mode ->
                    Column {
                        Text(
                            text = if (mode == AuthMode.LOGIN) "欢迎回来" else "创建工作台账号",
                            style = MaterialTheme.typography.headlineSmall,
                            color = colors.ink,
                        )
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(
                            text = if (mode == AuthMode.LOGIN) {
                                "登录以同步你的即梦灵感、分镜任务与积分资产"
                            } else {
                                "使用邮箱验证快速注册，新账号赠送首次创作积分"
                            },
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                    }
                }

                Spacer(modifier = Modifier.height(18.dp))

                // Animated Segmented Control for 登录 / 注册
                DreaminaSegmentedControl(
                    options = AuthMode.entries,
                    selected = uiState.mode,
                    label = { it.label },
                    onSelect = viewModel::switchMode,
                    modifier = Modifier.fillMaxWidth(),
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
                        (fadeIn(tween(200)) + expandVertically(tween(200))) togetherWith
                            (fadeOut(tween(150)) + shrinkVertically(tween(150)))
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
                    enter = fadeIn(tween(200)) + expandVertically(tween(200)),
                    exit = fadeOut(tween(150)) + shrinkVertically(tween(150)),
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
                    value = uiState.email,
                    onValueChange = viewModel::onEmailChange,
                    label = "邮箱地址",
                    placeholder = "name@example.com",
                    enabled = !uiState.isSubmitting,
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
                    value = uiState.password,
                    onValueChange = viewModel::onPasswordChange,
                    label = "密码",
                    placeholder = if (uiState.mode == AuthMode.REGISTER) "至少 8 位字符" else "请输入密码",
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

                // Register email verification step
                AnimatedVisibility(
                    visible = uiState.mode == AuthMode.REGISTER,
                    enter = fadeIn(tween(200)) + expandVertically(tween(200)),
                    exit = fadeOut(tween(150)) + shrinkVertically(tween(150)),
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
                                label = "邮箱验证码",
                                placeholder = "6 位数字",
                                modifier = Modifier.weight(1f),
                                enabled = !uiState.isSubmitting,
                                leadingIcon = {
                                    Icon(
                                        imageVector = Icons.Outlined.Key,
                                        contentDescription = null,
                                        tint = colors.muted,
                                    )
                                },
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
                        (fadeIn(tween(220)) + expandVertically(tween(220))) togetherWith
                            (fadeOut(tween(160)) + shrinkVertically(tween(160)))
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

                Spacer(modifier = Modifier.height(20.dp))

                DreaminaPrimaryButton(
                    text = when {
                        uiState.isSubmitting && uiState.mode == AuthMode.LOGIN -> "正在登录…"
                        uiState.isSubmitting && uiState.mode == AuthMode.REGISTER -> "正在注册…"
                        uiState.mode == AuthMode.LOGIN && uiState.mfaRequired -> "验证并登录"
                        uiState.mode == AuthMode.LOGIN -> "登录工作台"
                        else -> "完成注册"
                    },
                    onClick = viewModel::submit,
                    modifier = Modifier.fillMaxWidth(),
                    loading = uiState.isSubmitting,
                )
            }

            Spacer(modifier = Modifier.height(16.dp))

            // Frosted footer server hint
            Box(
                modifier = Modifier.fillMaxWidth(),
                contentAlignment = Alignment.Center,
            ) {
                DreaminaGlassCard(
                    onClick = { showServerSheet = true },
                    shape = CircleShape,
                    containerColor = colors.glassSurface,
                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 7.dp),
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.Center,
                    ) {
                        Text(
                            text = "当前节点：",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                        Spacer(modifier = Modifier.width(2.dp))
                        Text(
                            text = serverConfig.apiBaseUrl,
                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                            color = colors.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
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

@Composable
private fun AuthCinemaBackdrop(
    isDark: Boolean,
    glowPrimary: Color,
    glowSecondary: Color,
    modifier: Modifier = Modifier,
) {
    val blurModifier = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        Modifier.blur(10.dp)
    } else {
        Modifier
    }

    val veilBrush = if (isDark) {
        Brush.verticalGradient(
            0.0f to Color(0xFF09090D).copy(alpha = 0.68f),
            0.46f to Color(0xFF0E0F15).copy(alpha = 0.54f),
            1.0f to Color(0xFF08080C).copy(alpha = 0.84f),
        )
    } else {
        Brush.verticalGradient(
            0.0f to Color(0xFFFAFAFE).copy(alpha = 0.72f),
            0.46f to Color(0xFFF3F4FB).copy(alpha = 0.62f),
            1.0f to Color(0xFFF7F7FC).copy(alpha = 0.82f),
        )
    }

    Box(modifier = modifier) {
        Image(
            painter = painterResource(id = DreaminaAuthWallpaperRes),
            contentDescription = null,
            contentScale = ContentScale.Crop,
            modifier = Modifier
                .fillMaxSize()
                .then(blurModifier),
        )
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(veilBrush),
        )
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.radialGradient(
                        colors = listOf(
                            glowPrimary.copy(alpha = if (isDark) 0.16f else 0.12f),
                            glowSecondary.copy(alpha = if (isDark) 0.06f else 0.06f),
                            Color.Transparent,
                        ),
                        center = Offset(220f, 260f),
                        radius = 900f,
                    ),
                ),
        )
    }
}

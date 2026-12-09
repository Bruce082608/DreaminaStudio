package xyz.dreaminastudio.feature.profile

import android.content.Intent
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.BrightnessAuto
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.DarkMode
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.LightMode
import androidx.compose.material.icons.outlined.Palette
import androidx.compose.material.icons.outlined.Pets
import androidx.compose.material.icons.outlined.PhotoLibrary
import androidx.compose.material.icons.outlined.RestartAlt
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaHomeHeroRes
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.StudioPalette
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.core.model.WallpaperPreset
import kotlin.math.roundToInt

/**
 * Interactive Frosted Studio customization sheet allowing live tuning of
 * Light/Dark/System mode, 6 studio color palettes, Android 12+ dynamic color,
 * ambient wallpaper presets & custom photo picker, blur/glass sliders,
 * motion shimmer effects, and the workspace companion pet.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppearanceStudioSheet(
    appearance: AppearanceSettings,
    onUpdateAppearance: (AppearanceSettings) -> Unit,
    onSelectTheme: (ThemeMode) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val haptic = LocalHapticFeedback.current

    val wallpaperPickerLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickVisualMedia(),
    ) { uri ->
        if (uri != null) {
            runCatching {
                context.contentResolver.takePersistableUriPermission(
                    uri,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION,
                )
            }
            onUpdateAppearance(
                appearance.copy(
                    wallpaperPreset = WallpaperPreset.CUSTOM,
                    customWallpaperUri = uri.toString(),
                ),
            )
        }
    }

    val themeOptions = remember {
        listOf(ThemeMode.LIGHT, ThemeMode.DARK, ThemeMode.SYSTEM)
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "外观与壁纸工坊",
        subtitle = "实时调节明暗氛围、工作室色板与毛玻璃通透质感",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            // 1. 明暗模式
            StudioSectionHeader(
                title = "明暗模式",
                badgeText = appearance.themeMode.label,
            )
            DreaminaSegmentedControl(
                options = themeOptions,
                selected = appearance.themeMode,
                label = { it.label },
                onSelect = { mode ->
                    onSelectTheme(mode)
                    onUpdateAppearance(appearance.copy(themeMode = mode))
                },
                icon = { mode ->
                    val icon = when (mode) {
                        ThemeMode.LIGHT -> Icons.Outlined.LightMode
                        ThemeMode.DARK -> Icons.Outlined.DarkMode
                        ThemeMode.SYSTEM -> Icons.Outlined.BrightnessAuto
                    }
                    Icon(
                        imageVector = icon,
                        contentDescription = null,
                        modifier = Modifier.size(15.dp),
                    )
                },
                modifier = Modifier.fillMaxWidth(),
            )

            // 2. 6 套工作室色板 + Android 12+ 动态取色
            StudioSectionHeader(
                title = "工作室色板",
                badgeText = if (appearance.useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    "系统取色"
                } else {
                    appearance.palette.label
                },
            )

            DreaminaGlassCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                containerColor = colors.surfaceSoft,
                contentPadding = PaddingValues(14.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    StudioPalette.entries.chunked(3).forEach { rowPalettes ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            rowPalettes.forEach { palette ->
                                val selected = !appearance.useDynamicColor && appearance.palette == palette
                                PaletteSwatchCell(
                                    palette = palette,
                                    selected = selected,
                                    dimmed = appearance.useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S,
                                    onClick = {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                        onUpdateAppearance(
                                            appearance.copy(
                                                palette = palette,
                                                useDynamicColor = false,
                                            ),
                                        )
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }

                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                        HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                        StudioToggleRow(
                            icon = Icons.Outlined.Palette,
                            title = "跟随系统壁纸取色",
                            subtitle = "Android 12+ Material You 动态主题色",
                            checked = appearance.useDynamicColor,
                            onCheckedChange = { enabled ->
                                onUpdateAppearance(appearance.copy(useDynamicColor = enabled))
                            },
                        )
                    }
                }
            }

            // 3. 背景氛围与自定义壁纸 + 模糊度 / 通透度滑块
            StudioSectionHeader(
                title = "背景氛围与自定义壁纸",
                badgeText = appearance.wallpaperPreset.label,
            )

            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                WallpaperPreset.entries.chunked(2).forEach { rowPresets ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        rowPresets.forEach { preset ->
                            WallpaperPresetTile(
                                preset = preset,
                                selected = appearance.wallpaperPreset == preset,
                                customWallpaperUri = appearance.customWallpaperUri,
                                onClick = {
                                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    onUpdateAppearance(appearance.copy(wallpaperPreset = preset))
                                    if (preset == WallpaperPreset.CUSTOM && appearance.customWallpaperUri.isBlank()) {
                                        wallpaperPickerLauncher.launch(
                                            PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                                        )
                                    }
                                },
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }
                }
            }

            // Photo Picker Button for Custom Wallpaper
            DreaminaSecondaryButton(
                text = if (appearance.customWallpaperUri.isBlank()) {
                    "从相册选择自定义壁纸"
                } else {
                    "更换自定义壁纸图片"
                },
                onClick = {
                    wallpaperPickerLauncher.launch(
                        PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly),
                    )
                },
                modifier = Modifier.fillMaxWidth(),
                containerColor = colors.surfaceSoft,
                borderColor = if (appearance.wallpaperPreset == WallpaperPreset.CUSTOM) colors.brandLine else colors.line,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.PhotoLibrary,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                        tint = colors.brandInk,
                    )
                },
            )

            // Blur & Glass Opacity Sliders
            DreaminaGlassCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                containerColor = colors.surfaceSoft,
                contentPadding = PaddingValues(14.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    StudioSliderItem(
                        label = "背景模糊度",
                        valueLabel = "${appearance.wallpaperBlurDp.roundToInt()} dp",
                        helperText = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                            "调节壁纸与流光背景的高斯景深柔化程度"
                        } else {
                            "当前系统版本不支持实时高斯模糊，仅保存偏好值"
                        },
                        value = appearance.wallpaperBlurDp.coerceIn(0f, 32f),
                        valueRange = 0f..32f,
                        onValueChange = { nextBlur ->
                            onUpdateAppearance(appearance.copy(wallpaperBlurDp = nextBlur))
                        },
                    )

                    HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)

                    StudioSliderItem(
                        label = "毛玻璃通透度",
                        valueLabel = "${(appearance.glassOpacity.coerceIn(0.55f, 0.96f) * 100).roundToInt()}%",
                        helperText = "数值越低背景越通透，越高卡片对比度越强",
                        value = appearance.glassOpacity.coerceIn(0.55f, 0.96f),
                        valueRange = 0.55f..0.96f,
                        onValueChange = { nextOpacity ->
                            onUpdateAppearance(appearance.copy(glassOpacity = nextOpacity))
                        },
                    )
                }
            }

            // 4. 微动效与陪伴
            StudioSectionHeader(
                title = "微动效与陪伴",
                badgeText = null,
            )

            DreaminaGlassCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                containerColor = colors.surfaceSoft,
                contentPadding = PaddingValues(14.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    StudioToggleRow(
                        icon = Icons.Outlined.AutoAwesome,
                        title = "精致文字扫光与动效",
                        subtitle = "标题流光扫光、柔和背景漂移与微交互动效",
                        checked = appearance.enableMotionEffects,
                        onCheckedChange = { enabled ->
                            onUpdateAppearance(appearance.copy(enableMotionEffects = enabled))
                        },
                    )

                    HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)

                    StudioToggleRow(
                        icon = Icons.Outlined.Pets,
                        title = "工作台陪伴小猫",
                        subtitle = "在工作台角落展示可互动小猫伙伴",
                        checked = appearance.showWorkspacePet,
                        onCheckedChange = { enabled ->
                            onUpdateAppearance(appearance.copy(showWorkspacePet = enabled))
                        },
                    )
                }
            }

            if (appearance != AppearanceSettings()) {
                DreaminaSecondaryButton(
                    text = "恢复默认工作室外观",
                    onClick = {
                        val defaults = AppearanceSettings()
                        onSelectTheme(defaults.themeMode)
                        onUpdateAppearance(defaults)
                    },
                    modifier = Modifier.fillMaxWidth(),
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Outlined.RestartAlt,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                    },
                )
            }

            Spacer(modifier = Modifier.height(8.dp))
        }
    }
}

@Composable
private fun StudioSectionHeader(
    title: String,
    badgeText: String?,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleSmall,
            color = colors.ink,
        )
        if (!badgeText.isNullOrBlank()) {
            DreaminaStatusBadge(text = badgeText, tone = BadgeTone.Brand)
        }
    }
}

@Composable
private fun PaletteSwatchCell(
    palette: StudioPalette,
    selected: Boolean,
    dimmed: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val primaryColor = Color(if (colors.isDark) palette.darkAccentHex else palette.lightAccentHex)
    val glowColor = Color(palette.secondaryGlowHex)

    val ringScale by animateFloatAsState(
        targetValue = if (selected) 1.04f else 1f,
        animationSpec = spring(dampingRatio = 0.68f, stiffness = 460f),
        label = "paletteSwatchScale",
    )
    val containerColor by animateColorAsState(
        targetValue = if (selected) colors.brandSoft else colors.surface,
        animationSpec = tween(180),
        label = "paletteCellBg",
    )
    val borderColor by animateColorAsState(
        targetValue = if (selected) primaryColor else colors.lineSoft,
        animationSpec = tween(180),
        label = "paletteCellBorder",
    )

    Surface(
        onClick = onClick,
        modifier = modifier
            .tactilePress()
            .graphicsLayer {
                alpha = if (dimmed) 0.62f else 1f
            },
        shape = RoundedCornerShape(14.dp),
        color = containerColor,
        border = BorderStroke(if (selected) 1.5.dp else 1.dp, borderColor),
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 10.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(38.dp)
                    .graphicsLayer {
                        scaleX = ringScale
                        scaleY = ringScale
                    },
                contentAlignment = Alignment.Center,
            ) {
                if (selected) {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .border(2.dp, primaryColor, CircleShape),
                    )
                }
                Box(
                    modifier = Modifier
                        .size(if (selected) 30.dp else 32.dp)
                        .clip(CircleShape)
                        .background(
                            Brush.linearGradient(
                                colors = listOf(primaryColor, glowColor),
                            ),
                        )
                        .border(1.dp, Color.White.copy(alpha = 0.45f), CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    androidx.compose.animation.AnimatedVisibility(
                        visible = selected,
                        enter = fadeIn(tween(160)) + scaleIn(initialScale = 0.6f, animationSpec = tween(160)),
                        exit = fadeOut(tween(120)) + scaleOut(targetScale = 0.6f, animationSpec = tween(120)),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Check,
                            contentDescription = "已选中",
                            modifier = Modifier.size(16.dp),
                            tint = Color.White,
                        )
                    }
                }
            }

            Text(
                text = palette.label,
                style = MaterialTheme.typography.labelMedium.copy(
                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                ),
                color = if (selected) colors.ink else colors.muted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun WallpaperPresetTile(
    preset: WallpaperPreset,
    selected: Boolean,
    customWallpaperUri: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val borderColor by animateColorAsState(
        targetValue = if (selected) colors.brand else colors.line,
        animationSpec = tween(180),
        label = "wallpaperTileBorder",
    )
    val bgColor by animateColorAsState(
        targetValue = if (selected) colors.brandSoft else colors.surface,
        animationSpec = tween(180),
        label = "wallpaperTileBg",
    )

    Surface(
        onClick = onClick,
        modifier = modifier.tactilePress(),
        shape = RoundedCornerShape(14.dp),
        color = bgColor,
        border = BorderStroke(if (selected) 1.5.dp else 1.dp, borderColor),
    ) {
        Row(
            modifier = Modifier.padding(10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .border(1.dp, colors.glassHighlight, RoundedCornerShape(10.dp)),
                contentAlignment = Alignment.Center,
            ) {
                when (preset) {
                    WallpaperPreset.AURORA_LIGHT -> {
                        Canvas(
                            modifier = Modifier
                                .fillMaxSize()
                                .background(if (colors.isDark) Color(0xFF141521) else Color(0xFFF6F6FC)),
                        ) {
                            drawCircle(
                                brush = Brush.radialGradient(
                                    listOf(colors.ambientGlowPrimary.copy(alpha = 0.55f), Color.Transparent),
                                    center = Offset(size.width * 0.25f, size.height * 0.25f),
                                    radius = size.maxDimension * 0.8f,
                                ),
                            )
                            drawCircle(
                                brush = Brush.radialGradient(
                                    listOf(colors.ambientGlowSecondary.copy(alpha = 0.50f), Color.Transparent),
                                    center = Offset(size.width * 0.82f, size.height * 0.82f),
                                    radius = size.maxDimension * 0.7f,
                                ),
                            )
                        }
                    }

                    WallpaperPreset.CINEMA_HERO -> {
                        Image(
                            painter = painterResource(id = DreaminaHomeHeroRes),
                            contentDescription = null,
                            contentScale = ContentScale.Crop,
                            modifier = Modifier.fillMaxSize(),
                        )
                    }

                    WallpaperPreset.PURE_MINIMAL -> {
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .background(if (colors.isDark) Color(0xFF181817) else Color(0xFFF6F6F4)),
                        )
                    }

                    WallpaperPreset.CUSTOM -> {
                        if (customWallpaperUri.isNotBlank()) {
                            AsyncImage(
                                model = customWallpaperUri,
                                contentDescription = null,
                                contentScale = ContentScale.Crop,
                                modifier = Modifier.fillMaxSize(),
                            )
                        } else {
                            Box(
                                modifier = Modifier
                                    .fillMaxSize()
                                    .background(colors.surfaceSubtle),
                                contentAlignment = Alignment.Center,
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.Image,
                                    contentDescription = null,
                                    modifier = Modifier.size(18.dp),
                                    tint = colors.muted,
                                )
                            }
                        }
                    }
                }
            }

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = preset.label,
                    style = MaterialTheme.typography.labelLarge.copy(
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                    ),
                    color = if (selected) colors.brandInk else colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = when (preset) {
                        WallpaperPreset.AURORA_LIGHT -> "柔光渐变"
                        WallpaperPreset.CINEMA_HERO -> "置景片场"
                        WallpaperPreset.PURE_MINIMAL -> "纯净无扰"
                        WallpaperPreset.CUSTOM -> if (customWallpaperUri.isNotBlank()) "已选图" else "相册选图"
                    },
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun StudioSliderItem(
    label: String,
    valueLabel: String,
    helperText: String,
    value: Float,
    valueRange: ClosedFloatingPointRange<Float>,
    onValueChange: (Float) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Column {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.titleSmall,
                color = colors.ink,
            )
            Surface(
                shape = CircleShape,
                color = colors.brandSoft,
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Text(
                    text = valueLabel,
                    modifier = Modifier.padding(horizontal = 9.dp, vertical = 3.dp),
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.brandInk,
                )
            }
        }
        Spacer(modifier = Modifier.height(2.dp))
        Text(
            text = helperText,
            style = MaterialTheme.typography.labelSmall,
            color = colors.muted,
        )
        Slider(
            value = value,
            onValueChange = onValueChange,
            valueRange = valueRange,
            colors = SliderDefaults.colors(
                thumbColor = colors.brand,
                activeTrackColor = colors.brand,
                inactiveTrackColor = colors.line,
            ),
        )
    }
}

@Composable
private fun StudioToggleRow(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val interactionSource = remember { MutableInteractionSource() }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(
                interactionSource = interactionSource,
                indication = null,
                onClick = { onCheckedChange(!checked) },
            ),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(
            modifier = Modifier.weight(1f),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(34.dp)
                    .background(colors.brandSoft, CircleShape)
                    .border(1.dp, colors.brandLine, CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    modifier = Modifier.size(17.dp),
                    tint = colors.brandInk,
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                )
            }
        }
        Spacer(modifier = Modifier.width(8.dp))
        Switch(
            checked = checked,
            onCheckedChange = onCheckedChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = Color.White,
                checkedTrackColor = colors.brand,
                uncheckedThumbColor = colors.muted,
                uncheckedTrackColor = colors.surfaceSubtle,
                uncheckedBorderColor = colors.line,
            ),
        )
    }
}

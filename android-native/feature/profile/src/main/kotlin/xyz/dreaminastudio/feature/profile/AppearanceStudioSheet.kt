package xyz.dreaminastudio.feature.profile

import android.content.Intent
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.PhotoLibrary
import androidx.compose.material.icons.outlined.RestartAlt
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import kotlin.math.roundToInt
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaHomeHeroRes
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.StudioPalette
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.core.model.WallpaperPreset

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
    val supportsDynamicColor = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S
    val dynamicColor = supportsDynamicColor && appearance.useDynamicColor
    val themeOptions = remember { listOf(ThemeMode.LIGHT, ThemeMode.DARK, ThemeMode.SYSTEM) }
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
    val pickWallpaper: () -> Unit = {
        wallpaperPickerLauncher.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "外观与壁纸") {
        Column(
            modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            DreaminaSegmentedControl(
                options = themeOptions,
                selected = appearance.themeMode,
                label = { it.label },
                onSelect = { mode ->
                    onSelectTheme(mode)
                    onUpdateAppearance(appearance.copy(themeMode = mode))
                },
                modifier = Modifier.fillMaxWidth(),
            )

            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                StudioSectionHeader("主题色")
                Column(modifier = Modifier.selectableGroup()) {
                    StudioPalette.entries.chunked(3).forEach { palettes ->
                        Row(modifier = Modifier.fillMaxWidth()) {
                            palettes.forEach { palette ->
                                PaletteSwatch(
                                    palette = palette,
                                    selected = !dynamicColor && appearance.palette == palette,
                                    onClick = {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                        onUpdateAppearance(appearance.copy(palette = palette, useDynamicColor = false))
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }
                }
                if (supportsDynamicColor) {
                    ProfileSwitchRow(
                        title = "从系统壁纸取色",
                        checked = appearance.useDynamicColor,
                        onCheckedChange = { onUpdateAppearance(appearance.copy(useDynamicColor = it)) },
                    )
                }
            }

            HorizontalDivider(color = colors.lineSoft)
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    StudioSectionHeader("壁纸", Modifier.weight(1f))
                    if (appearance.customWallpaperUri.isNotBlank()) {
                        TextButton(onClick = pickWallpaper) {
                            Text("更换自定义图片", color = colors.brandInk)
                        }
                    }
                }
                Column(modifier = Modifier.selectableGroup(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    WallpaperPreset.entries.chunked(2).forEach { presets ->
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            presets.forEach { preset ->
                                WallpaperOption(
                                    preset = preset,
                                    selected = appearance.wallpaperPreset == preset,
                                    customWallpaperUri = appearance.customWallpaperUri,
                                    onClick = {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                        onUpdateAppearance(appearance.copy(wallpaperPreset = preset))
                                        if (preset == WallpaperPreset.CUSTOM && appearance.customWallpaperUri.isBlank()) {
                                            pickWallpaper()
                                        }
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }
                }
            }

            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                StudioSliderItem(
                    label = "背景模糊度",
                    valueLabel = "${appearance.wallpaperBlurDp.roundToInt()} dp",
                    value = appearance.wallpaperBlurDp.coerceIn(0f, 32f),
                    valueRange = 0f..32f,
                    onValueChange = { onUpdateAppearance(appearance.copy(wallpaperBlurDp = it)) },
                )
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
                    Text(
                        "当前系统仅保存模糊度，实时模糊需要 Android 12 或更高版本。",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
                StudioSliderItem(
                    label = "卡片不透明度",
                    valueLabel = "${(appearance.glassOpacity.coerceIn(0.55f, 0.96f) * 100).roundToInt()}%",
                    value = appearance.glassOpacity.coerceIn(0.55f, 0.96f),
                    valueRange = 0.55f..0.96f,
                    onValueChange = { onUpdateAppearance(appearance.copy(glassOpacity = it)) },
                )
            }

            HorizontalDivider(color = colors.lineSoft)
            Column {
                ProfileSwitchRow(
                    title = "界面与背景动效",
                    checked = appearance.enableMotionEffects,
                    onCheckedChange = { onUpdateAppearance(appearance.copy(enableMotionEffects = it)) },
                )
                ProfileSwitchRow(
                    title = "工作台陪伴小猫",
                    checked = appearance.showWorkspacePet,
                    onCheckedChange = { onUpdateAppearance(appearance.copy(showWorkspacePet = it)) },
                )
            }
            if (appearance != AppearanceSettings()) {
                DreaminaSecondaryButton(
                    text = "恢复默认外观",
                    onClick = {
                        val defaults = AppearanceSettings()
                        onSelectTheme(defaults.themeMode)
                        onUpdateAppearance(defaults)
                    },
                    modifier = Modifier.fillMaxWidth(),
                    leadingIcon = { Icon(Icons.Outlined.RestartAlt, null, Modifier.size(18.dp)) },
                )
            }
        }
    }
}

@Composable
private fun StudioSectionHeader(title: String, modifier: Modifier = Modifier) {
    Text(
        text = title,
        modifier = modifier.semantics { heading() },
        style = MaterialTheme.typography.titleSmall,
        color = DreaminaTheme.colors.ink,
    )
}

@Composable
private fun PaletteSwatch(
    palette: StudioPalette,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val swatch = Color(if (colors.isDark) palette.darkAccentHex else palette.lightAccentHex)
    Column(
        modifier = modifier
            .clip(MaterialTheme.shapes.small)
            .selectable(selected = selected, role = Role.RadioButton, onClick = onClick)
            .padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Box(
            modifier = Modifier
                .size(36.dp)
                .then(if (selected) Modifier.border(2.dp, colors.brand, CircleShape) else Modifier)
                .padding(4.dp)
                .background(swatch, CircleShape),
            contentAlignment = Alignment.Center,
        ) {
            if (selected) {
                Icon(Icons.Outlined.Check, null, Modifier.size(18.dp), tint = colors.onBrand)
            }
        }
        Text(
            text = palette.label,
            style = MaterialTheme.typography.labelMedium,
            color = if (selected) colors.brandInk else colors.muted,
        )
    }
}

@Composable
private fun WallpaperOption(
    preset: WallpaperPreset,
    selected: Boolean,
    customWallpaperUri: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val shape = RoundedCornerShape(8.dp)
    val needsPhoto = preset == WallpaperPreset.CUSTOM && customWallpaperUri.isBlank()
    Row(
        modifier = modifier
            .clip(shape)
            .background(if (selected) colors.brandSoft else colors.surfaceSoft)
            .then(if (selected) Modifier.border(1.dp, colors.brand, shape) else Modifier)
            .selectable(selected = selected, role = Role.RadioButton, onClick = onClick)
            .heightIn(min = 54.dp)
            .padding(8.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier.size(32.dp).clip(shape).border(1.dp, colors.lineSoft, shape),
            contentAlignment = Alignment.Center,
        ) {
            when (preset) {
                WallpaperPreset.AURORA_LIGHT -> Box(
                    modifier = Modifier.fillMaxSize().background(
                        Brush.linearGradient(listOf(colors.ambientGlowPrimary, colors.bg, colors.ambientGlowSecondary)),
                    ),
                )
                WallpaperPreset.CINEMA_HERO -> Image(
                    painter = painterResource(id = DreaminaHomeHeroRes),
                    contentDescription = null,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
                WallpaperPreset.PURE_MINIMAL -> Box(Modifier.fillMaxSize().background(colors.bg))
                WallpaperPreset.CUSTOM -> if (needsPhoto) {
                    Icon(Icons.Outlined.PhotoLibrary, null, Modifier.size(20.dp), tint = colors.muted)
                } else {
                    AsyncImage(
                        model = customWallpaperUri,
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                }
            }
        }
        Text(
            text = if (needsPhoto) "相册选图" else preset.label,
            style = MaterialTheme.typography.labelLarge,
            color = if (selected) colors.brandInk else colors.ink,
            textAlign = TextAlign.Start,
        )
    }
}

@Composable
private fun StudioSliderItem(
    label: String,
    valueLabel: String,
    value: Float,
    valueRange: ClosedFloatingPointRange<Float>,
    onValueChange: (Float) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Column {
        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(label, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = colors.ink)
            Text(valueLabel, style = MaterialTheme.typography.labelLarge, color = colors.muted)
        }
        Slider(
            value = value,
            onValueChange = onValueChange,
            modifier = Modifier.semantics {
                contentDescription = label
                stateDescription = valueLabel
            },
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
internal fun ProfileSwitchRow(
    title: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .toggleable(value = checked, role = Role.Switch, onValueChange = onCheckedChange)
            .heightIn(min = 52.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(title, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = colors.ink)
        Switch(
            checked = checked,
            onCheckedChange = null,
            colors = SwitchDefaults.colors(
                checkedThumbColor = colors.onBrand,
                checkedTrackColor = colors.brand,
                uncheckedThumbColor = colors.muted,
                uncheckedTrackColor = colors.surfaceSubtle,
                uncheckedBorderColor = colors.line,
            ),
        )
    }
}

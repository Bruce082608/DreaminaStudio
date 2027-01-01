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
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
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
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import kotlin.math.roundToInt
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaHomeHeroRes
import xyz.dreaminastudio.core.designsystem.DreaminaSegmentedControl
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.switchRow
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

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "外观") {
        Column(modifier = Modifier.fillMaxWidth().heightIn(max = 640.dp).verticalScroll(rememberScrollState())) {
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

            Spacer(Modifier.height(10.dp))
            SheetHeading("强调色")
            StudioGroup {
                item {
                    Column(modifier = Modifier.padding(vertical = 8.dp).selectableGroup()) {
                        StudioPalette.entries.chunked(4).forEach { palettes ->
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
                                if (palettes.size < 4) Spacer(Modifier.weight((4 - palettes.size).toFloat()))
                            }
                        }
                    }
                }
                if (supportsDynamicColor) {
                    switchRow("从系统壁纸取色", appearance.useDynamicColor) {
                        onUpdateAppearance(appearance.copy(useDynamicColor = it))
                    }
                }
            }

            Spacer(Modifier.height(10.dp))
            SheetHeading("背景")
            StudioGroup {
                WallpaperPreset.entries.forEach { preset ->
                    val needsPhoto = preset == WallpaperPreset.CUSTOM && appearance.customWallpaperUri.isBlank()
                    row(
                        if (needsPhoto) "从相册选一张" else preset.label,
                        selected = appearance.wallpaperPreset == preset,
                        leading = { WallpaperThumb(preset, appearance.customWallpaperUri) },
                    ) {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        onUpdateAppearance(appearance.copy(wallpaperPreset = preset))
                        if (needsPhoto) pickWallpaper()
                    }
                }
                if (appearance.customWallpaperUri.isNotBlank()) row("更换自定义图片", chevron = true, onClick = pickWallpaper)
            }

            if (appearance.wallpaperPreset != WallpaperPreset.PURE_MINIMAL) {
                Spacer(Modifier.height(12.dp))
                StudioGroup {
                    item {
                        StudioSliderItem(
                            label = "背景模糊",
                            valueLabel = "${appearance.wallpaperBlurDp.roundToInt()}",
                            value = appearance.wallpaperBlurDp.coerceIn(0f, 32f),
                            valueRange = 0f..32f,
                            onValueChange = { onUpdateAppearance(appearance.copy(wallpaperBlurDp = it)) },
                        )
                    }
                    item {
                        StudioSliderItem(
                            label = "卡片不透明度",
                            valueLabel = "${(appearance.glassOpacity.coerceIn(0.55f, 0.96f) * 100).roundToInt()}%",
                            value = appearance.glassOpacity.coerceIn(0.55f, 0.96f),
                            valueRange = 0.55f..0.96f,
                            onValueChange = { onUpdateAppearance(appearance.copy(glassOpacity = it)) },
                        )
                    }
                }
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) SheetHint("实时模糊需要 Android 12 或更高版本。")
            }

            Spacer(Modifier.height(24.dp))
            StudioGroup {
                switchRow("界面动效", appearance.enableMotionEffects) {
                    onUpdateAppearance(appearance.copy(enableMotionEffects = it))
                }
                if (appearance != AppearanceSettings()) {
                    row("恢复默认外观") {
                        val defaults = AppearanceSettings()
                        onSelectTheme(defaults.themeMode)
                        onUpdateAppearance(defaults)
                    }
                }
            }
        }
    }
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
            .padding(vertical = 7.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Box(
            modifier = Modifier
                .size(34.dp)
                .then(if (selected) Modifier.border(1.8.dp, colors.ink, CircleShape) else Modifier)
                .padding(4.dp)
                .background(swatch, CircleShape),
        )
        Text(
            text = palette.label,
            style = MaterialTheme.typography.labelMedium,
            color = if (selected) colors.ink else colors.muted,
        )
    }
}

@Composable
private fun WallpaperThumb(preset: WallpaperPreset, customWallpaperUri: String) {
    val colors = DreaminaTheme.colors
    val shape = RoundedCornerShape(8.dp)
    Box(
        modifier = Modifier.size(32.dp).clip(shape).border(1.dp, colors.line, shape),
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
            WallpaperPreset.CUSTOM -> if (customWallpaperUri.isBlank()) {
                Icon(StudioIcons.Image, null, Modifier.size(17.dp), tint = colors.muted)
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
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun StudioSliderItem(
    label: String,
    valueLabel: String,
    value: Float,
    valueRange: ClosedFloatingPointRange<Float>,
    onValueChange: (Float) -> Unit,
) {
    val colors = DreaminaTheme.colors
    Column(Modifier.padding(start = 13.dp, end = 13.dp, top = 11.dp, bottom = 4.dp)) {
        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(label, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge, color = colors.ink)
            Text(valueLabel, style = MaterialTheme.typography.bodyMedium, color = colors.muted)
        }
        Slider(
            value = value,
            onValueChange = onValueChange,
            modifier = Modifier.semantics {
                contentDescription = label
                stateDescription = valueLabel
            },
            valueRange = valueRange,
            thumb = { Box(Modifier.size(22.dp).background(colors.ink, CircleShape)) },
            track = { state ->
                val fraction = (state.value - valueRange.start) / (valueRange.endInclusive - valueRange.start)
                Box(Modifier.fillMaxWidth().height(4.dp).background(colors.line, CircleShape)) {
                    Box(Modifier.fillMaxWidth(fraction).height(4.dp).background(colors.ink, CircleShape))
                }
            },
        )
    }
}

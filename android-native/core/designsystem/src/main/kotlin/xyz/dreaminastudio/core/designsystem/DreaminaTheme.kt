package xyz.dreaminastudio.core.designsystem

import android.content.Context
import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.StudioPalette
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.core.model.WallpaperPreset

@Immutable
data class DreaminaColors(
    val isDark: Boolean,
    val bg: Color,
    val surface: Color,
    val surfaceSoft: Color,
    val surfaceSubtle: Color,
    val ink: Color,
    val inkHover: Color,
    val muted: Color,
    val faint: Color,
    val onInk: Color,
    val header: Color,
    val line: Color,
    val lineSoft: Color,
    val lineHover: Color,
    val lineStrong: Color,
    val brand: Color,
    val brandInk: Color,
    val brandSoft: Color,
    val brandLine: Color,
    val onBrand: Color,
    val warm: Color,
    val warmInk: Color,
    val warmSoft: Color,
    val warmLine: Color,
    val danger: Color,
    val dangerInk: Color,
    val dangerSoft: Color,
    val dangerLine: Color,
    val success: Color,
    val successSoft: Color,
    val successLine: Color,
    val surfaceElevated: Color = surface,
    val surfaceOpaque: Color = surface.copy(alpha = 1f),
    val surfaceGlass: Color = Color(0xBF141417),
    val scrimDark: Color = Color(0x9909090B),
    val cinemaBg: Color = Color(0xFF09090B),
    val shimmerBase: Color = surfaceSubtle,
    val shimmerHighlight: Color = surface,
    val goldWarm: Color = warm,
    val goldSoft: Color = warmSoft,
    val glassSurface: Color = surface.copy(alpha = 0.80f),
    val glassSurfaceStrong: Color = surfaceElevated.copy(alpha = 0.90f),
    val glassBorder: Color = line,
    val glassHighlight: Color = if (isDark) Color.White.copy(alpha = 0.16f) else Color.White.copy(alpha = 0.82f),
    val ambientGlowPrimary: Color = brand,
    val ambientGlowSecondary: Color = brandLine,
    val dockBg: Color = surfaceElevated.copy(alpha = 0.88f),
    val dockIndicator: Color = brandSoft,
    /** Round buttons that sit on the page, above the panel. */
    val control: Color = surfaceOpaque,
    /** Cards on the page or in a sheet. */
    val card: Color = surfaceOpaque,
    val sheet: Color = bg,
    val drawer: Color = bg,
    val drawerCard: Color = surfaceSubtle,
    /** What shows behind the page while the drawer is open. */
    val backstage: Color = Color(0xFF9D9D9D),
    val composer: Color = surfaceOpaque,
    val composerLine: Color = line,
    val bubble: Color = brandSoft,
    val scrim: Color = Color(0x52000000),
    /** True when a wallpaper is drawn behind the page. */
    val overWallpaper: Boolean = false,
)

/**
 * Light values follow a neutral phone layout: a grey page, a white panel on top of it and
 * near-black text. Colour is kept for selection, progress and status.
 */
val LightDreaminaColors = DreaminaColors(
    isDark = false,
    bg = Color(0xFFEFEFEF),
    surface = Color(0xFFFFFFFF),
    surfaceSoft = Color(0xFFF6F6F6),
    surfaceSubtle = Color(0xFFF2F2F2),
    ink = Color(0xFF181818),
    inkHover = Color(0xFF000000),
    muted = Color(0xFF656565),
    faint = Color(0xFF6A6A6A),
    onInk = Color(0xFFFFFFFF),
    header = Color(0xFFEFEFEF),
    line = Color(0xFFEBEBEB),
    lineSoft = Color(0xFFF2F2F2),
    lineHover = Color(0xFFDADADA),
    lineStrong = Color(0xFF3D3D3D),
    brand = Color(0xFF355590),
    brandInk = Color(0xFF355590),
    brandSoft = Color(0xFFE9EFF8),
    brandLine = Color(0xFFC9D6EA),
    onBrand = Color(0xFFFFFFFF),
    warm = Color(0xFF96631A),
    warmInk = Color(0xFF7A4F12),
    warmSoft = Color(0xFFFAF3E7),
    warmLine = Color(0xFFEAD9B9),
    danger = Color(0xFFC0392B),
    dangerInk = Color(0xFFA93226),
    dangerSoft = Color(0xFFFBEFED),
    dangerLine = Color(0xFFF0CFC9),
    success = Color(0xFF2F7A45),
    successSoft = Color(0xFFEEF6F0),
    successLine = Color(0xFFCBE2D1),
    surfaceElevated = Color(0xFFFFFFFF),
    surfaceOpaque = Color(0xFFFFFFFF),
    surfaceGlass = Color(0xBF141414),
    scrimDark = Color(0x99000000),
    cinemaBg = Color(0xFF000000),
    shimmerBase = Color(0xFFEDEDED),
    shimmerHighlight = Color(0xFFF9F9F9),
    goldWarm = Color(0xFF96631A),
    goldSoft = Color(0xFFFAF3E7),
    glassSurface = Color(0xFFFFFFFF),
    glassSurfaceStrong = Color(0xFFFFFFFF),
    glassBorder = Color(0xFFEBEBEB),
    glassHighlight = Color(0xFFEBEBEB),
    ambientGlowPrimary = Color(0xFF355590),
    ambientGlowSecondary = Color(0xFF7C9CCB),
    dockBg = Color(0xFFFFFFFF),
    dockIndicator = Color(0xFFF2F2F2),
    control = Color(0xFFFFFFFF),
    card = Color(0xFFFFFFFF),
    sheet = Color(0xFFEFEFEF),
    drawer = Color(0xFFF3F3F3),
    drawerCard = Color(0xFFE8E8E8),
    backstage = Color(0xFF9D9D9D),
    composer = Color(0xFFFEFEFE),
    composerLine = Color(0xFFE6E6E6),
    bubble = Color(0xFFE5EFF8),
    scrim = Color(0x52000000),
)

val DarkDreaminaColors = DreaminaColors(
    isDark = true,
    bg = Color(0xFF141414),
    surface = Color(0xFF1F1F1F),
    surfaceSoft = Color(0xFF2E2E2E),
    surfaceSubtle = Color(0xFF2B2B2B),
    ink = Color(0xFFEFEFEF),
    inkHover = Color(0xFFFFFFFF),
    muted = Color(0xFFA8A8A8),
    faint = Color(0xFF9A9A9A),
    onInk = Color(0xFF191919),
    header = Color(0xFF141414),
    line = Color(0xFF363636),
    lineSoft = Color(0xFF2B2B2B),
    lineHover = Color(0xFF4A4A4A),
    lineStrong = Color(0xFFCFCFCF),
    brand = Color(0xFF9DBDF2),
    brandInk = Color(0xFFB4CDF6),
    brandSoft = Color(0xFF263040),
    brandLine = Color(0xFF3B4A63),
    onBrand = Color(0xFF14213A),
    warm = Color(0xFFE6B566),
    warmInk = Color(0xFFF0CB8E),
    warmSoft = Color(0xFF332A1B),
    warmLine = Color(0xFF57472B),
    danger = Color(0xFFF28B7D),
    dangerInk = Color(0xFFF6A99E),
    dangerSoft = Color(0xFF382321),
    dangerLine = Color(0xFF5D3A35),
    success = Color(0xFF7FCE94),
    successSoft = Color(0xFF1F3125),
    successLine = Color(0xFF38553F),
    surfaceElevated = Color(0xFF262626),
    surfaceOpaque = Color(0xFF1F1F1F),
    surfaceGlass = Color(0xBF1E1E1E),
    scrimDark = Color(0xB3000000),
    cinemaBg = Color(0xFF000000),
    shimmerBase = Color(0xFF282828),
    shimmerHighlight = Color(0xFF343434),
    goldWarm = Color(0xFFE6B566),
    goldSoft = Color(0xFF332A1B),
    glassSurface = Color(0xFF1F1F1F),
    glassSurfaceStrong = Color(0xFF262626),
    glassBorder = Color(0xFF363636),
    glassHighlight = Color(0xFF363636),
    ambientGlowPrimary = Color(0xFF9DBDF2),
    ambientGlowSecondary = Color(0xFF7C9CCB),
    dockBg = Color(0xFF1F1F1F),
    dockIndicator = Color(0xFF303030),
    control = Color(0xFF2A2A2A),
    card = Color(0xFF262626),
    sheet = Color(0xFF1A1A1A),
    drawer = Color(0xFF1A1A1A),
    drawerCard = Color(0xFF262626),
    backstage = Color(0xFF050505),
    composer = Color(0xFF262626),
    composerLine = Color(0xFF3A3A3A),
    bubble = Color(0xFF2B3340),
    scrim = Color(0x8F000000),
)

val LocalDreaminaColors = staticCompositionLocalOf { LightDreaminaColors }
val LocalAppearanceSettings = staticCompositionLocalOf { AppearanceSettings() }
val LocalFloatingDockPadding = staticCompositionLocalOf { 0.dp }

private fun harmonizeDreaminaColors(
    isDark: Boolean,
    appearance: AppearanceSettings,
    context: Context,
): DreaminaColors {
    val base = if (isDark) DarkDreaminaColors else LightDreaminaColors

    val (brand, brandInk, brandSoft, brandLine, onBrand, glowPrimary, glowSecondary) =
        if (appearance.useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val dynamic = if (isDark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
            HarmonizedPaletteTokens(
                brand = dynamic.primary,
                brandInk = dynamic.onPrimaryContainer,
                brandSoft = dynamic.primaryContainer,
                brandLine = dynamic.primary.copy(alpha = if (isDark) 0.42f else 0.28f),
                onBrand = dynamic.onPrimary,
                glowPrimary = dynamic.primary,
                glowSecondary = dynamic.tertiary,
            )
        } else {
            val palette = appearance.palette
            val accent = Color(if (isDark) palette.darkAccentHex else palette.lightAccentHex)
            val secondary = Color(palette.secondaryGlowHex)
            val ink = if (isDark) lerp(accent, Color.White, 0.24f) else lerp(accent, Color.Black, 0.10f)
            val soft = if (isDark) {
                lerp(Color(0xFF232323), accent, 0.16f)
            } else {
                lerp(Color.White, accent, 0.11f)
            }
            val line = if (isDark) {
                lerp(Color(0xFF333333), accent, 0.26f)
            } else {
                lerp(Color.White, accent, 0.30f)
            }
            // Pick the higher-contrast foreground for each custom accent.
            val contentOnBrand = if (accent.luminance() > 0.179f) Color.Black else Color.White
            HarmonizedPaletteTokens(
                brand = accent,
                brandInk = ink,
                brandSoft = soft,
                brandLine = line,
                onBrand = contentOnBrand,
                glowPrimary = accent,
                glowSecondary = secondary,
            )
        }

    val accented = base.copy(
        brand = brand,
        brandInk = brandInk,
        brandSoft = brandSoft,
        brandLine = brandLine,
        onBrand = onBrand,
        bubble = if (appearance.palette == StudioPalette.SLATE && !appearance.useDynamicColor) base.bubble else brandSoft,
        ambientGlowPrimary = glowPrimary,
        ambientGlowSecondary = glowSecondary,
    )
    if (appearance.wallpaperPreset == WallpaperPreset.PURE_MINIMAL) return accented

    // A wallpaper shows around the panel, and faintly through it. Sheets and menus stay solid.
    val panelAlpha = appearance.glassOpacity.coerceIn(0.45f, 0.96f).let { 0.72f + (it - 0.45f) * 0.44f }
    val panel = accented.surface.copy(alpha = panelAlpha)
    return accented.copy(
        bg = if (isDark) Color(0xFF121316) else Color(0xFFF1F2F5),
        surface = panel,
        control = accented.control.copy(alpha = 0.90f),
        glassSurface = panel,
        overWallpaper = true,
    )
}

private data class HarmonizedPaletteTokens(
    val brand: Color,
    val brandInk: Color,
    val brandSoft: Color,
    val brandLine: Color,
    val onBrand: Color,
    val glowPrimary: Color,
    val glowSecondary: Color,
)

private fun buildMaterialScheme(colors: DreaminaColors): ColorScheme =
    if (colors.isDark) {
        darkColorScheme(
            primary = colors.ink,
            onPrimary = colors.onInk,
            primaryContainer = colors.brandSoft,
            onPrimaryContainer = colors.brandInk,
            secondary = colors.brand,
            onSecondary = colors.onBrand,
            secondaryContainer = colors.surfaceSoft,
            onSecondaryContainer = colors.ink,
            tertiary = colors.warm,
            onTertiary = colors.onInk,
            tertiaryContainer = colors.warmSoft,
            onTertiaryContainer = colors.warmInk,
            background = colors.bg,
            onBackground = colors.ink,
            surface = colors.surface,
            onSurface = colors.ink,
            surfaceVariant = colors.surfaceSoft,
            onSurfaceVariant = colors.muted,
            surfaceContainerLowest = colors.bg,
            surfaceContainerLow = colors.surfaceOpaque,
            surfaceContainer = colors.surfaceOpaque,
            surfaceContainerHigh = colors.surfaceOpaque,
            surfaceContainerHighest = colors.surfaceSubtle,
            surfaceTint = Color.Transparent,
            scrim = Color.Black,
            outline = colors.line,
            outlineVariant = colors.lineSoft,
            error = colors.danger,
            onError = colors.onInk,
            errorContainer = colors.dangerSoft,
            onErrorContainer = colors.dangerInk,
        )
    } else {
        lightColorScheme(
            primary = colors.ink,
            onPrimary = colors.onInk,
            primaryContainer = colors.brandSoft,
            onPrimaryContainer = colors.brandInk,
            secondary = colors.brand,
            onSecondary = colors.onBrand,
            secondaryContainer = colors.surfaceSoft,
            onSecondaryContainer = colors.ink,
            tertiary = colors.warm,
            onTertiary = Color.White,
            tertiaryContainer = colors.warmSoft,
            onTertiaryContainer = colors.warmInk,
            background = colors.bg,
            onBackground = colors.ink,
            surface = colors.surface,
            onSurface = colors.ink,
            surfaceVariant = colors.surfaceSoft,
            onSurfaceVariant = colors.muted,
            surfaceContainerLowest = colors.surface,
            surfaceContainerLow = colors.surfaceOpaque,
            surfaceContainer = colors.surfaceOpaque,
            surfaceContainerHigh = colors.surfaceOpaque,
            surfaceContainerHighest = colors.surfaceSubtle,
            surfaceTint = Color.Transparent,
            scrim = Color.Black,
            outline = colors.line,
            outlineVariant = colors.lineSoft,
            error = colors.danger,
            onError = Color.White,
            errorContainer = colors.dangerSoft,
            onErrorContainer = colors.dangerInk,
        )
    }

private fun textStyle(size: Int, line: Int, weight: FontWeight) = TextStyle(
    fontSize = size.sp,
    lineHeight = line.sp,
    fontWeight = weight,
    letterSpacing = 0.sp,
    lineHeightStyle = LineHeightStyle(LineHeightStyle.Alignment.Center, LineHeightStyle.Trim.None),
)

/** System sans throughout. Size and weight carry the hierarchy, not extra colour or spacing. */
val DreaminaTypography = Typography(
    displaySmall = textStyle(30, 37, FontWeight.Bold),
    headlineLarge = textStyle(27, 34, FontWeight.Bold),
    headlineMedium = textStyle(22, 30, FontWeight.SemiBold),
    headlineSmall = textStyle(19, 26, FontWeight.SemiBold),
    titleLarge = textStyle(17, 24, FontWeight.SemiBold),
    titleMedium = textStyle(16, 23, FontWeight.Medium),
    titleSmall = textStyle(14, 20, FontWeight.Medium),
    bodyLarge = textStyle(16, 25, FontWeight.Normal),
    bodyMedium = textStyle(15, 22, FontWeight.Normal),
    bodySmall = textStyle(13, 18, FontWeight.Normal),
    labelLarge = textStyle(15, 20, FontWeight.Medium),
    labelMedium = textStyle(13, 18, FontWeight.Normal),
    labelSmall = textStyle(11, 15, FontWeight.Normal),
)

val DreaminaShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(28.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

object DreaminaTheme {
    val colors: DreaminaColors
        @Composable
        @ReadOnlyComposable
        get() = LocalDreaminaColors.current

    val appearance: AppearanceSettings
        @Composable
        @ReadOnlyComposable
        get() = LocalAppearanceSettings.current
}

@Composable
fun DreaminaTheme(
    darkTheme: Boolean? = null,
    appearance: AppearanceSettings = AppearanceSettings(),
    content: @Composable () -> Unit,
) {
    val systemDark = isSystemInDarkTheme()
    val resolvedDark = darkTheme ?: when (appearance.themeMode) {
        ThemeMode.SYSTEM -> systemDark
        ThemeMode.LIGHT -> false
        ThemeMode.DARK -> true
    }
    val resolvedAppearance = if (darkTheme != null) {
        appearance.copy(themeMode = if (darkTheme) ThemeMode.DARK else ThemeMode.LIGHT)
    } else {
        appearance
    }
    val context = LocalContext.current
    val dreaminaColors = remember(resolvedDark, resolvedAppearance, context) {
        harmonizeDreaminaColors(
            isDark = resolvedDark,
            appearance = resolvedAppearance,
            context = context,
        )
    }
    val materialScheme = remember(dreaminaColors) {
        buildMaterialScheme(dreaminaColors)
    }

    CompositionLocalProvider(
        LocalDreaminaColors provides dreaminaColors,
        LocalAppearanceSettings provides resolvedAppearance,
    ) {
        MaterialTheme(
            colorScheme = materialScheme,
            typography = DreaminaTypography,
            shapes = DreaminaShapes,
            content = content,
        )
    }
}

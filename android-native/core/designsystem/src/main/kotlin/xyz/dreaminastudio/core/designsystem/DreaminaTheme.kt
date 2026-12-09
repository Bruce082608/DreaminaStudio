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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import xyz.dreaminastudio.core.model.AppearanceSettings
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
)

val LightDreaminaColors = DreaminaColors(
    isDark = false,
    bg = Color(0xFFF6F6F9),
    surface = Color(0xCCFFFFFF),
    surfaceSoft = Color(0xBDF3F4F8),
    surfaceSubtle = Color(0xB3EEEEF4),
    ink = Color(0xFF1A1A1C),
    inkHover = Color(0xFF0E0E10),
    muted = Color(0xFF5A5A60),
    faint = Color(0xFF75757C),
    onInk = Color(0xFFFFFFFF),
    header = Color(0xE0F8F8FB),
    line = Color(0xC7E2E3EC),
    lineSoft = Color(0xA6EAEBF2),
    lineHover = Color(0xFFD0D2DE),
    lineStrong = Color(0xFF3D3D42),
    brand = Color(0xFF565ED8),
    brandInk = Color(0xFF373FA8),
    brandSoft = Color(0xFFEEF0FE),
    brandLine = Color(0xFFCFD3F8),
    onBrand = Color(0xFFFFFFFF),
    warm = Color(0xFF9A671B),
    warmInk = Color(0xFF70460D),
    warmSoft = Color(0xFFFFF7E8),
    warmLine = Color(0xFFE5C789),
    danger = Color(0xFFB0442F),
    dangerInk = Color(0xFF8F3A2D),
    dangerSoft = Color(0xFFFFF4F1),
    dangerLine = Color(0xFFEFC4BB),
    success = Color(0xFF3E7445),
    successSoft = Color(0xFFF0F8F1),
    successLine = Color(0xFFC3DFC7),
    surfaceElevated = Color(0xE0FFFFFF),
    surfaceOpaque = Color(0xFFFFFFFF),
    surfaceGlass = Color(0xBF141417),
    scrimDark = Color(0x9909090B),
    cinemaBg = Color(0xFF09090B),
    shimmerBase = Color(0xFFE9E9EE),
    shimmerHighlight = Color(0xFFF9F9FC),
    goldWarm = Color(0xFFB3791F),
    goldSoft = Color(0xFFFCF3E1),
    glassSurface = Color(0xC7FDFDFE),
    glassSurfaceStrong = Color(0xE0FFFFFF),
    glassBorder = Color(0xB8DFE1EC),
    glassHighlight = Color(0xD6FFFFFF),
    ambientGlowPrimary = Color(0xFF565ED8),
    ambientGlowSecondary = Color(0xFF8B92F7),
    dockBg = Color(0xDEFFFFFF),
    dockIndicator = Color(0xEBEEF0FE),
)

val DarkDreaminaColors = DreaminaColors(
    isDark = true,
    bg = Color(0xFF111114),
    surface = Color(0xBD1D1D22),
    surfaceSoft = Color(0xB32B2B32),
    surfaceSubtle = Color(0xA624242A),
    ink = Color(0xFFF3F1EA),
    inkHover = Color(0xFFE4E1D7),
    muted = Color(0xFFBBB8AE),
    faint = Color(0xFFA7A49B),
    onInk = Color(0xFF18181A),
    header = Color(0xDB17171B),
    line = Color(0x1FFFFFFF),
    lineSoft = Color(0x12FFFFFF),
    lineHover = Color(0xFF4B4B52),
    lineStrong = Color(0xFFD2CFC5),
    brand = Color(0xFFA4A9FF),
    brandInk = Color(0xFFC5C8FF),
    brandSoft = Color(0xFF262947),
    brandLine = Color(0xFF474C82),
    onBrand = Color(0xFF141530),
    warm = Color(0xFFEDBD72),
    warmInk = Color(0xFFFFE0A7),
    warmSoft = Color(0xFF372C1D),
    warmLine = Color(0xFF695333),
    danger = Color(0xFFFF9D89),
    dangerInk = Color(0xFFFFB6A7),
    dangerSoft = Color(0xFF382523),
    dangerLine = Color(0xFF68413A),
    success = Color(0xFF96D2A3),
    successSoft = Color(0xFF24342A),
    successLine = Color(0xFF3E5A47),
    surfaceElevated = Color(0xD626262C),
    surfaceOpaque = Color(0xFF1C1C22),
    surfaceGlass = Color(0xBF1E1E22),
    scrimDark = Color(0xB809090B),
    cinemaBg = Color(0xFF09090B),
    shimmerBase = Color(0xFF232328),
    shimmerHighlight = Color(0xFF32323A),
    goldWarm = Color(0xFFF0C273),
    goldSoft = Color(0xFF332818),
    glassSurface = Color(0xBD1D1D22),
    glassSurfaceStrong = Color(0xD626262C),
    glassBorder = Color(0x17FFFFFF),
    glassHighlight = Color(0x2EFFFFFF),
    ambientGlowPrimary = Color(0xFFA4A9FF),
    ambientGlowSecondary = Color(0xFF8B92F7),
    dockBg = Color(0xD6222228),
    dockIndicator = Color(0xE6262947),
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
            val ink = if (isDark) lerp(accent, Color.White, 0.24f) else lerp(accent, Color.Black, 0.26f)
            val soft = if (isDark) {
                lerp(Color(0xFF232329), accent, 0.22f)
            } else {
                lerp(Color.White, accent, 0.11f)
            }
            val line = if (isDark) {
                lerp(Color(0xFF33333A), accent, 0.36f)
            } else {
                lerp(Color.White, accent, 0.30f)
            }
            val contentOnBrand = if (accent.luminance() > 0.52f) Color(0xFF18181A) else Color.White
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

    val isFrosted = appearance.wallpaperPreset != WallpaperPreset.PURE_MINIMAL
    val opacity = appearance.glassOpacity.coerceIn(0.45f, 0.96f)

    return if (isFrosted) {
        if (!isDark) {
            val glassAlpha = opacity.coerceIn(0.72f, 0.90f)
            val strongAlpha = (opacity + 0.10f).coerceIn(0.82f, 0.95f)
            val glassSurface = lerp(Color(0xFFFDFDFE), brand, 0.02f).copy(alpha = glassAlpha)
            val glassSurfaceStrong = Color.White.copy(alpha = strongAlpha)
            base.copy(
                bg = lerp(Color(0xFFF6F6F9), brand, 0.025f),
                surface = glassSurface,
                surfaceElevated = glassSurfaceStrong,
                surfaceOpaque = lerp(Color(0xFFFFFFFF), brand, 0.015f),
                surfaceSoft = lerp(Color(0xFFF2F3F8), brand, 0.04f).copy(alpha = (glassAlpha - 0.06f).coerceIn(0.62f, 0.86f)),
                surfaceSubtle = lerp(Color(0xFFECEEF4), brand, 0.035f).copy(alpha = (glassAlpha - 0.11f).coerceIn(0.56f, 0.82f)),
                header = glassSurfaceStrong,
                line = lerp(Color(0xFFE1E2EC), brand, 0.08f).copy(alpha = 0.78f),
                lineSoft = Color(0xFFE9EAF2).copy(alpha = 0.65f),
                brand = brand,
                brandInk = brandInk,
                brandSoft = brandSoft,
                brandLine = brandLine,
                onBrand = onBrand,
                glassSurface = glassSurface,
                glassSurfaceStrong = glassSurfaceStrong,
                glassBorder = lerp(Color(0xFFDCDEEB), brand, 0.10f).copy(alpha = 0.74f),
                glassHighlight = Color.White.copy(alpha = 0.86f),
                ambientGlowPrimary = glowPrimary,
                ambientGlowSecondary = glowSecondary,
                dockBg = Color.White.copy(alpha = (opacity + 0.08f).coerceIn(0.78f, 0.93f)),
                dockIndicator = brandSoft.copy(alpha = 0.94f),
            )
        } else {
            val darkAlpha = (opacity - 0.04f).coerceIn(0.68f, 0.86f)
            val strongAlpha = (darkAlpha + 0.10f).coerceIn(0.78f, 0.92f)
            val glassSurface = lerp(Color(0xFF1C1C22), brand, 0.03f).copy(alpha = darkAlpha)
            val glassSurfaceStrong = lerp(Color(0xFF25252C), brand, 0.04f).copy(alpha = strongAlpha)
            base.copy(
                bg = lerp(Color(0xFF101014), brand, 0.02f),
                surface = glassSurface,
                surfaceElevated = glassSurfaceStrong,
                surfaceOpaque = lerp(Color(0xFF1C1C22), brand, 0.03f),
                surfaceSoft = lerp(Color(0xFF2B2B33), brand, 0.05f).copy(alpha = (darkAlpha - 0.04f).coerceIn(0.60f, 0.82f)),
                surfaceSubtle = lerp(Color(0xFF23232A), brand, 0.04f).copy(alpha = (darkAlpha - 0.08f).coerceIn(0.54f, 0.78f)),
                header = glassSurfaceStrong,
                line = Color.White.copy(alpha = 0.12f),
                lineSoft = Color.White.copy(alpha = 0.07f),
                brand = brand,
                brandInk = brandInk,
                brandSoft = brandSoft,
                brandLine = brandLine,
                onBrand = onBrand,
                glassSurface = glassSurface,
                glassSurfaceStrong = glassSurfaceStrong,
                glassBorder = Color.White.copy(alpha = 0.09f),
                glassHighlight = Color.White.copy(alpha = 0.18f),
                ambientGlowPrimary = glowPrimary,
                ambientGlowSecondary = glowSecondary,
                dockBg = lerp(Color(0xFF212128), brand, 0.03f).copy(alpha = (darkAlpha + 0.10f).coerceIn(0.78f, 0.92f)),
                dockIndicator = brandSoft.copy(alpha = 0.92f),
            )
        }
    } else {
        val opaqueSurface = if (isDark) Color(0xFF1B1B19) else Color(0xFFFFFFFF)
        val opaqueElevated = if (isDark) Color(0xFF242421) else Color(0xFFFFFFFF)
        val opaqueSoft = if (isDark) Color(0xFF2B2B28) else Color(0xFFF3F3F0)
        val opaqueSubtle = if (isDark) Color(0xFF252522) else Color(0xFFEFEFEC)
        val opaqueLine = if (isDark) Color(0xFF33322E) else Color(0xFFE6E6E3)
        val opaqueLineSoft = if (isDark) Color(0xFF282724) else Color(0xFFEFEFEC)
        base.copy(
            bg = if (isDark) Color(0xFF121211) else Color(0xFFF6F6F4),
            surface = opaqueSurface,
            surfaceElevated = opaqueElevated,
            surfaceOpaque = opaqueSurface,
            surfaceSoft = opaqueSoft,
            surfaceSubtle = opaqueSubtle,
            header = if (isDark) Color(0xF0121211) else Color(0xEBF7F7F5),
            line = opaqueLine,
            lineSoft = opaqueLineSoft,
            brand = brand,
            brandInk = brandInk,
            brandSoft = brandSoft,
            brandLine = brandLine,
            onBrand = onBrand,
            glassSurface = opaqueSurface,
            glassSurfaceStrong = opaqueElevated,
            glassBorder = opaqueLine,
            glassHighlight = opaqueLineSoft,
            ambientGlowPrimary = glowPrimary,
            ambientGlowSecondary = glowSecondary,
            dockBg = opaqueElevated,
            dockIndicator = brandSoft,
        )
    }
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
            surfaceContainerHighest = Color(0xFF282830),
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
            surfaceContainerHighest = Color(0xFFEFEFF5),
            outline = colors.line,
            outlineVariant = colors.lineSoft,
            error = colors.danger,
            onError = Color.White,
            errorContainer = colors.dangerSoft,
            onErrorContainer = colors.dangerInk,
        )
    }

val DreaminaTypography = Typography(
    displaySmall = TextStyle(
        fontSize = 32.sp,
        lineHeight = 38.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.6).sp,
        fontFeatureSettings = "tnum",
    ),
    headlineLarge = TextStyle(
        fontSize = 28.sp,
        lineHeight = 34.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.5).sp,
        fontFeatureSettings = "tnum",
    ),
    headlineMedium = TextStyle(
        fontSize = 24.sp,
        lineHeight = 30.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.35).sp,
        fontFeatureSettings = "tnum",
    ),
    headlineSmall = TextStyle(
        fontSize = 20.sp,
        lineHeight = 26.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.25).sp,
        fontFeatureSettings = "tnum",
    ),
    titleLarge = TextStyle(
        fontSize = 18.sp,
        lineHeight = 24.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.15).sp,
        fontFeatureSettings = "tnum",
    ),
    titleMedium = TextStyle(
        fontSize = 16.sp,
        lineHeight = 22.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.1).sp,
        fontFeatureSettings = "tnum",
    ),
    titleSmall = TextStyle(
        fontSize = 14.sp,
        lineHeight = 20.sp,
        fontWeight = FontWeight.SemiBold,
        fontFeatureSettings = "tnum",
    ),
    bodyLarge = TextStyle(
        fontSize = 15.sp,
        lineHeight = 22.sp,
        fontWeight = FontWeight.Normal,
    ),
    bodyMedium = TextStyle(
        fontSize = 14.sp,
        lineHeight = 20.sp,
        fontWeight = FontWeight.Normal,
    ),
    bodySmall = TextStyle(
        fontSize = 13.sp,
        lineHeight = 18.sp,
        fontWeight = FontWeight.Normal,
    ),
    labelLarge = TextStyle(
        fontSize = 14.sp,
        lineHeight = 20.sp,
        fontWeight = FontWeight.Medium,
        letterSpacing = 0.1.sp,
        fontFeatureSettings = "tnum",
    ),
    labelMedium = TextStyle(
        fontSize = 12.sp,
        lineHeight = 16.sp,
        fontWeight = FontWeight.Medium,
        letterSpacing = 0.15.sp,
        fontFeatureSettings = "tnum",
    ),
    labelSmall = TextStyle(
        fontSize = 11.sp,
        lineHeight = 14.sp,
        fontWeight = FontWeight.Medium,
        letterSpacing = 0.2.sp,
        fontFeatureSettings = "tnum",
    ),
)

val DreaminaShapes = Shapes(
    extraSmall = RoundedCornerShape(6.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(10.dp),
    large = RoundedCornerShape(16.dp),
    extraLarge = RoundedCornerShape(20.dp),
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

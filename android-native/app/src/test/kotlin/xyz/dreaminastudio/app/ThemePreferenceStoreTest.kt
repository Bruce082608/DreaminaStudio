package xyz.dreaminastudio.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.StudioPalette
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.core.model.WallpaperPreset

class ThemePreferenceStoreTest {

    @Test
    fun `fresh preferences default to the plain light look`() {
        val decoded = AppearancePreferenceCodec.decode(
            serializedAppearance = null,
            legacyThemeModeRaw = null,
        )
        assertEquals(ThemeMode.LIGHT, decoded.themeMode)
        assertEquals(StudioPalette.SLATE, decoded.palette)
        assertEquals(WallpaperPreset.PURE_MINIMAL, decoded.wallpaperPreset)
        assertTrue(decoded.enableMotionEffects)
    }

    @Test
    fun `appearance settings survive encode and decode round trip`() {
        val custom = AppearanceSettings(
            themeMode = ThemeMode.DARK,
            palette = StudioPalette.MIST_BLUE,
            useDynamicColor = true,
            wallpaperPreset = WallpaperPreset.CINEMA_HERO,
            customWallpaperUri = "content://media/external/images/99",
            wallpaperBlurDp = 24f,
            glassOpacity = 0.85f,
            enableMotionEffects = false,
        )
        val encoded = AppearancePreferenceCodec.encode(custom)
        val decoded = AppearancePreferenceCodec.decode(
            serializedAppearance = encoded,
            legacyThemeModeRaw = ThemeMode.LIGHT.storageValue,
        )
        assertEquals(custom, decoded)
    }

    @Test
    fun `legacy theme mode migrates smoothly onto default appearance`() {
        val migratedDark = AppearancePreferenceCodec.decode(
            serializedAppearance = null,
            legacyThemeModeRaw = ThemeMode.DARK.storageValue,
        )
        assertEquals(ThemeMode.DARK, migratedDark.themeMode)
        assertEquals(StudioPalette.SLATE, migratedDark.palette)
        assertEquals(WallpaperPreset.PURE_MINIMAL, migratedDark.wallpaperPreset)
        assertTrue(migratedDark.enableMotionEffects)

        val migratedSystem = AppearancePreferenceCodec.decode(
            serializedAppearance = " ",
            legacyThemeModeRaw = ThemeMode.SYSTEM.storageValue,
        )
        assertEquals(ThemeMode.SYSTEM, migratedSystem.themeMode)
    }

    @Test
    fun `corrupt serialized json falls back to legacy theme mode or light default`() {
        val fallbackLegacy = AppearancePreferenceCodec.decode(
            serializedAppearance = "{not-valid-json",
            legacyThemeModeRaw = ThemeMode.DARK.storageValue,
        )
        assertEquals(ThemeMode.DARK, fallbackLegacy.themeMode)

        val fallbackDefault = AppearancePreferenceCodec.decode(
            serializedAppearance = "{not-valid-json",
            legacyThemeModeRaw = null,
        )
        assertEquals(AppearancePreferenceCodec.defaultAppearance, fallbackDefault)
    }

    @Test
    fun `the previous default colours move to the new look and keep the other settings`() {
        val saved = AppearanceSettings(
            themeMode = ThemeMode.DARK,
            palette = StudioPalette.IRIS,
            wallpaperPreset = WallpaperPreset.AURORA_LIGHT,
            enableMotionEffects = false,
        )
        val moved = AppearancePreferenceCodec.adoptNewLook(saved)
        assertEquals(
            saved.copy(palette = StudioPalette.SLATE, wallpaperPreset = WallpaperPreset.PURE_MINIMAL),
            moved,
        )
    }

    @Test
    fun `colours or a wallpaper that someone picked stay after the update`() {
        listOf(
            AppearanceSettings(palette = StudioPalette.TURQUOISE, wallpaperPreset = WallpaperPreset.AURORA_LIGHT),
            AppearanceSettings(palette = StudioPalette.IRIS, wallpaperPreset = WallpaperPreset.CINEMA_HERO),
            AppearanceSettings(
                palette = StudioPalette.IRIS,
                wallpaperPreset = WallpaperPreset.AURORA_LIGHT,
                useDynamicColor = true,
            ),
        ).forEach { picked -> assertEquals(picked, AppearancePreferenceCodec.adoptNewLook(picked)) }
    }

    @Test
    fun `legacy stored preferences with showWorkspacePet decode cleanly`() {
        val decoded = AppearancePreferenceCodec.decode(
            serializedAppearance = """{"themeMode":"LIGHT","palette":"MIST_BLUE","showWorkspacePet":true}""",
            legacyThemeModeRaw = null,
        )
        assertEquals(ThemeMode.LIGHT, decoded.themeMode)
        assertEquals(StudioPalette.MIST_BLUE, decoded.palette)
    }
}

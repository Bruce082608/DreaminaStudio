package xyz.dreaminastudio.core.model

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AppearanceModelsTest {

    private val json = Json {
        encodeDefaults = true
        ignoreUnknownKeys = true
    }

    @Test
    fun `default appearance settings use the plain light look`() {
        val defaults = AppearanceSettings()
        assertEquals(ThemeMode.LIGHT, defaults.themeMode)
        assertEquals(StudioPalette.SLATE, defaults.palette)
        assertFalse(defaults.useDynamicColor)
        assertEquals(WallpaperPreset.PURE_MINIMAL, defaults.wallpaperPreset)
        assertEquals("", defaults.customWallpaperUri)
        assertEquals(18f, defaults.wallpaperBlurDp, 0.001f)
        assertEquals(0.78f, defaults.glassOpacity, 0.001f)
        assertTrue(defaults.enableMotionEffects)
    }

    @Test
    fun `studio palette fromStorage resolves valid keys and falls back safely`() {
        StudioPalette.entries.forEach { palette ->
            assertEquals(palette, StudioPalette.fromStorage(palette.storageValue))
        }
        assertEquals(StudioPalette.SLATE, StudioPalette.fromStorage(null))
        assertEquals(StudioPalette.SLATE, StudioPalette.fromStorage(""))
        assertEquals(StudioPalette.SLATE, StudioPalette.fromStorage("unknown_palette"))
    }

    @Test
    fun `wallpaper preset fromStorage resolves valid keys and falls back safely`() {
        WallpaperPreset.entries.forEach { preset ->
            assertEquals(preset, WallpaperPreset.fromStorage(preset.storageValue))
        }
        assertEquals(WallpaperPreset.PURE_MINIMAL, WallpaperPreset.fromStorage(null))
        assertEquals(WallpaperPreset.PURE_MINIMAL, WallpaperPreset.fromStorage(""))
        assertEquals(WallpaperPreset.PURE_MINIMAL, WallpaperPreset.fromStorage("invalid_wallpaper"))
    }

    @Test
    fun `appearance settings survive json serialization round trip`() {
        val original = AppearanceSettings(
            themeMode = ThemeMode.DARK,
            palette = StudioPalette.TURQUOISE,
            useDynamicColor = true,
            wallpaperPreset = WallpaperPreset.CUSTOM,
            customWallpaperUri = "content://media/external/images/media/42",
            wallpaperBlurDp = 24f,
            glassOpacity = 0.84f,
            enableMotionEffects = false,
        )
        val encoded = json.encodeToString(original)
        val decoded = json.decodeFromString<AppearanceSettings>(encoded)
        assertEquals(original, decoded)
    }

    @Test
    fun `appearance settings decode empty json object with defaults`() {
        val decoded = json.decodeFromString<AppearanceSettings>("{}")
        assertEquals(AppearanceSettings(), decoded)
    }

    @Test
    fun `appearance settings ignore legacy showWorkspacePet field during decode`() {
        val decoded = json.decodeFromString<AppearanceSettings>(
            """{"themeMode":"DARK","showWorkspacePet":true}""",
        )
        assertEquals(ThemeMode.DARK, decoded.themeMode)
        assertEquals(StudioPalette.SLATE, decoded.palette)
    }
}

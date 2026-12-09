package xyz.dreaminastudio.app

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.encodeToString
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.StudioPalette
import xyz.dreaminastudio.core.model.ThemeMode
import xyz.dreaminastudio.core.model.WallpaperPreset
import xyz.dreaminastudio.core.network.DreaminaJson

internal object AppearancePreferenceCodec {
    val defaultAppearance: AppearanceSettings = AppearanceSettings(
        themeMode = ThemeMode.LIGHT,
        palette = StudioPalette.IRIS,
        wallpaperPreset = WallpaperPreset.AURORA_LIGHT,
        showWorkspacePet = true,
    )

    fun decode(
        serializedAppearance: String?,
        legacyThemeModeRaw: String?,
    ): AppearanceSettings {
        val raw = serializedAppearance?.trim()?.takeIf { it.isNotEmpty() }
        if (raw != null) {
            runCatching { DreaminaJson.instance.decodeFromString<AppearanceSettings>(raw) }
                .getOrNull()
                ?.let { return it }
        }

        val legacyRaw = legacyThemeModeRaw?.trim()?.takeIf { it.isNotEmpty() }
        if (legacyRaw != null) {
            return defaultAppearance.copy(themeMode = ThemeMode.fromStorage(legacyRaw))
        }

        return defaultAppearance
    }

    fun encode(settings: AppearanceSettings): String =
        DreaminaJson.instance.encodeToString(settings)
}

class ThemePreferenceStore(context: Context) {

    private val prefs: SharedPreferences = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private val _appearance = MutableStateFlow(loadAppearance())
    val appearance: StateFlow<AppearanceSettings> = _appearance.asStateFlow()

    private val _themeMode = MutableStateFlow(_appearance.value.themeMode)
    val themeMode: StateFlow<ThemeMode> = _themeMode.asStateFlow()

    private fun loadAppearance(): AppearanceSettings {
        val decoded = AppearancePreferenceCodec.decode(
            serializedAppearance = prefs.getString(KEY_APPEARANCE_SETTINGS, null),
            legacyThemeModeRaw = if (prefs.contains(KEY_THEME_MODE)) {
                prefs.getString(KEY_THEME_MODE, null)
            } else {
                null
            },
        )
        if (!prefs.contains(KEY_APPEARANCE_SETTINGS) && prefs.contains(KEY_THEME_MODE)) {
            prefs.edit()
                .putString(KEY_APPEARANCE_SETTINGS, AppearancePreferenceCodec.encode(decoded))
                .apply()
        }
        return decoded
    }

    fun setThemeMode(mode: ThemeMode) {
        updateAppearance(_appearance.value.copy(themeMode = mode))
    }

    fun updateAppearance(settings: AppearanceSettings) {
        prefs.edit()
            .putString(KEY_APPEARANCE_SETTINGS, AppearancePreferenceCodec.encode(settings))
            .putString(KEY_THEME_MODE, settings.themeMode.storageValue)
            .apply()
        _appearance.value = settings
        _themeMode.value = settings.themeMode
    }

    companion object {
        private const val PREFS_NAME = "dreamina_native_ui_prefs"
        private const val KEY_THEME_MODE = "theme_mode"
        private const val KEY_APPEARANCE_SETTINGS = "appearance_settings"
    }
}

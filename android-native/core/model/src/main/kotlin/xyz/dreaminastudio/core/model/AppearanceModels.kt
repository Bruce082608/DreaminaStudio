package xyz.dreaminastudio.core.model

import kotlinx.serialization.Serializable

@Serializable
enum class StudioPalette(
    val storageValue: String,
    val label: String,
    val lightAccentHex: Long,
    val darkAccentHex: Long,
    val secondaryGlowHex: Long,
) {
    SLATE("slate", "素蓝", 0xFF355590, 0xFF9DBDF2, 0xFF7C9CCB),
    IRIS("iris", "暮紫", 0xFF565ED8, 0xFFA4A9FF, 0xFF8B92F7),
    MIST_BLUE("mist_blue", "雾蓝", 0xFF3E78C9, 0xFF8DBBFF, 0xFF72A7F2),
    INDIGO_INK("indigo_ink", "黛青", 0xFF2E6F78, 0xFF7FD0DA, 0xFF5BB2BE),
    TURQUOISE("turquoise", "松石", 0xFF2B8A7B, 0xFF7CD9C9, 0xFF57BFA9),
    AMBER("amber", "琥珀", 0xFFB8741E, 0xFFF2BE72, 0xFFE39E45),
    GRAPHITE("graphite", "石墨", 0xFF454542, 0xFFC8C5BC, 0xFF8B8982);

    companion object {
        fun fromStorage(value: String?): StudioPalette =
            entries.firstOrNull { it.storageValue == value } ?: SLATE
    }
}

@Serializable
enum class WallpaperPreset(
    val storageValue: String,
    val label: String,
) {
    AURORA_LIGHT("aurora", "轻盈流光"),
    CINEMA_HERO("cinema", "电影氛围"),
    PURE_MINIMAL("minimal", "极简纯色"),
    CUSTOM("custom", "自定义壁纸");

    companion object {
        fun fromStorage(value: String?): WallpaperPreset =
            entries.firstOrNull { it.storageValue == value } ?: PURE_MINIMAL
    }
}

@Serializable
data class AppearanceSettings(
    val themeMode: ThemeMode = ThemeMode.LIGHT,
    val palette: StudioPalette = StudioPalette.SLATE,
    val useDynamicColor: Boolean = false,
    val wallpaperPreset: WallpaperPreset = WallpaperPreset.PURE_MINIMAL,
    val customWallpaperUri: String = "",
    val wallpaperBlurDp: Float = 18f,
    val glassOpacity: Float = 0.78f,
    val enableMotionEffects: Boolean = true,
)

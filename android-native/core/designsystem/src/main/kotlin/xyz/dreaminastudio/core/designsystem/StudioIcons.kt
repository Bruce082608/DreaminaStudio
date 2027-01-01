package xyz.dreaminastudio.core.designsystem

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.unit.dp

/**
 * The app's one icon set: single-colour line icons with one stroke weight.
 *
 * Outlines are from Lucide 1.98 (ISC License, Copyright (c) 2026 Lucide Icons and Contributors),
 * redrawn here with a thinner stroke. Filled variants mark the selected tab and media controls.
 */
object StudioIcons {
    private const val STROKE = 1.6f

    private fun line(vararg data: String, dots: String? = null, mirror: Boolean = false): Lazy<ImageVector> = lazy(LazyThreadSafetyMode.NONE) {
        ImageVector.Builder(
            defaultWidth = 24.dp, defaultHeight = 24.dp,
            viewportWidth = 24f, viewportHeight = 24f, autoMirror = mirror,
        ).apply {
            data.forEach {
                addPath(
                    pathData = addPathNodes(it),
                    stroke = SolidColor(Color.Black),
                    strokeLineWidth = STROKE,
                    strokeLineCap = StrokeCap.Round,
                    strokeLineJoin = StrokeJoin.Round,
                )
            }
            if (dots != null) addPath(addPathNodes(dots), fill = SolidColor(Color.Black))
        }.build()
    }

    private fun solid(data: String): Lazy<ImageVector> = lazy(LazyThreadSafetyMode.NONE) {
        ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
            .apply { addPath(addPathNodes(data), pathFillType = PathFillType.EvenOdd, fill = SolidColor(Color.Black)) }
            .build()
    }

    val Add: ImageVector by line(
        "M5 12h14",
        "M12 5v14",
    )

    val ArrowBack: ImageVector by line(
        "m12 19-7-7 7-7",
        "M19 12H5",
        mirror = true,
    )

    val ArrowDown: ImageVector by line(
        "M12 5v14",
        "m19 12-7 7-7-7",
    )

    val ArrowForward: ImageVector by line(
        "M5 12h14",
        "m12 5 7 7-7 7",
        mirror = true,
    )

    val ArrowUp: ImageVector by line(
        "m5 12 7-7 7 7",
        "M12 19V5",
    )

    val Audiotrack: ImageVector by line(
        "M2 10v3",
        "M6 6v11",
        "M10 3v18",
        "M14 8v7",
        "M18 5v13",
        "M22 10v3",
    )

    val AutoAwesome: ImageVector by line(
        "M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z",
        "M20 2v4",
        "M22 4h-4",
        "M2 20a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z",
    )

    val BrokenImage: ImageVector by line(
        "M2 2L22 22",
        "M10.41 10.41a2 2 0 1 1-2.83-2.83",
        "M13.5 13.5L6 21",
        "M18 12L21 15",
        "M3.59 3.59A2 2 0 0 0 3 5v14a2 2 0 0 0 2 2h14c.55 0 1.052-.22 1.41-.59",
        "M21 15V5a2 2 0 0 0-2-2H9",
    )

    val Campaign: ImageVector by line(
        "M11 6a13 13 0 0 0 8.4-2.8A1 1 0 0 1 21 4v12a1 1 0 0 1-1.6.8A13 13 0 0 0 11 14H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z",
        "M6 14a12 12 0 0 0 2.4 7.2 2 2 0 0 0 3.2-2.4A8 8 0 0 1 10 14",
        "M8 6v8",
    )

    val Chat: ImageVector by line(
        "M2.992 16.342a2 2 0 0 1 .094 1.167l-1.065 3.29a1 1 0 0 0 1.236 1.168l3.413-.998a2 2 0 0 1 1.099.092 10 10 0 1 0-4.777-4.719",
    )

    val Check: ImageVector by line(
        "M20 6 9 17l-5-5",
    )

    val ChevronRight: ImageVector by line(
        "m9 18 6-6-6-6",
        mirror = true,
    )

    val Close: ImageVector by line(
        "M18 6 6 18",
        "m6 6 12 12",
    )

    val Collections: ImageVector by line(
        "m22 11-1.296-1.296a2.4 2.4 0 0 0-3.408 0L11 16",
        "M4 8a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2",
        "M10 2h10a2 2 0 0 1 2 2v10a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2z",
        dots = "M12 7a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z",
    )

    val ContentCopy: ImageVector by line(
        "M10 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2z",
        "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2",
    )

    val CreateNewFolder: ImageVector by line(
        "M12 10v6",
        "M9 13h6",
        "M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z",
    )

    val DeleteOutline: ImageVector by line(
        "M10 11v6",
        "M14 11v6",
        "M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6",
        "M3 6h18",
        "M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2",
    )

    val Description: ImageVector by line(
        "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z",
        "M14 2v5a1 1 0 0 0 1 1h5",
        "M10 9H8",
        "M16 13H8",
        "M16 17H8",
    )

    val Devices: ImageVector by line(
        "M10 14v4",
        "M18 5a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h7",
        "M7 18h4",
        "M17 9h3a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-3a2 2 0 0 1 -2 -2v-8a2 2 0 0 1 2 -2z",
    )

    val Dns: ImageVector by line(
        "M4 2h16a2 2 0 0 1 2 2v4a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-4a2 2 0 0 1 2 -2z",
        "M4 14h16a2 2 0 0 1 2 2v4a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-4a2 2 0 0 1 2 -2z",
        "M6 6L6.01 6",
        "M6 18L6.01 18",
    )

    val Download: ImageVector by line(
        "M12 15V3",
        "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4",
        "m7 10 5 5 5-5",
    )

    val DriveFileMove: ImageVector by line(
        "M2 13h8",
        "M2 9V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H20a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-1",
        "m7 16 3-3-3-3",
    )

    val ErrorOutline: ImageVector by line(
        "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0z",
        "M12 8L12 12",
        "M12 16L12.01 16",
    )

    val ExpandLess: ImageVector by line(
        "m18 15-6-6-6 6",
    )

    val ExpandMore: ImageVector by line(
        "m6 9 6 6 6-6",
    )

    val FilterList: ImageVector by line(
        "M2 5h20",
        "M6 12h12",
        "M9 19h6",
    )

    val Folder: ImageVector by line(
        "M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z",
    )

    val Fullscreen: ImageVector by line(
        "M8 3H5a2 2 0 0 0-2 2v3",
        "M21 8V5a2 2 0 0 0-2-2h-3",
        "M3 16v3a2 2 0 0 0 2 2h3",
        "M16 21h3a2 2 0 0 0 2-2v-3",
    )

    val Gauge: ImageVector by line(
        "m12 14 4-4",
        "M3.34 19a10 10 0 1 1 17.32 0",
    )

    val HighQuality: ImageVector by line(
        "M3.85 8.62a4 4 0 0 1 4.78-4.77 4 4 0 0 1 6.74 0 4 4 0 0 1 4.78 4.78 4 4 0 0 1 0 6.74 4 4 0 0 1-4.77 4.78 4 4 0 0 1-6.75 0 4 4 0 0 1-4.78-4.77 4 4 0 0 1 0-6.76",
        "m16 9-5.5 5.5L8 12",
    )

    val Image: ImageVector by line(
        "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2z",
        "M7 9a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z",
        "m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21",
    )

    val Info: ImageVector by line(
        "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0z",
        "M12 16v-4",
        "M12 8h.01",
    )

    val Landscape: ImageVector by line(
        "M9.895 2.553a1 1 0 0 0-1.777-.021l-.061.135-6 17A1 1 0 0 0 3 21h18a1 1 0 0 0 .942-1.336l-5-14a1 1 0 0 0-1.717-.296l-1.208 1.993a1 1 0 0 1-1.752-.067z",
    )

    val Layers: ImageVector by line(
        "M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z",
        "M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12",
        "M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17",
    )

    val Lightbulb: ImageVector by line(
        "M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5",
        "M9 18h6",
        "M10 22h4",
    )

    val Logout: ImageVector by line(
        "m16 17 5-5-5-5",
        "M21 12H9",
        "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4",
        mirror = true,
    )

    val Menu: ImageVector by line(
        "M2.5 7.4h19",
        "M2.5 17h11.2",
    )

    val MoreHoriz: ImageVector by line(
        "M11 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z",
        "M18 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z",
        "M4 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z",
    )

    val Movie: ImageVector by line(
        "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2z",
        "M7 3v18",
        "M3 7.5h4",
        "M3 12h18",
        "M3 16.5h4",
        "M17 3v18",
        "M17 7.5h4",
        "M17 16.5h4",
    )

    val MovieCreation: ImageVector by line(
        "m12.296 3.464 3.02 3.956",
        "M20.2 6 3 11l-.9-2.4c-.3-1.1.3-2.2 1.3-2.5l13.5-4c1.1-.3 2.2.3 2.5 1.3z",
        "M3 11h18v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
        "m6.18 5.276 3.1 3.899",
    )

    val NewChat: ImageVector by line(
        "M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7",
        "M18.375 2.625a1 1 0 0 1 3 3l-9.013 9.014a2 2 0 0 1-.853.505l-2.873.84a.5.5 0 0 1-.62-.62l.84-2.873a2 2 0 0 1 .506-.852z",
    )

    val Notifications: ImageVector by line(
        "M10.268 21a2 2 0 0 0 3.464 0",
        "M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326",
    )

    val OpenInNew: ImageVector by line(
        "M21 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h6",
        "m21 3-9 9",
        "M15 3h6v6",
    )

    val Palette: ImageVector by line(
        "M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z",
        dots = "M12.45 6.5a1.05 1.05 0 1 0 2.1 0a1.05 1.05 0 1 0 -2.1 0zM16.45 10.5a1.05 1.05 0 1 0 2.1 0a1.05 1.05 0 1 0 -2.1 0zM5.45 12.5a1.05 1.05 0 1 0 2.1 0a1.05 1.05 0 1 0 -2.1 0zM7.45 7.5a1.05 1.05 0 1 0 2.1 0a1.05 1.05 0 1 0 -2.1 0z",
    )

    val Pause: ImageVector by line(
        "M15 3h3a1 1 0 0 1 1 1v16a1 1 0 0 1 -1 1h-3a1 1 0 0 1 -1 -1v-16a1 1 0 0 1 1 -1z",
        "M6 3h3a1 1 0 0 1 1 1v16a1 1 0 0 1 -1 1h-3a1 1 0 0 1 -1 -1v-16a1 1 0 0 1 1 -1z",
    )

    val Person: ImageVector by line(
        "M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2",
        "M8 7a4 4 0 1 0 8 0a4 4 0 1 0 -8 0z",
    )

    val Pin: ImageVector by line(
        "M12 17v5",
        "M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z",
    )

    val Refresh: ImageVector by line(
        "M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8",
        "M21 3v5h-5",
        "M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16",
        "M8 16H3v5",
    )

    val Remove: ImageVector by line(
        "M5 12h14",
    )

    val Rename: ImageVector by line(
        "M2 11.5V5a2 2 0 0 1 2-2h3.9c.7 0 1.3.3 1.7.9l.8 1.2c.4.6 1 .9 1.7.9H20a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-9.5",
        "M11.378 13.626a1 1 0 1 0-3.004-3.004l-5.01 5.012a2 2 0 0 0-.506.854l-.837 2.87a.5.5 0 0 0 .62.62l2.87-.837a2 2 0 0 0 .854-.506z",
    )

    val Repeat: ImageVector by line(
        "m17 2 4 4-4 4",
        "M3 11v-1a4 4 0 0 1 4-4h14",
        "m7 22-4-4 4-4",
        "M21 13v1a4 4 0 0 1-4 4H3",
    )

    val RepeatOne: ImageVector by line(
        "m17 2 4 4-4 4",
        "M3 11v-1a4 4 0 0 1 4-4h14",
        "m7 22-4-4 4-4",
        "M21 13v1a4 4 0 0 1-4 4H3",
        "M11 10h1v4",
    )

    val Replay: ImageVector by line(
        "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8",
        "M3 3v5h5",
    )

    val Schedule: ImageVector by line(
        "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0z",
        "M12 6v6l4 2",
    )

    val Search: ImageVector by line(
        "m21 21-4.34-4.34",
        "M3 11a8 8 0 1 0 16 0a8 8 0 1 0 -16 0z",
    )

    val Settings: ImageVector by line(
        "M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915",
        "M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
    )

    val Share: ImageVector by line(
        "M12 2v13",
        "m16 6-4-4-4 4",
        "M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8",
    )

    val Shield: ImageVector by line(
        "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z",
    )

    val StopCircle: ImageVector by line(
        "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0z",
        "M10 9h4a1 1 0 0 1 1 1v4a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1z",
    )

    val SwapHoriz: ImageVector by line(
        "M8 3 4 7l4 4",
        "M4 7h16",
        "m16 21 4-4-4-4",
        "M20 17H4",
    )

    val SystemUpdate: ImageVector by line(
        "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1 -2 2h-8a2 2 0 0 1 -2 -2v-16a2 2 0 0 1 2 -2z",
        "M12 18h.01",
    )

    val Tabs: ImageVector by line(
        "M4 3h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1z",
        "M15 3h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1z",
        "M15 14h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1z",
        "M4 14h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1z",
    )

    val Toll: ImageVector by line(
        "M13.744 17.736a6 6 0 1 1-7.48-7.48",
        "M15 6h1v4",
        "m6.134 14.768.866-.5 2 3.464",
        "M10 8a6 6 0 1 0 12 0a6 6 0 1 0 -12 0z",
    )

    val Tune: ImageVector by line(
        "M10 5H3",
        "M12 19H3",
        "M14 3v4",
        "M16 17v4",
        "M21 12h-9",
        "M21 19h-5",
        "M21 5h-7",
        "M8 10v4",
        "M8 12H3",
    )

    val Unpin: ImageVector by line(
        "M12 17v5",
        "M15 9.34V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H7.89",
        "m2 2 20 20",
        "M9 9v1.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h11",
    )

    val VideoFile: ImageVector by line(
        "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z",
        "M14 2v5a1 1 0 0 0 1 1h5",
        "M15.033 13.44a.647.647 0 0 1 0 1.12l-4.065 2.352a.645.645 0 0 1-.968-.56v-4.704a.645.645 0 0 1 .967-.56z",
    )

    val Videocam: ImageVector by line(
        "m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5",
        "M4 6h10a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2v-8a2 2 0 0 1 2 -2z",
    )

    val Visibility: ImageVector by line(
        "M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0",
        "M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
    )

    val VisibilityOff: ImageVector by line(
        "M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.8 10.8 0 0 1-1.444 2.49",
        "M14.084 14.158a3 3 0 0 1-4.242-4.242",
        "M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143",
        "m2 2 20 20",
    )

    val VolumeOff: ImageVector by line(
        "M11 4.702a.7.7 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.7.7 0 0 0 11 19.298z",
        "m16.5 14.5 5-5",
        "m16.5 9.5 5 5",
    )

    val VolumeUp: ImageVector by line(
        "M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z",
        "M16 9a5 5 0 0 1 0 6",
        "M19.364 18.364a9 9 0 0 0 0-12.728",
    )

    val AssetsFilled: ImageVector by solid(
        "M5 2.2Q4.25 2.2 3.6 2.58Q2.95 2.95 2.58 3.6Q2.2 4.25 2.2 5L2.2 19Q2.2 19.75 2.58 20.4Q2.95 21.05 3.6 21.42Q4.25 21.8 5 21.8L5.65 21.8Q5.52 21.73 5.4 21.6Q5.1 21.3 5.1 21Q5.1 20.7 5.4 20.4L14.49 11.31Q15.03 10.77 15.76 10.58Q16.5 10.38 17.24 10.58Q17.97 10.77 18.52 11.31L21.6 14.4Q21.73 14.52 21.8 14.65L21.8 5Q21.8 4.25 21.42 3.6Q21.05 2.95 20.4 2.58Q19.75 2.2 19 2.2ZM20.4 15.6L17.31 12.52Q17.1 12.3 16.8 12.22Q16.5 12.14 16.2 12.22Q15.9 12.3 15.69 12.52L6.6 21.6Q6.48 21.73 6.35 21.8L19 21.8Q19.75 21.8 20.4 21.42Q21.05 21.05 21.42 20.4Q21.8 19.75 21.8 19L21.8 15.35Q21.73 15.48 21.6 15.6Q21.3 15.9 21 15.9Q20.7 15.9 20.4 15.6Z",
    )

    val CreateFilled: ImageVector by solid(
        "M12 22.8L12.25 22.8Q12.82 22.8 13.34 22.55Q13.86 22.31 14.22 21.86Q14.59 21.42 14.73 20.86Q14.86 20.3 14.75 19.74Q14.63 19.18 14.29 18.72L13.99 18.32Q13.86 18.15 13.82 17.94Q13.78 17.73 13.83 17.52Q13.88 17.31 14.01 17.15Q14.15 16.98 14.34 16.89Q14.54 16.8 14.75 16.8L17 16.8Q18.55 16.8 19.9 16.02Q21.25 15.25 22.02 13.9Q22.8 12.55 22.8 11Q22.8 8.35 21.33 6.07Q19.88 3.8 17.37 2.5Q14.87 1.2 12 1.2Q9.11 1.2 6.6 2.65Q4.09 4.09 2.65 6.6Q1.2 9.11 1.2 12Q1.2 14.89 2.65 17.4Q4.09 19.91 6.6 21.35Q9.11 22.8 12 22.8ZM7.15 7.5C7.15 7.26 7.21 7.03 7.33 6.82C7.45 6.62 7.62 6.45 7.82 6.33C8.03 6.21 8.26 6.15 8.5 6.15C8.74 6.15 8.97 6.21 9.18 6.33C9.38 6.45 9.55 6.62 9.67 6.82C9.79 7.03 9.85 7.26 9.85 7.5C9.85 7.7 9.8 7.9 9.72 8.09C9.63 8.27 9.5 8.43 9.34 8.56C9.18 8.68 9 8.77 8.8 8.82C8.6 8.86 8.4 8.86 8.2 8.82C8 8.77 7.82 8.68 7.66 8.56C7.5 8.43 7.37 8.27 7.28 8.09C7.2 7.9 7.15 7.7 7.15 7.5ZM16.15 10.5C16.15 10.3 16.2 10.1 16.28 9.91C16.37 9.73 16.5 9.57 16.66 9.44C16.82 9.32 17 9.23 17.2 9.18C17.4 9.14 17.6 9.14 17.8 9.18C18 9.23 18.18 9.32 18.34 9.44C18.5 9.57 18.63 9.73 18.72 9.91C18.8 10.1 18.85 10.3 18.85 10.5C18.85 10.7 18.8 10.9 18.72 11.09C18.63 11.27 18.5 11.43 18.34 11.56C18.18 11.68 18 11.77 17.8 11.82C17.6 11.86 17.4 11.86 17.2 11.82C17 11.77 16.82 11.68 16.66 11.56C16.5 11.43 16.37 11.27 16.28 11.09C16.2 10.9 16.15 10.7 16.15 10.5Z",
    )

    val DirectorFilled: ImageVector by solid(
        "M20.42 6.77Q20.43 6.77 20.44 6.76Q21.2 6.53 20.96 5.76L20.17 3.17Q19.39 0.59 16.67 1.33L3.17 5.33Q0.59 6.11 1.33 8.81Q1.34 8.85 1.35 8.88L2.2 11.15L2.2 19Q2.2 19.75 2.58 20.4Q2.95 21.05 3.6 21.42Q4.25 21.8 5 21.8L19 21.8Q19.75 21.8 20.4 21.42Q21.05 21.05 21.42 20.4Q21.8 19.75 21.8 19L21.8 11Q21.8 10.2 21 10.2L8.62 10.2ZM6.77 4.81L9.87 8.71Q10.33 9.3 9.75 9.76Q9.16 10.23 8.69 9.64L5.59 5.74Q5.13 5.16 5.71 4.69Q6.3 4.22 6.77 4.81ZM3 10.25Q2.25 10.25 2.25 11Q2.25 11.75 3 11.75L21 11.75Q21.75 11.75 21.75 11Q21.75 10.25 21 10.25Z",
    )

    val PlayFilled: ImageVector by solid(
        "M4.2 5L4.2 19Q4.2 19.6 4.44 20.14Q4.69 20.69 5.13 21.08Q5.57 21.48 6.14 21.67Q6.71 21.85 7.3 21.78Q7.9 21.72 8.41 21.42L20.41 14.42Q21.06 14.04 21.43 13.39Q21.8 12.75 21.8 12Q21.8 11.25 21.43 10.6Q21.05 9.95 20.41 9.58L8.41 2.58Q7.9 2.28 7.3 2.22Q6.71 2.15 6.14 2.33Q5.57 2.52 5.13 2.92Q4.69 3.31 4.44 3.86Q4.2 4.4 4.2 5Z",
    )

    val StopFilled: ImageVector by solid(
        "M7.5 5.2Q6.88 5.2 6.35 5.51Q5.82 5.82 5.51 6.35Q5.2 6.88 5.2 7.5L5.2 16.5Q5.2 17.12 5.51 17.65Q5.82 18.18 6.35 18.49Q6.88 18.8 7.5 18.8L16.5 18.8Q17.12 18.8 17.65 18.49Q18.18 18.18 18.49 17.65Q18.8 17.12 18.8 16.5L18.8 7.5Q18.8 6.88 18.49 6.35Q18.18 5.82 17.65 5.51Q17.12 5.2 16.5 5.2Z",
    )

    val TasksFilled: ImageVector by solid(
        "M4 2.2L9 2.2Q9.48 2.2 9.9 2.44Q10.32 2.68 10.56 3.1Q10.8 3.52 10.8 4L10.8 9Q10.8 9.48 10.56 9.9Q10.32 10.32 9.9 10.56Q9.48 10.8 9 10.8L4 10.8Q3.52 10.8 3.1 10.56Q2.68 10.32 2.44 9.9Q2.2 9.48 2.2 9L2.2 4Q2.2 3.52 2.44 3.1Q2.68 2.68 3.1 2.44Q3.52 2.2 4 2.2ZM15 2.2L20 2.2Q20.48 2.2 20.9 2.44Q21.32 2.68 21.56 3.1Q21.8 3.52 21.8 4L21.8 9Q21.8 9.48 21.56 9.9Q21.32 10.32 20.9 10.56Q20.48 10.8 20 10.8L15 10.8Q14.52 10.8 14.1 10.56Q13.68 10.32 13.44 9.9Q13.2 9.48 13.2 9L13.2 4Q13.2 3.52 13.44 3.1Q13.68 2.68 14.1 2.44Q14.52 2.2 15 2.2ZM4 13.2L9 13.2Q9.48 13.2 9.9 13.44Q10.32 13.68 10.56 14.1Q10.8 14.52 10.8 15L10.8 20Q10.8 20.48 10.56 20.9Q10.32 21.32 9.9 21.56Q9.48 21.8 9 21.8L4 21.8Q3.52 21.8 3.1 21.56Q2.68 21.32 2.44 20.9Q2.2 20.48 2.2 20L2.2 15Q2.2 14.52 2.44 14.1Q2.68 13.68 3.1 13.44Q3.52 13.2 4 13.2ZM15 13.2Q14.52 13.2 14.1 13.44Q13.68 13.68 13.44 14.1Q13.2 14.52 13.2 15L13.2 20Q13.2 20.48 13.44 20.9Q13.68 21.32 14.1 21.56Q14.52 21.8 15 21.8L20 21.8Q20.48 21.8 20.9 21.56Q21.32 21.32 21.56 20.9Q21.8 20.48 21.8 20L21.8 15Q21.8 14.52 21.56 14.1Q21.32 13.68 20.9 13.44Q20.48 13.2 20 13.2Z",
    )
}

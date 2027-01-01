package xyz.dreaminastudio.core.designsystem

import android.graphics.Color
import android.os.Build
import android.view.WindowManager
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.window.DialogWindowProvider

/** How the window of the dialog around the caller comes and goes. The system moves it, so it also leaves smoothly. */
@Composable
fun StudioDialogMotion() {
    val window = (LocalView.current.parent as? DialogWindowProvider)?.window ?: return
    val style = if (DreaminaTheme.motion.on) R.style.StudioDialogMotion else 0
    SideEffect { window.setWindowAnimations(style) }
}

/**
 * For a dialog that fills the screen and draws its own way in and out: no dimming by the system,
 * and only a short fade should it be removed at once.
 */
@Composable
fun StudioStageMotion() {
    val window = (LocalView.current.parent as? DialogWindowProvider)?.window ?: return
    val style = if (DreaminaTheme.motion.on) R.style.StudioStageMotion else 0
    SideEffect {
        window.setWindowAnimations(style)
        window.setDimAmount(0f)
    }
}

/**
 * Lets the window of a full-screen dialog reach every edge. Left alone, it stops at the system
 * bars on phones with a camera cutout, and the page behind shows in a strip above and below.
 */
@Composable
internal fun StudioStageWindow() {
    val window = (LocalView.current.parent as? DialogWindowProvider)?.window ?: return
    SideEffect {
        // Otherwise the system paints its bars black before the picture has started to grow.
        @Suppress("DEPRECATION")
        window.statusBarColor = Color.TRANSPARENT
        @Suppress("DEPRECATION")
        window.navigationBarColor = Color.TRANSPARENT
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) window.isNavigationBarContrastEnforced = false
        window.setLayout(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT)
        window.attributes = window.attributes.apply {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                fitInsetsTypes = 0
                fitInsetsSides = 0
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            }
        }
    }
}

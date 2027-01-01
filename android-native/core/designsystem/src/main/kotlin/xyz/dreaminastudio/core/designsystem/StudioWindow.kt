package xyz.dreaminastudio.core.designsystem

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

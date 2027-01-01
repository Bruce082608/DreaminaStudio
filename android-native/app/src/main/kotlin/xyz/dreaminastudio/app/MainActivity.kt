package xyz.dreaminastudio.app

import android.Manifest
import android.animation.ValueAnimator
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.core.content.IntentCompat
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.util.Locale
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.SessionState
import xyz.dreaminastudio.core.model.ThemeMode

sealed interface PendingShareAction {
    data class SharedText(val text: String) : PendingShareAction
    data class SharedMedia(val uri: Uri, val isVideo: Boolean) : PendingShareAction
}

class MainActivity : ComponentActivity() {

    private val _pendingShareAction = MutableStateFlow<PendingShareAction?>(null)
    val pendingShareAction: StateFlow<PendingShareAction?> = _pendingShareAction.asStateFlow()

    override fun onCreate(savedInstanceState: Bundle?) {
        // The app's opening screen starts with the same ring in the same place, so the system's goes without a fade.
        installSplashScreen().setOnExitAnimationListener { it.remove() }
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val container = (application as DreaminaApplication).container

        if (savedInstanceState == null) {
            handleIncomingIntent(intent, container)
        }

        setContent {
            val appearance by container.themePreferenceStore.appearance.collectAsStateWithLifecycle()
            val session by container.authRepository.session.collectAsStateWithLifecycle()
            val shareAction by pendingShareAction.collectAsStateWithLifecycle()
            val updateDialogState by container.appUpdateController.uiState.collectAsStateWithLifecycle()

            LaunchedEffect(Unit) {
                container.appUpdateController.checkOnStartup()
            }

            // "Remove animations" in the system settings wins over the app's own switch.
            var systemMotion by remember { mutableStateOf(ValueAnimator.areAnimatorsEnabled()) }
            val lifecycleOwner = LocalLifecycleOwner.current
            var isFirstResume by rememberSaveable { mutableStateOf(true) }
            DisposableEffect(lifecycleOwner) {
                var stoppedAt: Long? = null
                val observer = LifecycleEventObserver { _, event ->
                    if (event == Lifecycle.Event.ON_STOP) stoppedAt = SystemClock.elapsedRealtime()
                    if (event == Lifecycle.Event.ON_RESUME) {
                        systemMotion = ValueAnimator.areAnimatorsEnabled()
                        stoppedAt?.let { container.onForeground(SystemClock.elapsedRealtime() - it) }
                        stoppedAt = null
                        if (isFirstResume) {
                            isFirstResume = false
                        } else {
                            container.appUpdateController.onAppResumed(this@MainActivity)
                        }
                    }
                }
                lifecycleOwner.lifecycle.addObserver(observer)
                onDispose {
                    lifecycleOwner.lifecycle.removeObserver(observer)
                }
            }

            val systemDark = isSystemInDarkTheme()
            val isDark = when (appearance.themeMode) {
                ThemeMode.SYSTEM -> systemDark
                ThemeMode.LIGHT -> false
                ThemeMode.DARK -> true
            }

            LaunchedEffect(isDark) {
                val controller = WindowInsetsControllerCompat(window, window.decorView)
                controller.isAppearanceLightStatusBars = !isDark
                controller.isAppearanceLightNavigationBars = !isDark
            }

            val notificationPermissionLauncher = rememberLauncherForActivityResult(
                contract = ActivityResultContracts.RequestPermission(),
            ) { _ ->
                // Flag already persisted before launch so user is only prompted once.
            }

            LaunchedEffect(session) {
                if (session is SessionState.Authenticated &&
                    Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                ) {
                    val granted = ContextCompat.checkSelfPermission(
                        this@MainActivity,
                        Manifest.permission.POST_NOTIFICATIONS,
                    ) == PackageManager.PERMISSION_GRANTED
                    if (!granted && !hasPromptedNotificationPermission()) {
                        markNotificationPermissionPrompted()
                        notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                    }
                }
            }

            DreaminaTheme(appearance = appearance.copy(enableMotionEffects = appearance.enableMotionEffects && systemMotion)) {
                DreaminaNavHost(
                    container = container,
                    pendingShareAction = shareAction,
                    onConsumePendingShare = ::consumePendingShare,
                )

                AppUpdateSheet(
                    state = updateDialogState,
                    onStartDownload = {
                        container.appUpdateController.startDownloadAndAutoInstall(this@MainActivity)
                    },
                    onCancelDownload = container.appUpdateController::cancelDownload,
                    onOpenInstallPermissionSettings = {
                        container.appUpdateController.openInstallPermissionSettings(this@MainActivity)
                    },
                    onRetryLaunchInstaller = {
                        container.appUpdateController.retryLaunchInstaller(this@MainActivity)
                    },
                    onSnooze = container.appUpdateController::snoozeUpdate,
                    onSkipVersion = container.appUpdateController::skipVersion,
                    resolveBrowserDownloadUrl = container.appUpdateController::resolveBrowserDownloadUrl,
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val container = (application as DreaminaApplication).container
        handleIncomingIntent(intent, container)
    }

    fun consumePendingShare() {
        _pendingShareAction.value = null
    }

    private fun handleIncomingIntent(intent: Intent?, container: AppContainer) {
        if (intent == null) return
        if (intent.getBooleanExtra(DreaminaSystemNotifier.EXTRA_OPEN_UPDATE_SHEET, false)) {
            intent.removeExtra(DreaminaSystemNotifier.EXTRA_OPEN_UPDATE_SHEET)
            container.appUpdateController.openUpdateSheet()
        }
        if (intent.action != Intent.ACTION_SEND) return
        val mimeType = intent.type?.lowercase(Locale.US).orEmpty()
        when {
            mimeType.startsWith("image/") || mimeType.startsWith("video/") -> {
                val streamUri = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java)
                if (streamUri != null) {
                    _pendingShareAction.value = PendingShareAction.SharedMedia(
                        uri = streamUri,
                        isVideo = mimeType.startsWith("video/"),
                    )
                }
            }

            mimeType.startsWith("text/") || intent.hasExtra(Intent.EXTRA_TEXT) -> {
                val text = intent.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty()
                if (text.isNotEmpty()) {
                    _pendingShareAction.value = PendingShareAction.SharedText(text)
                }
            }

            else -> {
                val streamUri = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java)
                if (streamUri != null) {
                    val resolvedType = contentResolver.getType(streamUri)?.lowercase(Locale.US).orEmpty()
                    _pendingShareAction.value = PendingShareAction.SharedMedia(
                        uri = streamUri,
                        isVideo = resolvedType.startsWith("video/"),
                    )
                }
            }
        }
    }

    private fun hasPromptedNotificationPermission(): Boolean =
        getSharedPreferences(PREFS_SYSTEM, MODE_PRIVATE)
            .getBoolean(KEY_PROMPTED_NOTIFICATIONS, false)

    private fun markNotificationPermissionPrompted() {
        getSharedPreferences(PREFS_SYSTEM, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_PROMPTED_NOTIFICATIONS, true)
            .apply()
    }

    companion object {
        private const val PREFS_SYSTEM = "dreamina_native_system_prefs"
        private const val KEY_PROMPTED_NOTIFICATIONS = "prompted_post_notifications"
    }
}

package xyz.dreaminastudio.app

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioOpening
import xyz.dreaminastudio.core.designsystem.studioArrive
import xyz.dreaminastudio.core.model.SessionState
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.feature.assets.AssetsViewModel
import xyz.dreaminastudio.feature.auth.AuthScreen
import xyz.dreaminastudio.feature.auth.AuthViewModel
import xyz.dreaminastudio.feature.create.CreateViewModel
import xyz.dreaminastudio.feature.director.DirectorViewModel
import xyz.dreaminastudio.feature.inspiration.InspirationViewModel
import xyz.dreaminastudio.feature.profile.ProfileCenterViewModel
import xyz.dreaminastudio.feature.tasks.TasksViewModel

@Composable
fun DreaminaNavHost(
    container: AppContainer,
    pendingShareAction: PendingShareAction?,
    onConsumePendingShare: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val session by container.authRepository.session.collectAsStateWithLifecycle()
    val appearance by container.themePreferenceStore.appearance.collectAsStateWithLifecycle()
    val activeBanner by container.notificationsRepository.activeBanner.collectAsStateWithLifecycle()
    val unreadCount by container.notificationsRepository.unreadCount.collectAsStateWithLifecycle()
    val updateDialogState by container.appUpdateController.uiState.collectAsStateWithLifecycle()
    var openedIn by rememberSaveable { mutableLongStateOf(0L) }

    val features: SessionViewModels = viewModel()
    LaunchedEffect(container, features) {
        launch {
            container.authRepository.session.collect { state ->
                features.select(if (state is SessionState.Authenticated) container.authRepository.loginIdentity else null)
            }
        }
        launch { container.authRepository.bootstrap() }
        launch { container.contractRepository.syncContract() }
    }

    Box(modifier.fillMaxSize().background(DreaminaTheme.colors.bg)) {
        when (val current = session) {
            SessionState.Loading -> Unit
            SessionState.Unauthenticated -> {
                val authViewModel: AuthViewModel = viewModel(
                    factory = AuthViewModel.factory(
                        authRepository = container.authRepository,
                        contractRepository = container.contractRepository,
                        serverConfigStore = container.serverConfigStore,
                    ),
                )
                AuthScreen(
                    viewModel = authViewModel,
                    modifier = Modifier.studioArrive(rise = 0.dp),
                )
            }
            is SessionState.Authenticated -> {
                val context = LocalContext.current
                features.select(container.authRepository.loginIdentity)
                val userKey = current.user.id
                val createViewModel: CreateViewModel = viewModel(
                    viewModelStoreOwner = features,
                    key = "create_$userKey",
                    factory = CreateViewModel.factory(
                        contractRepository = container.contractRepository,
                        runsRepository = container.runsRepository,
                        uploadRepository = container.uploadRepository,
                        authRepository = container.authRepository,
                        serverConfigStore = container.serverConfigStore,
                    ),
                )
                val tasksViewModel: TasksViewModel = viewModel(
                    viewModelStoreOwner = features,
                    key = "tasks_$userKey",
                    factory = TasksViewModel.factory(
                        runsRepository = container.runsRepository,
                        contractRepository = container.contractRepository,
                        authRepository = container.authRepository,
                        serverConfigStore = container.serverConfigStore,
                        mediaExportManager = container.mediaExportManager,
                    ),
                )
                val directorViewModel: DirectorViewModel = viewModel(
                    viewModelStoreOwner = features,
                    key = "director_$userKey",
                    factory = DirectorViewModel.factory(
                        context = context,
                        userId = userKey,
                        directorRepository = container.directorRepository,
                        uploadRepository = container.uploadRepository,
                        authRepository = container.authRepository,
                        serverConfigStore = container.serverConfigStore,
                    ),
                )
                val assetsViewModel: AssetsViewModel = viewModel(
                    viewModelStoreOwner = features,
                    key = "assets_$userKey",
                    factory = AssetsViewModel.factory(
                        assetsRepository = container.assetsRepository,
                        serverConfigStore = container.serverConfigStore,
                    ),
                )
                val inspirationViewModel: InspirationViewModel = viewModel(
                    viewModelStoreOwner = features,
                    key = "inspiration_$userKey",
                    factory = InspirationViewModel.factory(
                        inspirationRepository = container.inspirationRepository,
                        uploadRepository = container.uploadRepository,
                        assetsRepository = container.assetsRepository,
                        serverConfigStore = container.serverConfigStore,
                    ),
                )
                val profileCenterViewModel: ProfileCenterViewModel = viewModel(
                    viewModelStoreOwner = features,
                    key = "profile_center_$userKey",
                    factory = ProfileCenterViewModel.factory(
                        context = context,
                        user = current.user,
                        authRepository = container.authRepository,
                        profileRepository = container.profileRepository,
                        billingRepository = container.billingRepository,
                        notificationsRepository = container.notificationsRepository,
                        contractRepository = container.contractRepository,
                        serverConfigStore = container.serverConfigStore,
                        appUpdateManager = container.appUpdateManager,
                        currentVersionCode = BuildConfig.VERSION_CODE,
                        currentVersionName = BuildConfig.VERSION_NAME,
                    ),
                )
                MainShellScreen(
                    user = current.user,
                    offlineDegraded = current.offlineDegraded,
                    appearance = appearance,
                    onSelectTheme = container.themePreferenceStore::setThemeMode,
                    onUpdateAppearance = container.themePreferenceStore::updateAppearance,
                    okHttpClient = container.okHttpClient,
                    activeBanner = activeBanner,
                    unreadCount = unreadCount,
                    onDismissBanner = { bannerId ->
                        container.notificationsRepository.dismissBanner(bannerId)
                    },
                    pendingShareAction = pendingShareAction,
                    onConsumePendingShare = onConsumePendingShare,
                    createViewModel = createViewModel,
                    tasksViewModel = tasksViewModel,
                    directorViewModel = directorViewModel,
                    assetsViewModel = assetsViewModel,
                    inspirationViewModel = inspirationViewModel,
                    profileCenterViewModel = profileCenterViewModel,
                    availableUpdateRelease = updateDialogState.availableRelease,
                    onOpenGlobalUpdateSheet = container.appUpdateController::openUpdateSheet,
                    onCheckGlobalUpdate = container.appUpdateController::checkManually,
                    isCheckingGlobalUpdate = updateDialogState.downloadState is UpdateDownloadState.Checking,
                    globalUpToDateFeedback = updateDialogState.upToDateFeedback,
                    globalUpdateError = (updateDialogState.downloadState as? UpdateDownloadState.Error)
                        ?.takeIf { !updateDialogState.isSheetVisible }
                        ?.message,
                    modifier = Modifier.studioArrive(rise = 0.dp),
                )
            }
        }
        // Lies on top, so that the first page shows through as it leaves.
        if (session == SessionState.Loading || openedIn != ThisProcess) {
            StudioOpening(
                ready = session != SessionState.Loading,
                landsOnPage = session is SessionState.Authenticated,
                onDone = { openedIn = ThisProcess },
            )
        }
    }
}

/** Tells one run of the app from the next, so that the opening plays once per start and not when the screen turns. */
private val ThisProcess = System.nanoTime()

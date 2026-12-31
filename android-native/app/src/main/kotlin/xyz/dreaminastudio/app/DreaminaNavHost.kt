package xyz.dreaminastudio.app

import androidx.compose.ui.res.stringResource
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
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

    when (val current = session) {
        SessionState.Loading -> BootstrapScreen(modifier = modifier)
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
                modifier = modifier,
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
                modifier = modifier,
            )
        }
    }
}

@Composable
private fun BootstrapScreen(modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    Box(
        modifier = modifier
            .fillMaxSize()
            .background(colors.bg),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = colors.ink,
            ) {
                Icon(
                    imageVector = Icons.Outlined.AutoAwesome,
                    contentDescription = null,
                    modifier = Modifier
                        .padding(16.dp)
                        .size(28.dp),
                    tint = colors.onInk,
                )
            }
            Spacer(modifier = Modifier.height(16.dp))
            Text(
                text = stringResource(R.string.app_name),
                style = MaterialTheme.typography.headlineSmall,
                color = colors.ink,
            )
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = "正在校验工作台会话…",
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
            )
            Spacer(modifier = Modifier.height(18.dp))
            CircularProgressIndicator(
                modifier = Modifier.size(24.dp),
                strokeWidth = 2.5.dp,
                color = colors.brand,
            )
        }
    }
}

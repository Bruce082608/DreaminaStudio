package xyz.dreaminastudio.app

import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import xyz.dreaminastudio.core.media.MediaExportManager
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.SessionState
import xyz.dreaminastudio.core.network.AgentEventStreamClient
import xyz.dreaminastudio.core.network.AndroidKeystoreTokenStore
import xyz.dreaminastudio.core.network.AssetsRepository
import xyz.dreaminastudio.core.network.AuthInterceptor
import xyz.dreaminastudio.core.network.AuthRepository
import xyz.dreaminastudio.core.network.BillingRepository
import xyz.dreaminastudio.core.network.CreationContractRepository
import xyz.dreaminastudio.core.network.DirectorChatStreamClient
import xyz.dreaminastudio.core.network.DirectorRepository
import xyz.dreaminastudio.core.network.DreaminaApi
import xyz.dreaminastudio.core.network.DreaminaJson
import xyz.dreaminastudio.core.network.DynamicBaseUrlInterceptor
import xyz.dreaminastudio.core.network.InspirationRepository
import xyz.dreaminastudio.core.network.LocalRunCache
import xyz.dreaminastudio.core.network.NotificationStreamClient
import xyz.dreaminastudio.core.network.NotificationsRepository
import xyz.dreaminastudio.core.network.ProfileRepository
import xyz.dreaminastudio.core.network.RunsRepository
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.network.SessionCallFactory
import xyz.dreaminastudio.core.network.UploadRepository
import xyz.dreaminastudio.core.updater.AppUpdateController
import xyz.dreaminastudio.core.updater.AppUpdateManager
import java.util.Locale
import java.util.concurrent.TimeUnit

class AppContainer(context: Context) {
    private val appContext = context.applicationContext
    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    val serverConfigStore: ServerConfigStore = ServerConfigStore(appContext)
    val tokenStore = AndroidKeystoreTokenStore(appContext)
    val themePreferenceStore: ThemePreferenceStore = ThemePreferenceStore(appContext)

    val okHttpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .addInterceptor(DynamicBaseUrlInterceptor(serverConfigStore))
        // Check the destination again on every redirect, including same-host redirects.
        .addNetworkInterceptor(AuthInterceptor(tokenStore) { serverConfigStore.currentConfig.apiBaseUrl })
        .apply {
            if (BuildConfig.DEBUG) {
                addInterceptor(
                    HttpLoggingInterceptor().apply {
                        level = HttpLoggingInterceptor.Level.BASIC
                    },
                )
            }
        }
        .build()

    val sseOkHttpClient: OkHttpClient = okHttpClient.newBuilder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .retryOnConnectionFailure(true)
        .build()

    private val retrofit: Retrofit = Retrofit.Builder()
        .baseUrl(DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL)
        .callFactory(SessionCallFactory(okHttpClient) { authRepository.loginIdentity })
        .addConverterFactory(
            DreaminaJson.instance.asConverterFactory("application/json".toMediaType()),
        )
        .build()

    val api: DreaminaApi = retrofit.create(DreaminaApi::class.java)

    val authRepository: AuthRepository = AuthRepository(
        context = appContext,
        api = api,
        tokenStore = tokenStore,
        serverConfigStore = serverConfigStore,
    )

    val contractRepository: CreationContractRepository = CreationContractRepository(
        context = appContext,
        api = api,
    )

    val localRunCache: LocalRunCache = LocalRunCache(appContext)

    val eventStreamClient = AgentEventStreamClient(sseOkHttpClient, authRepository::recheckStreamSession) {
        authRepository.loginIdentity
    }

    val directorChatStreamClient = DirectorChatStreamClient(sseOkHttpClient) { authRepository.loginIdentity }

    val notificationStreamClient = NotificationStreamClient(sseOkHttpClient, authRepository::recheckStreamSession) {
        authRepository.loginIdentity
    }

    val directorRepository: DirectorRepository = DirectorRepository(
        api = api,
        chatStreamClient = directorChatStreamClient,
        pendingDirectory = { appContext.noBackupFilesDir.resolve("pending-submissions-v1") },
    )

    val uploadRepository: UploadRepository = UploadRepository(
        context = appContext,
        api = api,
    )

    val assetsRepository: AssetsRepository = AssetsRepository(
        context = appContext,
        api = api,
    )

    val inspirationRepository: InspirationRepository = InspirationRepository(
        api = api,
    )

    val billingRepository: BillingRepository = BillingRepository(
        api = api,
    )

    val notificationsRepository: NotificationsRepository = NotificationsRepository(
        api = api,
        streamClient = notificationStreamClient,
        onAccountChanged = { userId, change ->
            val session = authRepository.session.value as? SessionState.Authenticated
            if (session?.user?.id == userId && change.shouldRefresh(session.user)) {
                if (authRepository.refreshSession().isSuccess) billingRepository.refreshOverview()
            }
        },
    )

    val profileRepository: ProfileRepository = ProfileRepository(
        context = appContext,
        api = api,
        authRepository = authRepository,
    )

    val systemNotifier: DreaminaSystemNotifier = DreaminaSystemNotifier(appContext)

    val runsRepository: RunsRepository = RunsRepository(
        api = api,
        localCache = localRunCache,
        eventStreamClient = eventStreamClient,
        pendingDirectory = { appContext.noBackupFilesDir.resolve("pending-submissions-v1") },
    )

    val mediaExportManager: MediaExportManager = MediaExportManager(
        context = appContext,
        okHttpClient = okHttpClient,
        serverConfigStore = serverConfigStore,
        currentLogin = { authRepository.loginIdentity },
    )

    val appUpdateManager: AppUpdateManager = AppUpdateManager(
        context = appContext,
        api = api,
        serverConfigStore = serverConfigStore,
        baseOkHttpClient = okHttpClient,
    )

    val appUpdateController: AppUpdateController = AppUpdateController(
        context = appContext,
        appUpdateManager = appUpdateManager,
        serverConfigStore = serverConfigStore,
        currentVersionCode = BuildConfig.VERSION_CODE,
        currentVersionName = BuildConfig.VERSION_NAME,
        scope = appScope,
    )

    private var foregroundRefresh: Job? = null

    fun onForeground(backgroundMs: Long) {
        if (foregroundRefresh?.isActive == true) return
        foregroundRefresh = appScope.launch {
            if (authRepository.refreshAfterResume(backgroundMs) && !runsRepository.isRefreshing.value) {
                runsRepository.refreshRuns()
            }
        }
    }

    init {
        appScope.launch {
            appUpdateController.newlyDiscoveredRelease.collect { release ->
                systemNotifier.notifyAppUpdate(release)
            }
        }

        appScope.launch {
            authRepository.session.collect { session ->
                when (session) {
                    is SessionState.Authenticated -> {
                        runsRepository.start(session.user.id, serverConfigStore.currentConfig.apiBaseUrl)
                        notificationsRepository.start(session.user.id)
                    }
                    SessionState.Unauthenticated -> {
                        runsRepository.stop()
                        notificationsRepository.stop()
                        assetsRepository.clear()
                        billingRepository.clear()
                    }
                    SessionState.Loading -> Unit
                }
            }
        }

        appScope.launch {
            notificationsRepository.incomingNotifications.collect { record ->
                systemNotifier.notify(record)
                val type = record.type.lowercase(Locale.US)
                val shouldRefreshBalance = type.startsWith("task_") ||
                    type.contains("balance") ||
                    type.contains("credit") ||
                    type.contains("recharge")
                if (shouldRefreshBalance && authRepository.session.value is SessionState.Authenticated) {
                    launch { billingRepository.refreshOverview() }
                    launch { authRepository.refreshSession() }
                }
            }
        }

        appScope.launch {
            var previousInFlightIds = emptySet<String>()
            runsRepository.runs.collect { runs ->
                val currentInFlightIds = runs
                    .filter { CreationEngine.isInFlightRun(it) }
                    .map { it.id }
                    .toSet()
                val finishedAny = (previousInFlightIds - currentInFlightIds).isNotEmpty()
                previousInFlightIds = currentInFlightIds
                if (finishedAny && authRepository.session.value is SessionState.Authenticated) {
                    authRepository.refreshSession()
                }
            }
        }
    }
}

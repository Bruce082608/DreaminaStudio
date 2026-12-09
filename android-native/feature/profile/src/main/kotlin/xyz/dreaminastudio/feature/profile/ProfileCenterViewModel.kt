package xyz.dreaminastudio.feature.profile

import android.content.Context
import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.supervisorScope
import xyz.dreaminastudio.core.model.AccountSettings
import xyz.dreaminastudio.core.model.AccountSettingsUpdate
import xyz.dreaminastudio.core.model.AccountUsage
import xyz.dreaminastudio.core.model.AndroidReleaseInfo
import xyz.dreaminastudio.core.model.BillingOverview
import xyz.dreaminastudio.core.model.CreationContractState
import xyz.dreaminastudio.core.model.FirstTrialCheckout
import xyz.dreaminastudio.core.model.LoginEvent
import xyz.dreaminastudio.core.model.MfaSetupResponse
import xyz.dreaminastudio.core.model.MfaStatusResponse
import xyz.dreaminastudio.core.model.NotificationRecord
import xyz.dreaminastudio.core.model.ProfileUpdatePayload
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ServerProbeResult
import xyz.dreaminastudio.core.model.SessionState
import xyz.dreaminastudio.core.model.UpdateDownloadState
import xyz.dreaminastudio.core.network.AuthRepository
import xyz.dreaminastudio.core.network.BillingRepository
import xyz.dreaminastudio.core.network.CreationContractRepository
import xyz.dreaminastudio.core.network.NotificationsRepository
import xyz.dreaminastudio.core.network.ProfileRepository
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.updater.AppUpdateManager
import java.io.File

data class ProfileCenterUiState(
    val user: PublicUser,
    val usage: AccountUsage? = null,
    val settings: AccountSettings? = null,
    val billing: BillingOverview? = null,
    val loginEvents: List<LoginEvent> = emptyList(),
    val mfaStatus: MfaStatusResponse? = null,
    val mfaSetup: MfaSetupResponse? = null,
    val notifications: List<NotificationRecord> = emptyList(),
    val unreadCount: Int = 0,
    val contractState: CreationContractState,
    val serverConfig: ServerConfig,
    val updateState: UpdateDownloadState = UpdateDownloadState.Idle,
    val firstTrialCheckout: FirstTrialCheckout? = null,
    val isRefreshing: Boolean = false,
    val isUploadingAvatar: Boolean = false,
    val avatarUploadPercent: Int = 0,
    val isUpdatingProfile: Boolean = false,
    val isSavingSettings: Boolean = false,
    val isRedeeming: Boolean = false,
    val isCheckingOutTrial: Boolean = false,
    val isLoadingLogins: Boolean = false,
    val isRevokingSessions: Boolean = false,
    val isMfaBusy: Boolean = false,
    val isMarkingNotifications: Boolean = false,
    val bannerMessage: String? = null,
    val errorMessage: String? = null,
)

/**
 * ViewModel backing the Profile Hub, Credits & Redeem, Notification Center,
 * Creation Defaults, Account Security (Password / 2FA / Login Devices),
 * Server Configuration, and In-App Updater.
 */
class ProfileCenterViewModel(
    context: Context,
    user: PublicUser,
    private val authRepository: AuthRepository,
    private val profileRepository: ProfileRepository,
    private val billingRepository: BillingRepository,
    private val notificationsRepository: NotificationsRepository,
    private val contractRepository: CreationContractRepository,
    private val serverConfigStore: ServerConfigStore,
    private val appUpdateManager: AppUpdateManager,
    val currentVersionCode: Int,
    val currentVersionName: String,
) : ViewModel() {

    private val appContext = context.applicationContext

    private val _uiState = MutableStateFlow(
        ProfileCenterUiState(
            user = user,
            billing = billingRepository.overview.value,
            notifications = notificationsRepository.notifications.value,
            unreadCount = notificationsRepository.unreadCount.value,
            contractState = contractRepository.state.value,
            serverConfig = serverConfigStore.currentConfig,
        ),
    )
    val uiState: StateFlow<ProfileCenterUiState> = _uiState.asStateFlow()

    private var downloadJob: Job? = null

    init {
        observeSharedFlows()
        refreshAll()
    }

    private fun observeSharedFlows() {
        viewModelScope.launch {
            authRepository.session.collect { session ->
                if (session is SessionState.Authenticated) {
                    _uiState.update { it.copy(user = session.user) }
                }
            }
        }
        viewModelScope.launch {
            billingRepository.overview.collect { overview ->
                _uiState.update { state ->
                    val updatedUser = if (overview != null) {
                        state.user.copy(creditBalance = overview.balance)
                    } else {
                        state.user
                    }
                    state.copy(billing = overview, user = updatedUser)
                }
            }
        }
        viewModelScope.launch {
            notificationsRepository.notifications.collect { items ->
                _uiState.update { it.copy(notifications = items) }
            }
        }
        viewModelScope.launch {
            notificationsRepository.unreadCount.collect { count ->
                _uiState.update { it.copy(unreadCount = count) }
            }
        }
        viewModelScope.launch {
            contractRepository.state.collect { contract ->
                _uiState.update { it.copy(contractState = contract) }
            }
        }
        viewModelScope.launch {
            serverConfigStore.config.collect { config ->
                _uiState.update { it.copy(serverConfig = config) }
            }
        }
    }

    fun syncExternalUser(user: PublicUser) {
        if (_uiState.value.user != user) {
            _uiState.update { it.copy(user = user) }
        }
    }

    fun clearBanner() {
        _uiState.update { it.copy(bannerMessage = null) }
    }

    fun clearError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    fun showBanner(message: String) {
        _uiState.update { it.copy(bannerMessage = message, errorMessage = null) }
    }

    fun clearFirstTrialCheckout() {
        _uiState.update { it.copy(firstTrialCheckout = null) }
    }

    fun clearMfaSetup() {
        _uiState.update { it.copy(mfaSetup = null) }
    }

    fun refreshAll() {
        if (_uiState.value.isRefreshing) return
        viewModelScope.launch {
            _uiState.update { it.copy(isRefreshing = true, errorMessage = null) }
            supervisorScope {
                val usageDeferred = async { profileRepository.getAccountUsage() }
                val settingsDeferred = async { profileRepository.getAccountSettings() }
                val billingDeferred = async { billingRepository.refreshOverview() }
                val mfaDeferred = async { profileRepository.getMfaStatus() }
                val notificationsDeferred = async { notificationsRepository.refresh() }
                val contractDeferred = async { contractRepository.syncContract() }

                val usageResult = usageDeferred.await()
                val settingsResult = settingsDeferred.await()
                val billingResult = billingDeferred.await()
                val mfaResult = mfaDeferred.await()
                notificationsDeferred.await()
                contractDeferred.await()

                _uiState.update { state ->
                    state.copy(
                        usage = usageResult.getOrNull() ?: state.usage,
                        settings = settingsResult.getOrNull() ?: state.settings,
                        billing = billingResult.getOrNull() ?: state.billing,
                        mfaStatus = mfaResult.getOrNull() ?: state.mfaStatus,
                        isRefreshing = false,
                    )
                }
            }
        }
    }

    fun uploadAvatar(uri: Uri) {
        if (_uiState.value.isUploadingAvatar) return
        viewModelScope.launch {
            _uiState.update {
                it.copy(
                    isUploadingAvatar = true,
                    avatarUploadPercent = 0,
                    errorMessage = null,
                    bannerMessage = null,
                )
            }
            val result = profileRepository.uploadAvatar(uri) { uploaded, total ->
                if (total > 0L) {
                    val pct = ((uploaded * 100L) / total).toInt().coerceIn(0, 100)
                    _uiState.update { it.copy(avatarUploadPercent = pct) }
                }
            }
            result.onSuccess { updatedUser ->
                _uiState.update {
                    it.copy(
                        user = updatedUser,
                        isUploadingAvatar = false,
                        avatarUploadPercent = 100,
                        bannerMessage = "头像已更新",
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isUploadingAvatar = false,
                        avatarUploadPercent = 0,
                        errorMessage = err.message ?: "头像上传失败，请稍后重试",
                    )
                }
            }
        }
    }

    fun updateProfile(
        name: String?,
        currentPassword: String?,
        newPassword: String?,
    ) {
        if (_uiState.value.isUpdatingProfile) return
        val cleanName = name?.trim()?.takeIf { it.isNotEmpty() }
        val cleanNewPwd = newPassword?.takeIf { it.isNotEmpty() }
        val cleanCurPwd = currentPassword?.takeIf { it.isNotEmpty() }

        if (cleanName != null && cleanName.length < 2) {
            _uiState.update { it.copy(errorMessage = "昵称至少需要 2 个字符") }
            return
        }
        if (cleanNewPwd != null) {
            if (cleanCurPwd.isNullOrEmpty()) {
                _uiState.update { it.copy(errorMessage = "修改密码需填写当前密码") }
                return
            }
            if (cleanNewPwd.length < 8) {
                _uiState.update { it.copy(errorMessage = "新密码至少需要 8 位字符") }
                return
            }
        }
        if (cleanName == null && cleanNewPwd == null) {
            _uiState.update { it.copy(errorMessage = "请填写需要修改的昵称或新密码") }
            return
        }

        viewModelScope.launch {
            _uiState.update { it.copy(isUpdatingProfile = true, errorMessage = null, bannerMessage = null) }
            val result = profileRepository.updateProfile(
                ProfileUpdatePayload(
                    name = cleanName,
                    currentPassword = cleanCurPwd,
                    newPassword = cleanNewPwd,
                ),
            )
            result.onSuccess { updatedUser ->
                _uiState.update {
                    it.copy(
                        user = updatedUser,
                        isUpdatingProfile = false,
                        bannerMessage = if (cleanNewPwd != null) "账号资料与密码已更新" else "昵称已更新",
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isUpdatingProfile = false,
                        errorMessage = err.message ?: "更新账号资料失败",
                    )
                }
            }
        }
    }

    fun saveAccountSettings(update: AccountSettingsUpdate) {
        if (_uiState.value.isSavingSettings) return
        viewModelScope.launch {
            _uiState.update { it.copy(isSavingSettings = true, errorMessage = null, bannerMessage = null) }
            val result = profileRepository.updateAccountSettings(update)
            result.onSuccess { saved ->
                _uiState.update {
                    it.copy(
                        settings = saved,
                        isSavingSettings = false,
                        bannerMessage = "创作与通知预设已保存",
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isSavingSettings = false,
                        errorMessage = err.message ?: "保存设置失败，请重试",
                    )
                }
            }
        }
    }

    fun redeemCode(code: String) {
        if (_uiState.value.isRedeeming) return
        val normalized = ProfileFormatters.normalizeRedeemCode(code)
        if (normalized.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "请输入兑换码") }
            return
        }

        viewModelScope.launch {
            _uiState.update { it.copy(isRedeeming = true, errorMessage = null, bannerMessage = null) }
            val result = billingRepository.redeemCode(normalized)
            result.onSuccess { redeemed ->
                val msg = if (redeemed.alreadyRedeemed) {
                    "该兑换码已兑换过，当前余额 ${ProfileFormatters.formatCredits(redeemed.billing.balance)} 积分"
                } else {
                    "兑换成功 ${ProfileFormatters.formatSignedCredits(redeemed.transaction.amount)} 积分"
                }
                _uiState.update { state ->
                    state.copy(
                        billing = redeemed.billing,
                        user = state.user.copy(creditBalance = redeemed.billing.balance),
                        isRedeeming = false,
                        bannerMessage = msg,
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isRedeeming = false,
                        errorMessage = err.message ?: "兑换失败，请检查兑换码是否正确",
                    )
                }
            }
        }
    }

    fun checkoutFirstTrial() {
        if (_uiState.value.isCheckingOutTrial) return
        viewModelScope.launch {
            _uiState.update {
                it.copy(
                    isCheckingOutTrial = true,
                    firstTrialCheckout = null,
                    errorMessage = null,
                    bannerMessage = null,
                )
            }
            val result = billingRepository.checkoutFirstTrial()
            result.onSuccess { checkout ->
                _uiState.update {
                    it.copy(
                        isCheckingOutTrial = false,
                        firstTrialCheckout = checkout,
                        bannerMessage = "已生成首单体验购买通道",
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isCheckingOutTrial = false,
                        errorMessage = err.message ?: "获取首单体验链接失败",
                    )
                }
            }
        }
    }

    fun markNotificationRead(id: String) {
        viewModelScope.launch {
            notificationsRepository.markRead(id).onFailure { err ->
                _uiState.update {
                    it.copy(errorMessage = err.message ?: "标记通知已读失败")
                }
            }
        }
    }

    fun markAllNotificationsRead() {
        if (_uiState.value.isMarkingNotifications) return
        viewModelScope.launch {
            _uiState.update { it.copy(isMarkingNotifications = true, errorMessage = null) }
            val result = notificationsRepository.markAllRead()
            result.onSuccess {
                _uiState.update {
                    it.copy(
                        isMarkingNotifications = false,
                        bannerMessage = "已将全部通知标记为已读",
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isMarkingNotifications = false,
                        errorMessage = err.message ?: "全部已读操作失败",
                    )
                }
            }
        }
    }

    fun loadLoginEvents() {
        if (_uiState.value.isLoadingLogins) return
        viewModelScope.launch {
            _uiState.update { it.copy(isLoadingLogins = true, errorMessage = null) }
            val result = profileRepository.getLoginEvents()
            result.onSuccess { events ->
                _uiState.update {
                    it.copy(
                        loginEvents = events,
                        isLoadingLogins = false,
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isLoadingLogins = false,
                        errorMessage = err.message ?: "加载登录设备记录失败",
                    )
                }
            }
        }
    }

    fun revokeOtherSessions() {
        if (_uiState.value.isRevokingSessions) return
        viewModelScope.launch {
            _uiState.update { it.copy(isRevokingSessions = true, errorMessage = null, bannerMessage = null) }
            val result = profileRepository.revokeOtherSessions()
            result.onSuccess { updatedUser ->
                _uiState.update {
                    it.copy(
                        user = updatedUser,
                        isRevokingSessions = false,
                        bannerMessage = "已下线所有其他登录设备，当前会话保持有效",
                    )
                }
                loadLoginEvents()
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isRevokingSessions = false,
                        errorMessage = err.message ?: "下线其他设备失败",
                    )
                }
            }
        }
    }

    fun loadMfaStatus() {
        viewModelScope.launch {
            profileRepository.getMfaStatus().onSuccess { status ->
                _uiState.update { it.copy(mfaStatus = status) }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(errorMessage = err.message ?: "获取两步验证状态失败")
                }
            }
        }
    }

    fun setupMfa() {
        if (_uiState.value.isMfaBusy) return
        viewModelScope.launch {
            _uiState.update { it.copy(isMfaBusy = true, errorMessage = null, bannerMessage = null) }
            val result = profileRepository.setupMfa()
            result.onSuccess { setup ->
                _uiState.update {
                    it.copy(
                        mfaSetup = setup,
                        isMfaBusy = false,
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isMfaBusy = false,
                        errorMessage = err.message ?: "初始化两步验证失败",
                    )
                }
            }
        }
    }

    fun enableMfa(code: String) {
        if (_uiState.value.isMfaBusy) return
        val cleanCode = code.trim()
        if (cleanCode.length < 6) {
            _uiState.update { it.copy(errorMessage = "请输入 6 位动态验证码") }
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(isMfaBusy = true, errorMessage = null, bannerMessage = null) }
            val result = profileRepository.enableMfa(cleanCode)
            result.onSuccess { updatedUser ->
                _uiState.update {
                    it.copy(
                        user = updatedUser,
                        mfaSetup = null,
                        isMfaBusy = false,
                        bannerMessage = "两步验证 (2FA) 已开启",
                    )
                }
                loadMfaStatus()
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isMfaBusy = false,
                        errorMessage = err.message ?: "验证码错误，开启两步验证失败",
                    )
                }
            }
        }
    }

    fun disableMfa(password: String, code: String) {
        if (_uiState.value.isMfaBusy) return
        if (password.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "请输入登录密码") }
            return
        }
        val cleanCode = code.trim()
        if (cleanCode.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "请输入动态验证码或备用恢复码") }
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(isMfaBusy = true, errorMessage = null, bannerMessage = null) }
            val result = profileRepository.disableMfa(password, cleanCode)
            result.onSuccess { updatedUser ->
                _uiState.update {
                    it.copy(
                        user = updatedUser,
                        mfaSetup = null,
                        isMfaBusy = false,
                        bannerMessage = "已关闭两步验证",
                    )
                }
                loadMfaStatus()
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isMfaBusy = false,
                        errorMessage = err.message ?: "关闭两步验证失败，请核对密码与验证码",
                    )
                }
            }
        }
    }

    suspend fun probeServer(url: String): ServerProbeResult {
        return serverConfigStore.probeServer(url)
    }

    fun saveServerConfig(url: String, prefix: String?): Result<ServerConfig> {
        return try {
            val saved = serverConfigStore.saveConfig(url, prefix)
            _uiState.update {
                it.copy(
                    serverConfig = saved,
                    bannerMessage = "服务器地址已切换至 ${saved.apiBaseUrl}",
                )
            }
            refreshAll()
            Result.success(saved)
        } catch (ex: IllegalArgumentException) {
            Result.failure(ex)
        }
    }

    fun checkForUpdate() {
        val current = _uiState.value.updateState
        if (current is UpdateDownloadState.Checking ||
            current is UpdateDownloadState.Downloading ||
            current is UpdateDownloadState.Verifying
        ) {
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(updateState = UpdateDownloadState.Checking) }
            val result = appUpdateManager.checkLatestRelease(currentVersionCode)
            result.onSuccess { check ->
                val latest = check.latest
                val next = if (!check.available || latest == null || !check.hasUpdate) {
                    UpdateDownloadState.UpToDate(
                        currentVersionName = currentVersionName,
                        currentVersionCode = currentVersionCode,
                    )
                } else {
                    UpdateDownloadState.Available(
                        release = latest,
                        mustUpdate = check.mustUpdate,
                    )
                }
                _uiState.update { it.copy(updateState = next) }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        updateState = UpdateDownloadState.Error(
                            err.message ?: "检查更新失败，请稍后重试",
                        ),
                    )
                }
            }
        }
    }

    fun startDownload(release: AndroidReleaseInfo) {
        downloadJob?.cancel()
        downloadJob = viewModelScope.launch {
            appUpdateManager.downloadAndVerify(release).collect { state ->
                _uiState.update { it.copy(updateState = state) }
            }
        }
    }

    fun cancelDownload() {
        appUpdateManager.cancelDownload()
    }

    fun dismissUpdateState() {
        _uiState.update { it.copy(updateState = UpdateDownloadState.Idle) }
    }

    fun canRequestPackageInstalls(): Boolean = appUpdateManager.canRequestPackageInstalls()

    fun openInstallPermissionSettings(targetContext: Context = appContext) {
        appUpdateManager.openInstallPermissionSettings(targetContext)
    }

    fun installApk(filePath: String, targetContext: Context = appContext): Result<Unit> {
        return try {
            appUpdateManager.launchApkInstaller(targetContext, File(filePath))
            Result.success(Unit)
        } catch (ex: Exception) {
            _uiState.update {
                it.copy(updateState = UpdateDownloadState.Error(ex.message ?: "无法拉起系统安装器"))
            }
            Result.failure(ex)
        }
    }

    fun logout() {
        notificationsRepository.stop()
        billingRepository.clear()
        authRepository.logout()
    }

    companion object {
        fun factory(
            context: Context,
            user: PublicUser,
            authRepository: AuthRepository,
            profileRepository: ProfileRepository,
            billingRepository: BillingRepository,
            notificationsRepository: NotificationsRepository,
            contractRepository: CreationContractRepository,
            serverConfigStore: ServerConfigStore,
            appUpdateManager: AppUpdateManager,
            currentVersionCode: Int,
            currentVersionName: String,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                return ProfileCenterViewModel(
                    context = context,
                    user = user,
                    authRepository = authRepository,
                    profileRepository = profileRepository,
                    billingRepository = billingRepository,
                    notificationsRepository = notificationsRepository,
                    contractRepository = contractRepository,
                    serverConfigStore = serverConfigStore,
                    appUpdateManager = appUpdateManager,
                    currentVersionCode = currentVersionCode,
                    currentVersionName = currentVersionName,
                ) as T
            }
        }
    }
}

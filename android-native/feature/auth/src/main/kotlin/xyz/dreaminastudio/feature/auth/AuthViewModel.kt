package xyz.dreaminastudio.feature.auth

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.model.PasswordResetPayload
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ServerProbeResult
import xyz.dreaminastudio.core.model.SessionState
import xyz.dreaminastudio.core.network.ApiException
import xyz.dreaminastudio.core.network.AuthRepository
import xyz.dreaminastudio.core.network.CreationContractRepository
import xyz.dreaminastudio.core.network.ServerConfigStore

enum class AuthMode(val label: String) {
    LOGIN("登录"),
    REGISTER("注册"),
    RESET("忘记密码"),
}

data class AuthUiState(
    val mode: AuthMode = AuthMode.LOGIN,
    val name: String = "",
    val email: String = "",
    val password: String = "",
    val rememberPassword: Boolean = false,
    val passwordVisible: Boolean = false,
    val totpCode: String = "",
    val mfaRequired: Boolean = false,
    val challengeId: String = "",
    val verificationCode: String = "",
    val codeCountdownSeconds: Int = 0,
    val isSendingCode: Boolean = false,
    val isSubmitting: Boolean = false,
    val errorMessage: String? = null,
    val infoMessage: String? = null,
)

class AuthViewModel(
    private val authRepository: AuthRepository,
    private val contractRepository: CreationContractRepository,
    private val serverConfigStore: ServerConfigStore,
) : ViewModel() {

    private val _uiState = MutableStateFlow(AuthUiState())
    val uiState: StateFlow<AuthUiState> = _uiState.asStateFlow()

    val serverConfig: StateFlow<ServerConfig> = serverConfigStore.config

    private var countdownJob: Job? = null

    init {
        // This ViewModel outlives the login screen when the user signs out.
        viewModelScope.launch {
            authRepository.session.collect { session ->
                countdownJob?.cancel()
                _uiState.value = if (session is SessionState.Unauthenticated) loginForm() else AuthUiState()
            }
        }
    }

    private fun loginForm(): AuthUiState {
        val saved = authRepository.savedLogin()
        return AuthUiState(
            email = saved.email,
            password = saved.password.orEmpty(),
            rememberPassword = saved.password != null,
        )
    }

    fun switchMode(mode: AuthMode) {
        val state = _uiState.value
        if (state.isSubmitting || state.isSendingCode || state.mode == mode) return
        countdownJob?.cancel()
        _uiState.value = if (mode == AuthMode.LOGIN) loginForm()
        else AuthUiState(mode = mode, email = if (mode == AuthMode.RESET) state.email else "")
    }

    fun onRememberPasswordChange(remember: Boolean) {
        if (!remember) authRepository.forgetPassword(_uiState.value.email)
        _uiState.update { it.copy(rememberPassword = remember) }
    }

    fun onNameChange(value: String) {
        _uiState.update { it.copy(name = value, errorMessage = null) }
    }

    fun onEmailChange(value: String) {
        val state = _uiState.value
        if (state.email == value || state.isSendingCode || state.isSubmitting) return
        countdownJob?.cancel()
        _uiState.update {
            it.copy(
                email = value,
                password = if (it.mode == AuthMode.LOGIN) "" else it.password,
                passwordVisible = false,
                rememberPassword = false,
                challengeId = "",
                verificationCode = "",
                codeCountdownSeconds = 0,
                infoMessage = null,
                mfaRequired = false,
                totpCode = "",
                errorMessage = null,
            )
        }
    }

    fun onPasswordChange(value: String) {
        _uiState.update { it.copy(password = value, errorMessage = null) }
    }

    fun togglePasswordVisibility() {
        _uiState.update { it.copy(passwordVisible = !it.passwordVisible) }
    }

    fun onTotpCodeChange(value: String) {
        _uiState.update { it.copy(totpCode = value, errorMessage = null) }
    }

    fun onVerificationCodeChange(value: String) {
        val digitsOnly = value.filter { it.isDigit() || it.isLetter() }.take(12)
        _uiState.update { it.copy(verificationCode = digitsOnly, errorMessage = null) }
    }

    fun cancelMfaStep() {
        _uiState.update { it.copy(mfaRequired = false, totpCode = "", errorMessage = null) }
    }

    fun requestVerificationCode() {
        val state = _uiState.value
        val email = state.email.trim()
        if (email.isEmpty() || !email.contains("@")) {
            _uiState.update { it.copy(errorMessage = "请先输入有效的邮箱地址") }
            return
        }
        if (state.mode == AuthMode.LOGIN || state.isSubmitting || state.isSendingCode || state.codeCountdownSeconds > 0) return

        viewModelScope.launch {
            _uiState.update { it.copy(isSendingCode = true, errorMessage = null, infoMessage = null) }
            val result = if (state.mode == AuthMode.RESET) authRepository.requestPasswordResetCode(email)
            else authRepository.requestRegistrationCode(email)
            result.onSuccess { resp ->
                _uiState.update {
                    it.copy(
                        isSendingCode = false,
                        challengeId = resp.challengeId,
                        verificationCode = "",
                        infoMessage = resp.message.ifBlank { "验证码已发送，请查收邮箱" },
                    )
                }
                startCountdown(resp.retryAfter.coerceAtLeast(30))
            }.onFailure { err ->
                val apiErr = (err as? ApiException)?.error
                val retryAfter = apiErr?.retryAfterSeconds
                if (retryAfter != null && retryAfter > 0) {
                    startCountdown(retryAfter)
                }
                _uiState.update {
                    it.copy(
                        isSendingCode = false,
                        errorMessage = err.message ?: "发送验证码失败，请稍后重试",
                    )
                }
            }
        }
    }

    fun submit() {
        val state = _uiState.value
        if (state.isSubmitting || state.isSendingCode) return

        if (state.mode == AuthMode.LOGIN) {
            submitLogin(state)
        } else {
            submitVerifiedForm(state)
        }
    }

    private fun submitLogin(state: AuthUiState) {
        val email = state.email.trim()
        val password = state.password
        if (email.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "请输入邮箱地址") }
            return
        }
        if (password.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "请输入密码") }
            return
        }
        if (state.mfaRequired && state.totpCode.trim().isEmpty()) {
            _uiState.update { it.copy(errorMessage = "请输入 6 位两步验证码或备用恢复码") }
            return
        }

        viewModelScope.launch {
            _uiState.update { it.copy(isSubmitting = true, errorMessage = null, infoMessage = null) }
            val result = authRepository.login(
                email = email,
                password = password,
                rememberPassword = state.rememberPassword,
                totpCode = if (state.mfaRequired) state.totpCode else null,
            )
            result.onSuccess {
                _uiState.update { it.copy(isSubmitting = false, mfaRequired = false, totpCode = "") }
                contractRepository.syncContract()
            }.onFailure { err ->
                val apiErr = (err as? ApiException)?.error
                val mfaNeeded = apiErr?.mfaRequired == true
                _uiState.update {
                    it.copy(
                        isSubmitting = false,
                        mfaRequired = it.mfaRequired || mfaNeeded,
                        errorMessage = err.message ?: "登录失败，请检查网络或账号凭据",
                    )
                }
            }
        }
    }

    private fun submitVerifiedForm(state: AuthUiState) {
        val name = state.name.trim()
        val email = state.email.trim()
        val password = state.password
        val code = state.verificationCode.trim()

        when {
            state.mode == AuthMode.REGISTER && name.length < 2 -> {
                _uiState.update { it.copy(errorMessage = "昵称至少需要 2 个字符") }
                return
            }
            email.isEmpty() || !email.contains("@") -> {
                _uiState.update { it.copy(errorMessage = "请输入有效的邮箱地址") }
                return
            }
            password.length < 8 -> {
                _uiState.update { it.copy(errorMessage = "密码至少需要 8 位字符") }
                return
            }
            state.challengeId.isBlank() -> {
                _uiState.update { it.copy(errorMessage = "请先获取邮箱验证码") }
                return
            }
            code.length != 6 || !code.all { it.isDigit() } -> {
                _uiState.update { it.copy(errorMessage = "请输入 6 位数字邮箱验证码") }
                return
            }
        }

        viewModelScope.launch {
            _uiState.update { it.copy(isSubmitting = true, errorMessage = null, infoMessage = null) }
            if (state.mode == AuthMode.RESET) {
                authRepository.resetPassword(PasswordResetPayload(email, password, state.challengeId, code))
                    .onSuccess {
                        countdownJob?.cancel()
                        _uiState.value = AuthUiState(email = email, infoMessage = "密码已重置，请使用新密码登录")
                    }
                    .onFailure { err ->
                        _uiState.update { it.copy(isSubmitting = false, errorMessage = err.message ?: "重置失败，请重试") }
                    }
                return@launch
            }
            val result = authRepository.register(
                name = name,
                email = email,
                password = password,
                challengeId = state.challengeId,
                verificationCode = code,
            )
            result.onSuccess {
                _uiState.update { it.copy(isSubmitting = false) }
                contractRepository.syncContract()
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        isSubmitting = false,
                        errorMessage = err.message ?: "注册失败，请稍后重试",
                    )
                }
            }
        }
    }

    suspend fun probeServer(rawUrl: String): ServerProbeResult {
        return serverConfigStore.probeServer(rawUrl)
    }

    fun saveServerConfig(rawUrl: String, apiPrefix: String?): Result<ServerConfig> {
        val state = _uiState.value
        if (state.isSubmitting || state.isSendingCode) {
            return Result.failure(IllegalArgumentException("请等待当前登录或验证请求完成后再切换服务器"))
        }
        return try {
            val previous = serverConfig.value
            val saved = authRepository.switchServer(rawUrl, apiPrefix)
            if (previous != saved) {
                countdownJob?.cancel()
                _uiState.value = loginForm()
            }
            viewModelScope.launch {
                contractRepository.syncContract()
            }
            Result.success(saved)
        } catch (ex: IllegalArgumentException) {
            Result.failure(ex)
        }
    }

    private fun startCountdown(seconds: Int) {
        countdownJob?.cancel()
        countdownJob = viewModelScope.launch {
            var remaining = seconds
            while (remaining > 0) {
                _uiState.update { it.copy(codeCountdownSeconds = remaining) }
                delay(1000L)
                remaining -= 1
            }
            _uiState.update { it.copy(codeCountdownSeconds = 0) }
        }
    }

    companion object {
        fun factory(
            authRepository: AuthRepository,
            contractRepository: CreationContractRepository,
            serverConfigStore: ServerConfigStore,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                return AuthViewModel(
                    authRepository = authRepository,
                    contractRepository = contractRepository,
                    serverConfigStore = serverConfigStore,
                ) as T
            }
        }
    }
}

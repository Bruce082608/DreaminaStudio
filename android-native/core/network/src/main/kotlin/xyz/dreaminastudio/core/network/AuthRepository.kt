package xyz.dreaminastudio.core.network

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import xyz.dreaminastudio.core.model.AuthPayload
import xyz.dreaminastudio.core.model.AuthResponse
import xyz.dreaminastudio.core.model.EmailVerificationRequest
import xyz.dreaminastudio.core.model.EmailVerificationResponse
import xyz.dreaminastudio.core.model.PasswordResetPayload
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.RegisterPayload
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.SessionState

internal interface UserCache {
    fun saveCachedUser(user: PublicUser)
    fun loadCachedUser(): PublicUser?
    fun clearCachedUser()
}

class AuthRepository internal constructor(
    private val api: DreaminaApi,
    private val tokenStore: LoginStore,
    private val serverConfigStore: ServerSettings,
    private val cache: UserCache,
) {
    constructor(context: Context, api: DreaminaApi, tokenStore: LoginStore, serverConfigStore: ServerSettings) :
        this(api, tokenStore, serverConfigStore, AndroidUserCache(context))

    private val _session = MutableStateFlow<SessionState>(SessionState.Loading)
    val session: StateFlow<SessionState> = _session.asStateFlow()

    private val server: String get() = serverConfigStore.currentConfig.apiBaseUrl

    // Distinguish logout + login from token rotations within one signed-in session.
    @Volatile var loginIdentity = Any()
        private set
    @Volatile private var revision = Any()
    @Volatile private var credentials = Any()
    private val credentialChange = Mutex()
    private val streamRecheck = Mutex()

    fun savedLogin(): SavedLogin = tokenStore.savedLogin(server)

    fun forgetPassword(email: String) = tokenStore.forgetPassword(server, email.trim())

    suspend fun bootstrap() {
        val started = revision
        val token = synchronized(this) {
            if (savedLogin().email.isEmpty()) {
                cache.loadCachedUser()?.let { tokenStore.saveLogin(server, it.email, null) }
            }
            tokenStore.getToken()?.takeIf { it.isNotBlank() } ?: run {
                logout()
                return
            }
        }
        try {
            val user = api.getMe()
            synchronized(this) {
                if (started !== revision) return
                cache.saveCachedUser(user)
                _session.value = SessionState.Authenticated(token, user)
            }
        } catch (cancel: kotlinx.coroutines.CancellationException) {
            throw cancel
        } catch (throwable: Throwable) {
            val status = ApiErrorParser.parseThrowable(throwable).statusCode
            credentialChange.withLock {
                synchronized(this) {
                    if (started !== revision) return
                    if (status == 401 || status == 403) {
                        logout()
                    } else {
                        _session.value = cache.loadCachedUser()?.let {
                            SessionState.Authenticated(token, it, offlineDegraded = true)
                        } ?: SessionState.Unauthenticated
                    }
                }
            }
        }
    }

    suspend fun login(
        email: String,
        password: String,
        totpCode: String? = null,
        rememberPassword: Boolean = false,
    ): Result<PublicUser> {
        return try {
            val started = revision
            val response = api.login(
                AuthPayload(
                    email = email.trim(),
                    password = password,
                    totpCode = totpCode?.trim()?.takeIf { it.isNotEmpty() },
                ),
            )
            Result.success(signIn(started, response, password.takeIf { rememberPassword }))
        } catch (cancel: kotlinx.coroutines.CancellationException) {
            throw cancel
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun requestRegistrationCode(email: String): Result<EmailVerificationResponse> {
        return try {
            val response = api.requestRegistrationCode(EmailVerificationRequest(email = email.trim()))
            Result.success(response)
        } catch (cancel: kotlinx.coroutines.CancellationException) {
            throw cancel
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun requestPasswordResetCode(email: String): Result<EmailVerificationResponse> =
        safeApiCall { api.requestPasswordResetCode(EmailVerificationRequest(email.trim())) }

    suspend fun resetPassword(payload: PasswordResetPayload): Result<Unit> = safeApiCall {
        val target = server
        api.resetPassword(payload).toUnitResult().getOrThrow()
        tokenStore.saveLogin(target, payload.email, null)
    }

    suspend fun register(
        name: String,
        email: String,
        password: String,
        challengeId: String,
        verificationCode: String,
    ): Result<PublicUser> {
        return try {
            val started = revision
            val response = api.register(
                RegisterPayload(
                    name = name.trim(),
                    email = email.trim(),
                    password = password,
                    challengeId = challengeId.trim(),
                    verificationCode = verificationCode.trim(),
                ),
            )
            Result.success(signIn(started, response, null))
        } catch (cancel: kotlinx.coroutines.CancellationException) {
            throw cancel
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    @Synchronized
    private fun signIn(started: Any, response: AuthResponse, password: String?): PublicUser {
        check(started === revision) { "登录会话已变更，请重新登录" }
        tokenStore.saveLogin(server, response.user.email, password)
        loginIdentity = Any()
        return applyAuthResponse(response)
    }

    suspend fun recheckStreamSession() {
        // Both event streams can close together. Revalidate the active token once.
        if (!streamRecheck.tryLock()) return
        try {
            if (session.value is SessionState.Authenticated) refreshSession()
        } finally {
            streamRecheck.unlock()
        }
    }

    suspend fun refreshAfterResume(backgroundMs: Long): Boolean {
        val owner = loginIdentity
        val current = _session.value as? SessionState.Authenticated ?: return false
        // File pickers and permission sheets often stop the activity for only a moment.
        if (!current.offlineDegraded && backgroundMs < RunsRepository.RECONCILE_POLL_INTERVAL_MS) return false
        return refreshSession().isSuccess && owner === loginIdentity
    }

    suspend fun refreshSession(): Result<PublicUser> {
        val started = revision
        synchronized(this) {
            if (tokenStore.getToken().isNullOrBlank()) {
                logout()
                return Result.failure(ApiException(ApiErrorParser.parse(401, null)))
            }
        }
        return try {
            val response = api.refreshToken()
            synchronized(this) {
                check(started === revision) { "登录会话已更新" }
                val current = _session.value as? SessionState.Authenticated
                check(current == null || response.user.id == current.user.id) { "账号不匹配，请重新登录" }
                Result.success(applyAuthResponse(response))
            }
        } catch (cancel: kotlinx.coroutines.CancellationException) {
            throw cancel
        } catch (throwable: Throwable) {
            val parsed = ApiErrorParser.parseThrowable(throwable)
            // A password/MFA change can invalidate the old token before its
            // replacement arrives. Only sign out if that change did not succeed.
            if (parsed.statusCode == 401 || parsed.statusCode == 403) {
                credentialChange.withLock {
                    synchronized(this) {
                        if (started === revision) logout()
                    }
                }
            }
            Result.failure(ApiException(parsed, throwable))
        }
    }

    internal suspend fun updateAccount(
        passwordChanged: Boolean = false,
        revokesSessions: Boolean = passwordChanged,
        submit: suspend () -> AuthResponse,
    ): PublicUser {
        val owner = loginIdentity
        val initialCredentials = credentials
        suspend fun update(): PublicUser {
            check(owner === loginIdentity && initialCredentials === credentials) { "登录会话已变更" }
            val response = submit()
            return synchronized(this) {
                val current = _session.value as? SessionState.Authenticated
                check(owner === loginIdentity && initialCredentials === credentials &&
                    current?.user?.id == response.user.id) { "登录会话已变更" }
                if (passwordChanged) tokenStore.forgetPassword(server, response.user.email)
                if (revokesSessions) credentials = Any()
                applyAuthResponse(response)
            }
        }
        return if (revokesSessions) credentialChange.withLock { update() } else update()
    }

    private fun applyAuthResponse(auth: AuthResponse): PublicUser {
        revision = Any()
        tokenStore.saveToken(auth.token)
        cache.saveCachedUser(auth.user)
        _session.value = SessionState.Authenticated(auth.token, auth.user)
        return auth.user
    }

    private fun clearSession() {
        revision = Any()
        loginIdentity = Any()
        tokenStore.clearToken()
        cache.clearCachedUser()
    }

    @Synchronized
    fun logout() {
        clearSession()
        _session.value = SessionState.Unauthenticated
    }

    @Synchronized
    fun switchServer(url: String, prefix: String?): ServerConfig {
        val target = ServerUrlNormalizer.normalizeInput(url, prefix)
        val config = ServerConfig(target.serverUrl, target.apiPrefix)
        if (config.apiBaseUrl == server) return serverConfigStore.currentConfig
        // Clear before the new endpoint can be observed. Populate its login form afterwards.
        clearSession()
        return try {
            serverConfigStore.saveConfig(url, prefix)
        } finally {
            _session.value = SessionState.Unauthenticated
        }
    }
}

private class AndroidUserCache(context: Context) : UserCache {
    private val userCachePrefs: SharedPreferences = context.applicationContext
        .getSharedPreferences(PREFS_USER_CACHE, Context.MODE_PRIVATE)

    override fun saveCachedUser(user: PublicUser) {
        val encoded = DreaminaJson.instance.encodeToString(PublicUser.serializer(), user)
        userCachePrefs.edit().putString(KEY_USER_JSON, encoded).apply()
    }

    override fun loadCachedUser(): PublicUser? {
        val raw = userCachePrefs.getString(KEY_USER_JSON, null) ?: return null
        return try {
            DreaminaJson.instance.decodeFromString(PublicUser.serializer(), raw)
        } catch (_: Exception) {
            null
        }
    }

    override fun clearCachedUser() {
        userCachePrefs.edit().remove(KEY_USER_JSON).apply()
    }

    companion object {
        private const val PREFS_USER_CACHE = "dreamina_native_user_cache"
        private const val KEY_USER_JSON = "cached_public_user"
    }
}

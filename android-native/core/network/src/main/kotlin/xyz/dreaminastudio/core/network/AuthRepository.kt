package xyz.dreaminastudio.core.network

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import xyz.dreaminastudio.core.model.AuthPayload
import xyz.dreaminastudio.core.model.AuthResponse
import xyz.dreaminastudio.core.model.EmailVerificationRequest
import xyz.dreaminastudio.core.model.EmailVerificationResponse
import xyz.dreaminastudio.core.model.PasswordResetPayload
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.RegisterPayload
import xyz.dreaminastudio.core.model.SessionState

class AuthRepository(
    context: Context,
    private val api: DreaminaApi,
    private val tokenStore: AndroidKeystoreTokenStore,
    private val serverConfigStore: ServerConfigStore,
) {
    private val userCachePrefs: SharedPreferences = context.applicationContext
        .getSharedPreferences(PREFS_USER_CACHE, Context.MODE_PRIVATE)

    private val _session = MutableStateFlow<SessionState>(SessionState.Loading)
    val session: StateFlow<SessionState> = _session.asStateFlow()

    private val server: String get() = serverConfigStore.currentConfig.apiBaseUrl

    fun savedLogin(): SavedLogin = tokenStore.savedLogin(server)

    fun forgetPassword(email: String) = tokenStore.forgetPassword(server, email.trim())

    suspend fun bootstrap() {
        // Upgrade existing installations before an expired token clears the user cache.
        if (savedLogin().email.isEmpty()) {
            loadCachedUser()?.let { tokenStore.saveLogin(server, it.email, null) }
        }
        val token = tokenStore.getToken()
        if (token.isNullOrBlank()) {
            clearCachedUser()
            _session.value = SessionState.Unauthenticated
            return
        }

        try {
            val user = api.getMe()
            saveCachedUser(user)
            _session.value = SessionState.Authenticated(token = token, user = user, offlineDegraded = false)
        } catch (throwable: Throwable) {
            val parsed = ApiErrorParser.parseThrowable(throwable)
            if (parsed.statusCode == 401 || parsed.statusCode == 403) {
                logout()
            } else {
                val cached = loadCachedUser()
                if (cached != null) {
                    _session.value = SessionState.Authenticated(
                        token = token,
                        user = cached,
                        offlineDegraded = true,
                    )
                } else {
                    _session.value = SessionState.Unauthenticated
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
            val target = server
            val response = api.login(
                AuthPayload(
                    email = email.trim(),
                    password = password,
                    totpCode = totpCode?.trim()?.takeIf { it.isNotEmpty() },
                ),
            )
            tokenStore.saveLogin(target, response.user.email, password.takeIf { rememberPassword })
            Result.success(applyAuthResponse(response))
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun requestRegistrationCode(email: String): Result<EmailVerificationResponse> {
        return try {
            val response = api.requestRegistrationCode(EmailVerificationRequest(email = email.trim()))
            Result.success(response)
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
            val target = server
            val response = api.register(
                RegisterPayload(
                    name = name.trim(),
                    email = email.trim(),
                    password = password,
                    challengeId = challengeId.trim(),
                    verificationCode = verificationCode.trim(),
                ),
            )
            tokenStore.saveLogin(target, response.user.email, null)
            Result.success(applyAuthResponse(response))
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun refreshSession(): Result<PublicUser> {
        return try {
            val currentToken = tokenStore.getToken()
            if (currentToken.isNullOrBlank()) {
                _session.value = SessionState.Unauthenticated
                return Result.failure(ApiException(ApiErrorParser.parse(401, null)))
            }
            val response = api.refreshToken()
            Result.success(applyAuthResponse(response))
        } catch (throwable: Throwable) {
            val parsed = ApiErrorParser.parseThrowable(throwable)
            if (parsed.statusCode == 401 || parsed.statusCode == 403) {
                logout()
            }
            Result.failure(ApiException(parsed, throwable))
        }
    }

    fun applyAuthResponse(auth: AuthResponse): PublicUser {
        tokenStore.saveToken(auth.token)
        saveCachedUser(auth.user)
        _session.value = SessionState.Authenticated(
            token = auth.token,
            user = auth.user,
            offlineDegraded = false,
        )
        return auth.user
    }

    fun logout() {
        tokenStore.clearToken()
        clearCachedUser()
        _session.value = SessionState.Unauthenticated
    }

    private fun saveCachedUser(user: PublicUser) {
        val encoded = DreaminaJson.instance.encodeToString(PublicUser.serializer(), user)
        userCachePrefs.edit().putString(KEY_USER_JSON, encoded).apply()
    }

    private fun loadCachedUser(): PublicUser? {
        val raw = userCachePrefs.getString(KEY_USER_JSON, null) ?: return null
        return try {
            DreaminaJson.instance.decodeFromString(PublicUser.serializer(), raw)
        } catch (_: Exception) {
            null
        }
    }

    private fun clearCachedUser() {
        userCachePrefs.edit().remove(KEY_USER_JSON).apply()
    }

    companion object {
        private const val PREFS_USER_CACHE = "dreamina_native_user_cache"
        private const val KEY_USER_JSON = "cached_public_user"
    }
}

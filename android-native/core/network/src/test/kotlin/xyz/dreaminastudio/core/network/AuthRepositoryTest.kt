package xyz.dreaminastudio.core.network

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import xyz.dreaminastudio.core.model.AuthResponse
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.SessionState

class AuthRepositoryTest {
    private class MemoryStore : LoginStore, UserCache, ServerSettings {
        var tokenWhenSaving: String? = "not-called"
        var bearer: String? = "original"
        var cachedUser: PublicUser? = PublicUser("alice", "Alice", "alice@example.test")
        override var currentConfig = ServerConfig("https://one.test", "/api")
        override fun saveConfig(rawUrl: String, rawApiPrefix: String?): ServerConfig {
            tokenWhenSaving = bearer
            val target = ServerUrlNormalizer.normalizeInput(rawUrl, rawApiPrefix)
            currentConfig = ServerConfig(target.serverUrl, target.apiPrefix)
            return currentConfig
        }
        override fun getToken() = bearer
        override fun saveToken(token: String) { bearer = token }
        override fun clearToken() { bearer = null }
        override fun savedLogin(server: String) = SavedLogin()
        override fun saveLogin(server: String, email: String, password: String?) = Unit
        override fun forgetPassword(server: String, email: String) = Unit
        override fun saveCachedUser(user: PublicUser) { cachedUser = user }
        override fun loadCachedUser() = cachedUser
        override fun clearCachedUser() { cachedUser = null }
    }

    private val store = MemoryStore()
    private val started = CompletableDeferred<Unit>()
    private val release = CountDownLatch(1)
    private val refreshing = CompletableDeferred<Unit>()
    private val refreshCount = java.util.concurrent.atomic.AtomicInteger()

    private fun repository(status: Int, refreshStatus: Int = status): AuthRepository {
        val json = "application/json".toMediaType()
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            val request = chain.request()
            val login = request.url.encodedPath == "/auth/login"
            if (request.url.encodedPath == "/auth/refresh") {
                refreshCount.incrementAndGet()
                refreshing.complete(Unit)
            }
            if (!login) {
                started.complete(Unit)
                check(release.await(5, TimeUnit.SECONDS))
            }
            val user = if (login) "bob" else "alice"
            val profile = """{"id":"$user","name":"$user","email":"$user@example.test"}"""
            val content = if (request.url.encodedPath == "/auth/me") profile
                else """{"token":"token-$user","user":$profile}"""
            Response.Builder().request(request).protocol(Protocol.HTTP_1_1)
                .code(when {
                    login -> 200
                    request.url.encodedPath == "/auth/refresh" -> refreshStatus
                    else -> status
                }).message("mock")
                .body(content.toResponseBody(json)).build()
        }.build()
        val api = Retrofit.Builder().baseUrl(DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL)
            .client(client).addConverterFactory(DreaminaJson.instance.asConverterFactory(json))
            .build().create(DreaminaApi::class.java)
        return AuthRepository(api, store, store, store)
    }

    @Test
    fun delayedRefreshCannotSignBackInAfterLogout() = runBlocking {
        val repo = repository(200)
        withTimeout(10_000) {
            val pending = async { repo.refreshSession() }
            started.await()
            repo.logout()
            release.countDown()
            pending.await()
            assertNull(store.bearer)
            assertNull(store.cachedUser)
            assertEquals(SessionState.Unauthenticated, repo.session.value)
        }
    }

    @Test
    fun staleUnauthorizedRefreshCannotSignOutTheNewAccount() = runBlocking {
        val repo = repository(401)
        withTimeout(10_000) {
            val pending = async { repo.refreshSession() }
            started.await()
            repo.logout()
            repo.login("bob@example.test", "fake").getOrThrow()
            release.countDown()
            assertTrue(pending.await().isFailure)
            assertEquals("token-bob", store.bearer)
            assertEquals("bob", store.cachedUser?.id)
        }
    }

    @Test
    fun lateBootstrapDoesNotReplaceTheNewAccount() = runBlocking {
        val repo = repository(200)
        withTimeout(10_000) {
            val pending = async { repo.bootstrap() }
            started.await()
            repo.logout()
            repo.login("bob@example.test", "fake").getOrThrow()
            release.countDown()
            pending.await()
            assertEquals("bob", store.cachedUser?.id)
            assertEquals("bob", (repo.session.value as SessionState.Authenticated).user.id)
        }
    }

    @Test
    fun switchServerClearsCredentialsBeforeChangingTheEndpoint() = runBlocking {
        val repo = repository(200)
        withTimeout(10_000) {
            val pending = async { repo.refreshSession() }
            started.await()
            assertEquals("https://one.test/api", repo.switchServer("one.test/api/", null).apiBaseUrl)
            assertTrue(runCatching { repo.switchServer("", null) }.isFailure)
            assertEquals("original", store.bearer)
            assertEquals("not-called", store.tokenWhenSaving)
            repo.switchServer("two.test", "/v2")
            assertEquals("https://two.test/v2", store.currentConfig.apiBaseUrl)
            assertNull(store.tokenWhenSaving)
            release.countDown()
            assertTrue(pending.await().isFailure)
            assertNull(store.bearer)
            assertNull(store.cachedUser)
            assertEquals(SessionState.Unauthenticated, repo.session.value)
        }
    }

    @Test
    fun lateAccountUpdateCannotReplaceFreshLoginEvenForSameUser() = runBlocking {
        val repo = repository(200)
        val bob = repo.login("bob@example.test", "fake").getOrThrow()
        val response = CompletableDeferred<AuthResponse>()
        withTimeout(10_000) {
            val pending = async {
                runCatching {
                    repo.updateAccount {
                        started.complete(Unit)
                        response.await()
                    }
                }
            }
            started.await()
            repo.logout()
            repo.login("bob@example.test", "fake").getOrThrow()
            response.complete(AuthResponse("old-token", bob.copy(name = "stale")))
            assertTrue(pending.await().isFailure)
            assertEquals("token-bob", store.bearer)
            assertEquals("bob", store.cachedUser?.name)
        }
    }

    @Test
    fun oldProfileCannotRestoreATokenRevokedByPasswordChange() = runBlocking {
        val repo = repository(200)
        val bob = repo.login("bob@example.test", "fake").getOrThrow()
        val response = CompletableDeferred<AuthResponse>()
        withTimeout(10_000) {
            val nickname = async {
                runCatching {
                    repo.updateAccount {
                        started.complete(Unit)
                        response.await()
                    }
                }
            }
            started.await()
            repo.updateAccount(passwordChanged = true) { AuthResponse("new-token", bob) }
            response.complete(AuthResponse("revoked-token", bob.copy(name = "stale")))
            val result = nickname.await()
            assertEquals("new-token", store.bearer)
            assertEquals("bob", store.cachedUser?.name)
            assertTrue(result.isFailure)
        }
    }

    @Test
    fun passwordChangeCanFinishAfterAnOrdinaryRefresh() = racePasswordWithRefresh(200)

    @Test
    fun oldUnauthorizedRefreshCannotCancelAPendingPasswordRotation() = racePasswordWithRefresh(401)

    private fun racePasswordWithRefresh(status: Int) = runBlocking {
        val repo = repository(200, refreshStatus = status)
        release.countDown()
        repo.bootstrap()
        val alice = PublicUser("alice", "Alice", "alice@example.test")
        val response = CompletableDeferred<AuthResponse>()
        val ready = CompletableDeferred<Unit>()
        withTimeout(10_000) {
            val password = async {
                runCatching {
                    repo.updateAccount(passwordChanged = true) {
                        ready.complete(Unit)
                        response.await()
                    }
                }
            }
            ready.await()
            val refresh = async { repo.refreshSession() }
            refreshing.await()
            if (status == 200) {
                assertTrue(refresh.await().isSuccess)
            } else {
                // Logout must not happen while the server may already have rotated the token.
                assertNull(kotlinx.coroutines.withTimeoutOrNull(200) { refresh.await() })
            }
            response.complete(AuthResponse("new-token", alice))
            val result = password.await()
            refresh.await()
            assertEquals("new-token", store.bearer)
            assertTrue(result.isSuccess)
        }
    }

    @Test
    fun twoUnauthorizedStreamsUseOneCheckBeforeSigningOut() = runBlocking {
        val repo = repository(401)
        repo.login("bob@example.test", "fake").getOrThrow()
        withTimeout(10_000) {
            val first = async { repo.recheckStreamSession() }
            refreshing.await()
            repo.recheckStreamSession()
            release.countDown()
            first.await()
            assertEquals(1, refreshCount.get())
            assertEquals(SessionState.Unauthenticated, repo.session.value)
        }
    }

    @Test
    fun foregroundRecoveryRechecksOfflineAndRevokedSessions() = runBlocking {
        val repo = repository(503, refreshStatus = 200)
        release.countDown()
        repo.bootstrap()
        assertTrue(repo.refreshAfterResume(500))
        assertEquals(false, (repo.session.value as SessionState.Authenticated).offlineDegraded)
        assertEquals(false, repo.refreshAfterResume(500))
        assertTrue(repo.refreshAfterResume(30_000))
        val revoked = repository(200, refreshStatus = 401)
        revoked.bootstrap()
        assertEquals(false, revoked.refreshAfterResume(30_000))
        assertEquals(SessionState.Unauthenticated, revoked.session.value)
        assertNull(store.bearer)
    }

    @Test
    fun offlineBootstrapKeepsTheCurrentAccountDegraded() = runBlocking {
        val repo = repository(503)
        release.countDown()
        repo.bootstrap()
        val session = repo.session.value as SessionState.Authenticated
        assertTrue(session.offlineDegraded)
        assertEquals("alice", session.user.id)
        assertEquals("original", store.bearer)
    }
}

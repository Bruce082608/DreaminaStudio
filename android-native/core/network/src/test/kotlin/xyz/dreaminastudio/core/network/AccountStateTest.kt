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
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory

class AccountStateTest {
    private val started = CompletableDeferred<Unit>()
    private val release = CountDownLatch(1)
    @Volatile private var user = "alice"
    private val json = "application/json".toMediaType()
    private val client = OkHttpClient.Builder().addInterceptor { chain ->
        val request = chain.request()
        val owner = user
        val content = when (request.url.encodedPath) {
            "/billing/me" -> """{"balance":${if (owner == "alice") 101 else 202}}"""
            "/agent/assets" -> """[{"id":"$owner","name":"$owner"}]"""
            "/notifications" -> """[{"id":"$owner","recipientUserId":"$owner"}]"""
            "/notifications/banner" -> "null"
            else -> error("unexpected mock path")
        }
        if (owner == "alice" && request.url.encodedPath != "/notifications/banner") {
            started.complete(Unit)
            check(release.await(5, TimeUnit.SECONDS))
        }
        Response.Builder().request(request).protocol(Protocol.HTTP_1_1).code(200).message("mock")
            .body(content.toResponseBody(json)).build()
    }.build()
    private val api = Retrofit.Builder().baseUrl(DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL)
        .client(client).addConverterFactory(DreaminaJson.instance.asConverterFactory(json))
        .build().create(DreaminaApi::class.java)

    private fun race(refresh: suspend () -> Result<*>, reset: () -> Unit, verify: () -> Unit) = runBlocking {
        withTimeout(10_000) {
            val late = async { refresh() }
            try {
                started.await()
                reset()
                user = "bob"
                refresh().getOrThrow()
                verify()
            } finally {
                release.countDown()
            }
            val result = late.await()
            verify()
            assertTrue(result.isFailure)
        }
    }

    @Test
    fun previousBalanceCannotOverwriteANewAccount() {
        val billing = BillingRepository(api)
        race(billing::refreshOverview, billing::clear) { assertEquals(202, billing.overview.value?.balance) }
    }

    @Test
    fun previousUploadsCannotReappearInANewAccount() {
        val assets = AssetsRepository(api) { error("no file access expected") }
        race(assets::refresh, assets::clear) { assertEquals("bob", assets.assets.value.single().id) }
    }

    @Test
    fun previousNotificationsCannotReappearInANewAccount() {
        val notices = NotificationsRepository(api, NotificationStreamClient(client))
        race(notices::refresh, notices::stop) { assertEquals("bob", notices.notifications.value.single().id) }
    }
}

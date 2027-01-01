package xyz.dreaminastudio.core.network

import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.buffer
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.take
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import xyz.dreaminastudio.core.model.DirectorChatRequest
import xyz.dreaminastudio.core.model.PublicUser

class NotificationStreamClientTest {

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun buildTestClient(): OkHttpClient {
        val targetBase = server.url("/").toString()
        return OkHttpClient.Builder()
            .readTimeout(0, TimeUnit.MILLISECONDS)
            .addInterceptor { chain ->
                val req = chain.request()
                val pathAndQuery = req.url.encodedPath.trimStart('/') +
                    (req.url.encodedQuery?.let { "?$it" } ?: "")
                val rewritten = req.newBuilder()
                    .url(targetBase + pathAndQuery)
                    .build()
                chain.proceed(rewritten)
            }
            .build()
    }

    @Test
    fun aSlowCacheWriterStillObservesEveryRunDeletion() = runBlocking {
        val ids = (1..120).map { "run-$it" }
        val feed = ids.joinToString("") { "event: agent_run_deleted\ndata: {\"id\":\"$it\",\"deleted\":true}\n\n" }
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(feed))
        // Model disk work on the consumer with less space than one HTTP burst.
        val events = withTimeout(3_000) {
            AgentEventStreamClient(buildTestClient()).events().buffer(1)
                .onEach { if (it == AgentStreamEvent.RunDeleted(ids.first())) delay(150) }
                .take(ids.size).toList()
        }
        assertEquals(ids.map { AgentStreamEvent.RunDeleted(it) }, events)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun aSlowBannerRefreshDoesNotSkipNotificationsOrTheFinalBalance() = runBlocking {
        val ids = (1..100).map { "note-$it" }
        val feed = buildString {
            append("event: banner\ndata: {}\n\n")
            for ((i, id) in ids.withIndex()) {
                append("event: notification\ndata: ")
                append("""{"id":"$id","eventKey":"k$i","recipientUserId":"u","type":"task_completed","severity":"info","title":"done","message":"ready","createdAt":${1000 + i}}""")
                append("\n\n")
            }
            append("event: session\ndata: {\"creditBalance\":990,\"role\":\"user\"}\n\n")
        }
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(feed))
        val events = withTimeout(3_000) {
            NotificationStreamClient(buildTestClient()).events().buffer(1)
                .onEach { if (it is NotificationStreamEvent.BannerChanged) delay(150) }
                .take(ids.size + 2).toList()
        }
        assertEquals(ids, events.filterIsInstance<NotificationStreamEvent.NewNotification>().map { it.notification.id })
        assertEquals(NotificationStreamEvent.AccountChanged(990, "user"), events.last())
        assertEquals(1, server.requestCount)
    }

    @Test
    fun closingASlowConsumerReleasesTheReaderEvenWithNoBuffer() = runBlocking {
        val idle = CountDownLatch(1)
        val client = buildTestClient()
        client.dispatcher.idleCallback = Runnable { idle.countDown() }
        val feed = "event: account\ndata: {}\n\n".repeat(500)
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(feed))
        val events = withTimeout(3_000) {
            NotificationStreamClient(client).events().buffer(0)
                .onEach { delay(100) }.take(1).toList()
        }
        assertEquals(listOf(NotificationStreamEvent.AccountChanged()), events)
        assertTrue("SSE reader remained blocked after cancellation", idle.await(2, TimeUnit.SECONDS))
        assertEquals(1, server.requestCount)
    }

    @Test
    fun silentProxyCannotPinLiveStreamsAfterMissedHeartbeats() = runBlocking {
        val readLimits = java.util.concurrent.CopyOnWriteArrayList<Int>()
        val client = buildTestClient().newBuilder().addInterceptor { chain ->
            readLimits.add(chain.readTimeoutMillis())
            chain.proceed(chain.request())
        }.build()
        val deleted = "event: agent_run_deleted\ndata: {\"id\":\"deleted\"}\n\n"
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(deleted))
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody("event: account\ndata: {}\n\n"))
        withTimeout(3_000) {
            AgentEventStreamClient(client).events().first()
            NotificationStreamClient(client).events().first()
        }
        assertEquals(listOf(45_000, 45_000), readLimits.toList())
    }

    @Test
    fun notificationStreamDropsAStalledSocketAndReadsTheNewBalance() = runBlocking {
        fun response(balance: Int) = MockResponse().setHeader("Content-Type", "text/event-stream")
            .setBody("event: session\ndata: {\"creditBalance\":$balance,\"role\":\"user\"}\n\n")
        server.enqueue(response(10).setBodyDelay(1_500, TimeUnit.MILLISECONDS))
        server.enqueue(response(42))
        val client = buildTestClient().newBuilder().readTimeout(400, TimeUnit.MILLISECONDS).build()
        val event = withTimeout(5_000) { NotificationStreamClient(client).events().first() }
        assertEquals(NotificationStreamEvent.AccountChanged(42, "user"), event)
        assertEquals(2, server.requestCount)
    }

    @Test
    fun liveRefundsAndMissedChangesRefreshOnlyStaleSessions() = runBlocking {
        val sse = buildString {
            append("event: session\ndata: {\"creditBalance\":10,\"role\":\"user\"}\n\n")
            append("event: account\ndata: {}\n\n")
            append("event: session\ndata: malformed\n\n")
            append("event: session\ndata: {\"creditBalance\":25,\"role\":\"user\"}\n\n")
            append("event: session\ndata: {\"creditBalance\":10,\"role\":\"admin\"}\n\n")
        }
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(sse))
        val events = withTimeout(2_000) {
            NotificationStreamClient(buildTestClient()).events().take(4).toList()
        }
        val user = PublicUser("alice", "Alice", "alice@example.test", creditBalance = 10, role = "user")
        val changes = events.filterIsInstance<NotificationStreamEvent.AccountChanged>()
        assertEquals(listOf(false, true, true, true), changes.map { it.shouldRefresh(user) })
        assertEquals(25, changes[2].creditBalance)
        assertEquals("admin", changes[3].role)
    }

    @Test
    fun unauthorizedStreamsRevalidateAndStopOnRevocation() = runBlocking {
        var login = Any()
        var checks = 0
        val revoked: suspend () -> Unit = {
            checks++
            login = Any()
        }
        server.enqueue(MockResponse().setResponseCode(401))
        server.enqueue(MockResponse().setResponseCode(403))
        val client = buildTestClient()
        withTimeout(2_000) {
            NotificationStreamClient(client, revoked) { login }.events().toList()
            AgentEventStreamClient(client, revoked) { login }.events().toList()
        }
        assertEquals(2, checks)
        assertEquals(2, server.requestCount)
    }

    @Test
    fun oldStreamsCannotReconnectUnderTheNextLogin() = runBlocking {
        var login = Any()
        val credentials = object : TokenStore {
            override fun getToken() = "bob"
            override fun saveToken(token: String) = Unit
            override fun clearToken() = Unit
        }
        val client = buildTestClient().newBuilder()
            .addNetworkInterceptor(AuthInterceptor(credentials) { server.url("/").toString() })
            .build()
        val chat = DirectorChatStreamClient(client) { login }.streamChat(
            DirectorChatRequest(id = "old", messageId = "old-message", messages = emptyList()),
        )
        val notifications = NotificationStreamClient(client) { login }.events()
        val runs = AgentEventStreamClient(client) { login }.events()
        login = Any()
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody("data: [DONE]\n\n"))
        assertTrue(runCatching { chat.toList() }.isFailure)
        withTimeout(2_000) {
            assertTrue(notifications.toList().isEmpty())
            assertTrue(runs.toList().isEmpty())
        }
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `parses banner and notification SSE events and advances cursor on reconnect`() = runBlocking {
        val sseBody1 = buildString {
            append("retry: 2000\n\n")
            append("event: banner\ndata: {}\n\n")
            append("event: notification\ndata: {\"id\":\"n-1\",\"eventKey\":\"k1\",\"recipientUserId\":\"u-1\",\"type\":\"task_completed\",\"severity\":\"success\",\"title\":\"生成完成\",\"message\":\"镜头1已完成\",\"createdAt\":1700000100.5}\n\n")
        }
        val sseBody2 = buildString {
            append("event: notification\ndata: {\"id\":\"n-2\",\"eventKey\":\"k2\",\"recipientUserId\":\"u-1\",\"type\":\"low_balance\",\"severity\":\"warning\",\"title\":\"积分不足\",\"message\":\"余额低于100\",\"createdAt\":1700000200}\n\n")
        }

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(sseBody1),
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(sseBody2),
        )

        val streamClient = NotificationStreamClient(buildTestClient())
        val events = withTimeout(10_000L) {
            streamClient.events(initialAfter = 1700000000.0).take(3).toList()
        }

        assertEquals(NotificationStreamEvent.BannerChanged, events[0])
        val firstNotif = events[1] as NotificationStreamEvent.NewNotification
        assertEquals("n-1", firstNotif.notification.id)
        assertEquals("生成完成", firstNotif.notification.title)

        val secondNotif = events[2] as NotificationStreamEvent.NewNotification
        assertEquals("n-2", secondNotif.notification.id)

        val req1 = server.takeRequest()
        assertEquals("/notifications/stream?after=1700000000", req1.path)
        val req2 = server.takeRequest()
        assertEquals("/notifications/stream?after=1700000100.5", req2.path)
    }

    @Test
    fun `getSiteBanner handles both null and banner JSON responses`() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody("null"),
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody(
                    """{"id":"b-1","eventKey":"banner:1","recipientUserId":"u-1","type":"admin_banner","title":"系统公告","message":"今晚维护","bannerColor":"#FF6B00","createdAt":1700000500.0}""",
                ),
        )

        val api = Retrofit.Builder()
            .baseUrl(DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL)
            .client(buildTestClient())
            .addConverterFactory(
                DreaminaJson.instance.asConverterFactory("application/json".toMediaType()),
            )
            .build()
            .create(DreaminaApi::class.java)

        val emptyBanner = api.getSiteBanner()
        assertTrue(emptyBanner is JsonNull)

        val presentBanner = api.getSiteBanner()
        val parsed = DreaminaJson.instance.decodeFromJsonElement(
            xyz.dreaminastudio.core.model.SiteBannerRecord.serializer(),
            presentBanner,
        )
        assertEquals("b-1", parsed.id)
        assertEquals("#FF6B00", parsed.bannerColor)
    }
}

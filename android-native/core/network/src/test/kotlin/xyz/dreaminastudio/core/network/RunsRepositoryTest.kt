package xyz.dreaminastudio.core.network

import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import xyz.dreaminastudio.core.model.AgentCreatePayload
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.FollowUpCreatePayload

class RunsRepositoryTest {
    private class MemoryCache : RunCache {
        val rows = ConcurrentHashMap<String, List<AgentRun>>()
        override fun getRunsForUser(userId: String, limit: Int) = rows[userId].orEmpty().take(limit)
        override fun replaceRunsForUser(userId: String, runs: List<AgentRun>) { rows[userId] = runs }
        override fun upsertRun(userId: String, run: AgentRun) {
            rows[userId] = getRunsForUser(userId).filterNot { it.id == run.id } + run
        }
        override fun deleteRun(userId: String, runId: String) = 0
    }

    private val cache = MemoryCache()

    private fun repository(
        pollIntervalMs: Long = RunsRepository.RECONCILE_POLL_INTERVAL_MS,
        respond: (Request) -> String,
    ): RunsRepository {
        val json = "application/json".toMediaType()
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            val request = chain.request()
            val events = request.url.encodedPath == "/agent/events"
            val body = if (events) "" else respond(request)
            Response.Builder().request(request).protocol(Protocol.HTTP_1_1)
                .code(if (events) 503 else 200).message("mock")
                .body(body.toResponseBody(json)).build()
        }.build()
        val api = Retrofit.Builder().baseUrl(DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL)
            .client(client).addConverterFactory(DreaminaJson.instance.asConverterFactory(json))
            .build().create(DreaminaApi::class.java)
        return RunsRepository(api, cache, AgentEventStreamClient(client), pollIntervalMs)
    }

    @Test
    fun persistentOfflineStateStopsRetryingAfterThreeRetries() = runBlocking {
        val attempts = java.util.concurrent.atomic.AtomicInteger()
        val finished = CompletableDeferred<Unit>()
        val repo = repository(pollIntervalMs = 30) {
            if (attempts.incrementAndGet() == 4) finished.complete(Unit)
            throw java.io.IOException("offline")
        }
        try {
            repo.start("alice")
            withTimeout(2_000) { finished.await() }
            kotlinx.coroutines.delay(160)
            assertEquals(4, attempts.get())
        } finally {
            repo.stop()
        }
    }

    @Test
    fun coldStartWithoutCacheRetriesATransientFailureAndStopsAfterRecovery() = runBlocking {
        val attempts = java.util.concurrent.atomic.AtomicInteger()
        val repo = repository(pollIntervalMs = 30) {
            if (attempts.incrementAndGet() == 1) throw java.io.IOException("offline")
            """[{"id":"synced","userId":"alice","status":"completed"}]"""
        }
        try {
            repo.start("alice")
            withTimeout(2_000) { repo.runs.first { it.singleOrNull()?.id == "synced" } }
            kotlinx.coroutines.delay(160)
            assertEquals(2, attempts.get())
        } finally {
            repo.stop()
        }
    }

    @Test
    fun delayedRefreshCannotReplaceTheNewAccountsRunsOrOfflineCache() = runBlocking {
        val started = CompletableDeferred<Unit>()
        val release = CountDownLatch(1)
        var nextOwner = "alice"
        val repo = repository { request ->
            val owner = nextOwner
            if (request.url.queryParameter("limit") == "7") {
                started.complete(Unit)
                check(release.await(5, TimeUnit.SECONDS))
            }
            """[{"id":"run-$owner","userId":"$owner"}]"""
        }
        try {
            withTimeout(10_000) {
                repo.start("alice")
                repo.runs.first { it.singleOrNull()?.id == "run-alice" }
                val late = async { repo.refreshRuns(limit = 7) }
                started.await()
                nextOwner = "bob"
                repo.start("bob")
                repo.runs.first { it.singleOrNull()?.id == "run-bob" }
                release.countDown()
                late.await()
                assertEquals(listOf("run-bob"), cache.getRunsForUser("bob").map { it.id })
                assertEquals(listOf("run-bob"), repo.runs.value.map { it.id })
            }
        } finally {
            release.countDown()
            repo.stop()
        }
    }

    @Test
    fun staleListCannotRollBackCompletedDetailOrLoseANewSubmission() = runBlocking {
        val started = CompletableDeferred<Unit>()
        val release = CountDownLatch(1)
        val repo = repository { request ->
            if (request.url.queryParameter("limit") == "7") {
                started.complete(Unit)
                check(release.await(5, TimeUnit.SECONDS))
            }
            when {
                request.method == "POST" -> """{"id":"new","userId":"alice","createdAt":3}"""
                request.url.encodedPath.endsWith("/first") ->
                    """{"id":"first","userId":"alice","updatedAt":2,"status":"completed"}"""
                else -> """[{"id":"first","userId":"alice","updatedAt":1,"status":"queued"}]"""
            }
        }
        try {
            withTimeout(10_000) {
                repo.start("alice")
                repo.runs.first { it.isNotEmpty() }
                val stale = async { repo.refreshRuns(limit = 7) }
                started.await()
                repo.getRunDetail("first").getOrThrow()
                repo.createRun(AgentCreatePayload()).getOrThrow()
                release.countDown()
                stale.await()
                assertEquals(listOf("new", "first"), repo.runs.value.map { it.id })
                assertEquals("completed", repo.runs.value.last().status)
                assertEquals(repo.runs.value, cache.getRunsForUser("alice"))
            }
        } finally {
            release.countDown()
            repo.stop()
        }
    }

    @Test
    fun aLateSubmissionCannotRepopulateTheListAfterLogoutAndLogin() = runBlocking {
        val started = CompletableDeferred<Unit>()
        val release = CountDownLatch(1)
        val repo = repository { request ->
            if (request.method == "POST") {
                started.complete(Unit)
                check(release.await(5, TimeUnit.SECONDS))
                """{"id":"late","userId":"alice"}"""
            } else """[{"id":"first","userId":"alice"}]"""
        }
        try {
            withTimeout(10_000) {
                repo.start("alice")
                repo.runs.first { it.isNotEmpty() }
                val late = async { repo.createRun(AgentCreatePayload()) }
                started.await()
                repo.stop()
                repo.start("alice")
                repo.runs.first { it.isNotEmpty() }
                release.countDown()
                assertTrue(late.await().isFailure)
                assertEquals(listOf("first"), repo.runs.value.map { it.id })
                assertEquals(repo.runs.value, cache.getRunsForUser("alice"))
            }
        } finally {
            release.countDown()
            repo.stop()
        }
    }

    @Test
    fun aServerSwitchWithTheSameUserIdHydratesOnlyItsOwnOfflineCache() = runBlocking {
        val repo = repository { throw java.net.ConnectException("offline") }
        try {
            withTimeout(10_000) {
                for (server in listOf("https://first.test/api", "https://second.test/api")) {
                    val run = AgentRun(id = server, userId = "alice")
                    cache.replaceRunsForUser("$server#alice", listOf(run, AgentRun(id = "foreign", userId = "bob")))
                    repo.start("alice", server)
                    assertEquals(listOf(run), repo.runs.first { it.isNotEmpty() })
                }
            }
        } finally {
            repo.stop()
        }
    }

    @Test
    fun retryingAnUnacknowledgedFollowUpReusesItsKeyUntilSuccess() = runBlocking {
        val keys = mutableListOf<String>()
        val repo = repository { request ->
            if (request.url.encodedPath.endsWith("/follow-ups")) {
                keys += requireNotNull(request.header("Idempotency-Key"))
                if (keys.size == 1) throw java.net.SocketTimeoutException("response lost")
                """{"id":"child","userId":"alice"}"""
            } else {
                """[{"id":"source","userId":"alice"}]"""
            }
        }
        try {
            repo.start("alice")
            withTimeout(5_000) { repo.runs.first { it.isNotEmpty() } }
            val payload = FollowUpCreatePayload(kind = "upscale", resolution = "1080p", mode = "fast")
            assertTrue(repo.createFollowUp("source", payload).isFailure)
            repo.createFollowUp("source", payload.copy(maxCreditCost = 17)).getOrThrow()
            repo.createFollowUp("source", payload).getOrThrow()
            assertEquals(3, keys.size)
            assertEquals(keys[0], keys[1])
            assertTrue(keys[2] != keys[1])
        } finally {
            repo.stop()
        }
    }
}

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
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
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
    @get:Rule val workspace = TemporaryFolder()

    private fun repository(
        pollIntervalMs: Long = RunsRepository.RECONCILE_POLL_INTERVAL_MS,
        pendingDirectory: () -> java.io.File = { workspace.root.resolve("pending") },
        stream: (() -> String)? = null,
        configure: Response.Builder.(Request) -> Unit = {},
        respond: (Request) -> String,
    ): RunsRepository {
        val json = "application/json".toMediaType()
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            val request = chain.request()
            val events = request.url.encodedPath == "/agent/events"
            if (events && stream != null) {
                return@addInterceptor Response.Builder().request(request).protocol(Protocol.HTTP_1_1)
                    .code(200).message("mock").body(stream().toResponseBody("text/event-stream".toMediaType())).build()
            }
            val body = if (events) "" else respond(request)
            Response.Builder().request(request).protocol(Protocol.HTTP_1_1)
                .code(if (events) 503 else 200).message("mock")
                .apply { if (!events) configure(request) }
                .body(body.toResponseBody(json)).build()
        }.build()
        val api = Retrofit.Builder().baseUrl(DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL)
            .client(client).addConverterFactory(DreaminaJson.instance.asConverterFactory(json))
            .build().create(DreaminaApi::class.java)
        return RunsRepository(api, cache, AgentEventStreamClient(client), pendingDirectory, pollIntervalMs)
    }

    @Test
    fun failedRetryRevisionSurvivesDetailAndOfflineCache() = runBlocking {
        val reads = java.util.concurrent.atomic.AtomicInteger()
        val repo = repository { request ->
            if (request.url.encodedPath == "/agent/runs") """[{"id":"failed","userId":"alice","status":"failed"}]"""
            else {
                check(request.url.queryParameter("follow_retry") == "true")
                val revision = if (reads.incrementAndGet() == 1) 7 else 6
                """{"id":"failed","userId":"alice","status":"failed","autoRetry":{"canStart":true,"revision":$revision}}"""
            }
        }
        try {
            repo.start("alice")
            withTimeout(2_000) { repo.runs.first { it.singleOrNull()?.id == "failed" } }
            val run = repo.getRunDetail("failed", followRetry = true).getOrThrow()
            repo.getRunDetail("failed", followRetry = true).getOrThrow()
            assertEquals(run, repo.runs.value.single())
            val cached = cache.getRunsForUser("alice").single()
            assertEquals(run, cached)
            val saved = DreaminaJson.instance.encodeToString(AgentRun.serializer(), cached)
            assertTrue(saved, saved.contains(""""revision":7"""))
        } finally {
            repo.stop()
        }
    }

    @Test
    fun enablingRetrySendsTheDisplayedRevisionAndStoppingNeedsNoVersion() = runBlocking {
        val bodies = java.util.concurrent.CopyOnWriteArrayList<String>()
        val repo = repository { request ->
            if (request.url.encodedPath == "/agent/runs") "[]"
            else {
                check(request.url.encodedPath == "/agent/runs/failed/auto-retry")
                check(request.method == "PATCH")
                bodies.add(okio.Buffer().also { request.body!!.writeTo(it) }.readUtf8())
                """{"id":"failed","userId":"alice","status":"failed","autoRetry":{"canStart":true,"revision":7}}"""
            }
        }
        try {
            repo.start("alice")
            repo.setAutoRetry("failed", enabled = true, expectedRevision = 0).getOrThrow()
            repo.setAutoRetry("failed", enabled = false, expectedRevision = 1).getOrThrow()
            repo.setAutoRetry("failed", enabled = true, expectedRevision = 7).getOrThrow()
            assertEquals(listOf(
                """{"enabled":true,"expectedRevision":0}""",
                """{"enabled":false}""",
                """{"enabled":true,"expectedRevision":7}""",
            ), bodies)
        } finally {
            repo.stop()
        }
    }

    @Test
    fun reconnectResyncsCompletedAndDeletedHistoryEvenWhenNoCardIsInFlight() = runBlocking {
        val opens = java.util.concurrent.atomic.AtomicInteger()
        val reads = java.util.concurrent.atomic.AtomicInteger()
        val repo = repository(pollIntervalMs = 60_000, stream = {
            opens.incrementAndGet()
            ": heartbeat\n\n" // The server snapshot contains only in-flight tasks.
        }) {
            val id = if (reads.incrementAndGet() == 1) "deleted-elsewhere" else "finished-elsewhere"
            """[{"id":"$id","userId":"alice","status":"completed"}]"""
        }
        try {
            repo.start("alice")
            withTimeout(2_000) { repo.runs.first { it.singleOrNull()?.id == "deleted-elsewhere" } }
            withTimeout(4_000) { repo.runs.first { it.singleOrNull()?.id == "finished-elsewhere" } }
            assertEquals(listOf("finished-elsewhere"), cache.getRunsForUser("alice").map { it.id })
            assertEquals(2, reads.get())
            assertEquals(2, opens.get())
        } finally {
            repo.stop()
        }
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
    fun lostCreationResponseSurvivesRepositoryRestartWithoutPersistingPrivateFields() = runBlocking {
        val draft = AgentCreatePayload(idea = "private-story", imageIds = listOf("private-a", "private-b"))
        val keys = mutableListOf<String>()
        suspend fun submit(
            payload: AgentCreatePayload = draft,
            server: String = "https://private-server/api",
            user: String = "private-user",
            response: String? = null,
        ): Result<AgentRun> {
            val repo = repository { request ->
                if (request.method != "POST") return@repository "[]"
                keys += requireNotNull(request.header("Idempotency-Key"))
                response ?: throw java.net.SocketTimeoutException("response lost after acceptance")
            }
            return try {
                repo.start(user, server)
                repo.createRun(payload)
            } finally {
                repo.stop()
            }
        }
        assertTrue(submit().isFailure)
        assertTrue(submit(draft.copy(imageIds = draft.imageIds.reversed())).isFailure)
        assertTrue(submit(user = "other").isFailure)
        assertTrue(submit(server = "https://private-server/other").isFailure)
        assertEquals(4, keys.toSet().size)
        assertTrue(submit(response = """{"id":"","userId":"private-user"}""").isFailure)
        assertTrue(submit(response = """{"id":"wrong","userId":"other"}""").isFailure)
        assertEquals(keys[0], keys[4])
        assertEquals(keys[0], keys[5])
        val records = workspace.root.walk().filter { it.isFile }.toList()
        assertEquals(4, records.size)
        assertTrue(records.all { !it.name.contains("private-") && it.readText() in keys })
        val accepted = """{"id":"accepted","userId":"private-user"}"""
        submit(draft.copy(maxCreditCost = 100, folderKey = "folder:project"), response = accepted).getOrThrow()
        assertEquals(keys[0], keys[6])
        submit(response = accepted).getOrThrow()
        assertTrue(keys[6] != keys[7])
    }

    @Test
    fun unconfirmedFollowUpSurvivesRestartWithoutConflatingDifferentSourcesOrModes() = runBlocking {
        val keys = mutableListOf<String>()
        suspend fun submit(source: String, mode: String = "fast", confirmed: Boolean = false): Result<AgentRun> {
            val repo = repository { request ->
                if (request.method != "POST") return@repository "[]"
                keys += requireNotNull(request.header("Idempotency-Key"))
                if (!confirmed) throw java.net.SocketTimeoutException("response lost")
                """{"id":"child","userId":"alice"}"""
            }
            return try {
                repo.start("alice")
                val payload = FollowUpCreatePayload("upscale", "1080p", mode, if (confirmed) 25 else 0)
                repo.createFollowUp(source, payload)
            } finally {
                repo.stop()
            }
        }
        assertTrue(submit("source").isFailure)
        assertTrue(submit("other").isFailure)
        assertTrue(submit("source", "quality").isFailure)
        assertEquals(3, keys.toSet().size)
        submit("source", confirmed = true).getOrThrow()
        assertEquals(keys.first(), keys.last())
        submit("source", confirmed = true).getOrThrow()
        assertTrue(keys.first() != keys.last())
    }

    @Test
    fun onlyAnExplicitRetiredCreationKeyAllowsAnotherManualPaidRequest() = runBlocking {
        verifyRetiredKey { it.createRun(AgentCreatePayload(idea = "same draft")) }
    }

    @Test
    fun onlyAnExplicitRetiredFollowUpKeyAllowsAnotherManualPaidRequest() = runBlocking {
        verifyRetiredKey { it.createFollowUp("source", FollowUpCreatePayload("upscale", "1080p")) }
    }

    private suspend fun verifyRetiredKey(submit: suspend (RunsRepository) -> Result<AgentRun>) {
        val keys = mutableListOf<String>()
        val repo = repository(configure = { request ->
            if (request.method == "POST") {
                when (keys.size) {
                    2 -> code(409).header("X-Required-Credits", "30")
                    3 -> code(500).header("X-Dreamina-Retired-Key", "1")
                    4 -> code(409).header("X-Dreamina-Retired-Key", "0")
                    5 -> code(409).header("x-dreamina-retired-key", "1")
                }
            }
        }) { request ->
            if (request.method != "POST") return@repository "[]"
            keys += requireNotNull(request.header("Idempotency-Key"))
            when (keys.size) {
                1 -> throw java.net.SocketTimeoutException("response lost")
                in 2..5 -> """{"detail":"此提交对应的任务已删除，未重复扣费。如需重新生成，请确认内容后重新提交。"}"""
                else -> """{"id":"new","userId":"alice"}"""
            }
        }
        try {
            repo.start("alice")
            assertTrue(submit(repo).isFailure)
            val priceChange = submit(repo).exceptionOrNull() as ApiException
            assertEquals(30, priceChange.error.requiredCredits)
            assertTrue(submit(repo).isFailure)
            assertTrue(submit(repo).isFailure)
            val retired = submit(repo).exceptionOrNull() as ApiException
            assertEquals(409, retired.error.statusCode)
            assertEquals(5, keys.size)
            assertEquals(1, keys.toSet().size)
            assertEquals("new", submit(repo).getOrThrow().id)
            assertEquals(6, keys.size)
            assertTrue(keys[5] != keys[4])
            assertTrue(retired.error.message.contains("重新扣费"))
        } finally {
            repo.stop()
        }
    }

    @Test
    fun lateDuplicateAcknowledgementCannotClearANewerUnconfirmedRequest() {
        val journal = PendingSubmissions { workspace.root }
        fun reserve() = journal.reserve("server#alice", "create", "draft")
        val first = reserve()
        val duplicate = reserve()
        assertEquals(first, duplicate)
        journal.acknowledge(first)
        val next = reserve()
        assertTrue(next.key != first.key)
        journal.acknowledge(duplicate)
        assertEquals(next, reserve())
    }

    @Test
    fun damagedPendingRecordCannotTriggerANewCharge() = runBlocking {
        val posts = java.util.concurrent.atomic.AtomicInteger()
        val repo = repository { request ->
            if (request.method != "POST") return@repository "[]"
            posts.incrementAndGet()
            throw java.net.SocketTimeoutException("response lost")
        }
        try {
            repo.start("alice")
            assertTrue(repo.createRun(AgentCreatePayload()).isFailure)
            workspace.root.walk().single { it.isFile }.writeText("truncated")
            val result = repo.createRun(AgentCreatePayload())
            assertTrue(result.exceptionOrNull()?.message.orEmpty().contains("记录损坏"))
            assertEquals(1, posts.get())
        } finally {
            repo.stop()
        }
    }

    @Test
    fun switchDuringJournalWriteStopsTheOldPaidSubmission() = runBlocking {
        val posts = java.util.concurrent.atomic.AtomicInteger()
        lateinit var repo: RunsRepository
        repo = repository(pendingDirectory = {
            repo.start("bob")
            workspace.root
        }) { request ->
            if (request.method == "POST") posts.incrementAndGet()
            "[]"
        }
        try {
            repo.start("alice")
            assertTrue(repo.createRun(AgentCreatePayload()).isFailure)
            assertEquals(0, posts.get())
        } finally {
            repo.stop()
        }
    }

    @Test
    fun unavailablePendingStoragePreventsIssuingAPaidRequest() = runBlocking {
        workspace.newFile("pending")
        val posts = java.util.concurrent.atomic.AtomicInteger()
        val repo = repository { request ->
            if (request.method != "POST") return@repository "[]"
            posts.incrementAndGet()
            """{"id":"accepted","userId":"alice"}"""
        }
        try {
            repo.start("alice")
            val result = repo.createRun(AgentCreatePayload())
            assertEquals(0, posts.get())
            assertTrue(result.exceptionOrNull()?.message.orEmpty().contains("存储空间"))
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

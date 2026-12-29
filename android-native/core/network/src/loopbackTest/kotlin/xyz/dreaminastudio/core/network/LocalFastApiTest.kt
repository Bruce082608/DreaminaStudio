package xyz.dreaminastudio.core.network

import java.io.File
import java.io.IOException
import java.net.Proxy
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.buffer
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.last
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.RequestBody.Companion.toRequestBody
import org.junit.Assert.*
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import xyz.dreaminastudio.core.model.*

/** Launched by tests/android/network_e2e.py with an isolated loopback server and two synthetic users. */
class LocalFastApiTest {
    // Replace Android-only persistence. PendingSubmissions still uses real files.
    private class Storage(origin: String) : LoginStore, ServerSettings, UserCache, RunCache {
        override val currentConfig = ServerConfig(origin, "")
        override fun saveConfig(rawUrl: String, rawApiPrefix: String?): ServerConfig = error("Fixture cannot switch servers")
        @Volatile private var bearer: String? = null
        @Volatile private var cached: PublicUser? = null
        override fun getToken() = bearer
        override fun saveToken(token: String) { bearer = token }
        override fun clearToken() { bearer = null }
        override fun savedLogin(server: String) = SavedLogin()
        override fun saveLogin(server: String, email: String, password: String?) = Unit
        override fun forgetPassword(server: String, email: String) = Unit
        override fun saveCachedUser(user: PublicUser) { cached = user }
        override fun loadCachedUser() = cached
        override fun clearCachedUser() { cached = null }
        private val runs = ConcurrentHashMap<String, List<AgentRun>>()
        override fun getRunsForUser(userId: String, limit: Int) = runs[userId].orEmpty().take(limit)
        override fun replaceRunsForUser(userId: String, runs: List<AgentRun>) { this.runs[userId] = runs }
        override fun upsertRun(userId: String, run: AgentRun) {
            runs[userId] = getRunsForUser(userId).filterNot { it.id == run.id } + run
        }
        override fun deleteRun(userId: String, runId: String): Int {
            runs[userId] = getRunsForUser(userId).filterNot { it.id == runId }
            return 1
        }
    }

    private suspend fun directorRun(
        api: DreaminaApi, client: OkHttpClient, auth: AuthRepository, fixture: File, scope: String,
    ): String {
        val conversation = "conv-android-loopback"
        fun director() = DirectorRepository(api, DirectorChatStreamClient(client) { auth.loginIdentity }) {
            fixture.resolve("orders")
        }
        suspend fun proposal(repository: DirectorRepository) = repository.streamChat(
            conversationId = conversation, userText = "请先给我一个海岸浮标灯的视频分镜，不要直接生成，等我确认。",
            submissionScope = scope,
        ).last()
        val interrupted = proposal(director())
        assertTrue(interrupted is DirectorChatStreamEvent.Failed)
        assertEquals(1, fixture.resolve("orders").listFiles()?.size)
        val restored = director()
        val replay = proposal(restored)
        check(replay is DirectorChatStreamEvent.Completed) { "Replay returned ${replay::class.simpleName}" }
        assertEquals(0, fixture.resolve("orders").listFiles()?.size)
        val saved = restored.getConversation(conversation).getOrThrow()
        val action = requireNotNull(saved.latestPlan).actionId
        val tools = replay.message.parts.filterIsInstance<DirectorMessagePart.ToolCall>()
        assertTrue(tools.any { it.output.toString().contains(action) })
        assertEquals(1, saved.messages.count { it.role == "user" })
        val before = restored.getAction(action).getOrThrow()
        assertEquals("pending", before.status)
        assertEquals(10, before.totalCredits)
        val prompt = "黄昏的海面上亮起五盏浮标灯"
        val updated = restored.editShot(action, 0, ShotEditPayload(
            expectedUpdatedAt = before.updatedAt, prompt = prompt,
        )).getOrThrow()
        assertTrue(updated.updatedAt > before.updatedAt)
        val approval = ActionApprovalPayload(expectedCredits = 10, phase = before.phase, expectedUpdatedAt = before.updatedAt)
        val stale = restored.approveAction(action, approval).exceptionOrNull()
        assertEquals(409, (stale as? ApiException)?.error?.statusCode)
        val off = restored.updateAutopilot(action, false, before.updatedAt).getOrThrow()
        assertTrue(!off.autoFollow)
        val on = restored.updateAutopilot(action, true, off.updatedAt).getOrThrow()
        assertTrue(on.autoFollow)
        val stop = director().updateAutopilot(action, false, off.updatedAt).getOrThrow()
        assertTrue(!stop.autoFollow)
        val late = restored.updateAutopilot(action, true, off.updatedAt).exceptionOrNull()
        assertEquals(409, (late as? ApiException)?.error?.statusCode)
        val latest = restored.getAction(action).getOrThrow()
        assertEquals(stop.updatedAt, latest.updatedAt, 0.0)
        assertTrue(!latest.autoFollow)
        val confirmed = restored.approveAction(action, approval.copy(expectedUpdatedAt = latest.updatedAt)).getOrThrow()
        assertEquals(prompt, confirmed.shots.single().prompt)
        return requireNotNull(confirmed.shots.single().run).id
    }

    @Test
    fun recoversAfterLostResponseAcrossOfflineRestartAndAccountSwitch() = runBlocking {
        val origin = requireNotNull(System.getenv("DS_QA_ORIGIN"))
        check(Regex("http://127[.]0[.]0[.]1:[0-9]+").matches(origin))
        val fixture = File(requireNotNull(System.getenv("DS_QA_FIXTURE")))
        val store = Storage(origin)
        val offline = AtomicBoolean(false)
        val submissions = mutableListOf<String>()
        val chatAttempts = AtomicInteger()
        val interruptions = AtomicInteger()
        val client = OkHttpClient.Builder().proxy(Proxy.NO_PROXY).followRedirects(false)
            .addInterceptor(DynamicBaseUrlInterceptor(store))
            .addInterceptor { chain ->
                val request = chain.request()
                check(request.url.host == "127.0.0.1" && request.url.port == origin.substringAfterLast(':').toInt())
                if (offline.get()) throw IOException("offline")
                val path = request.url.encodedPath
                if (path == "/agent/events" && interruptions.getAndIncrement() == 0) throw IOException("disconnect")
                val response = chain.proceed(request)
                if (path == "/studio-agent/chat" && chatAttempts.incrementAndGet() == 1 && response.isSuccessful) {
                    response.use { requireNotNull(it.body).bytes() }
                    throw IOException("lost completed director stream")
                }
                if (path == "/agent/runs" && request.method == "POST") {
                    submissions.add(requireNotNull(request.header("Idempotency-Key")))
                    if (submissions.size == 1 && response.isSuccessful) {
                        response.close()
                        throw IOException("lost accepted order")
                    }
                }
                response
            }
            .addNetworkInterceptor(AuthInterceptor(store) { origin }).build()
        lateinit var auth: AuthRepository
        val api = Retrofit.Builder().baseUrl(DynamicBaseUrlInterceptor.PLACEHOLDER_BASE_URL)
            .callFactory(SessionCallFactory(client) { auth.loginIdentity })
            .addConverterFactory(DreaminaJson.instance.asConverterFactory("application/json".toMediaType()))
            .build().create(DreaminaApi::class.java)
        auth = AuthRepository(api, store, store, store)
        fun repository() = RunsRepository(api, store, AgentEventStreamClient(client) { auth.loginIdentity },
            { fixture.resolve("orders") }, pollIntervalMs = 500)
        var repo = repository()
        val password = "Demo-password-42"
        suspend fun register(name: String): PublicUser {
            val email = "offline-android-$name@example.test"
            val challenge = auth.requestRegistrationCode(email).getOrThrow()
            return auth.register(name, email, password, challenge.challengeId, fixture.resolve("code").readText()).getOrThrow()
        }
        suspend fun upload(name: String, key: String): AgentUploadResponse {
            val bytes = fixture.resolve(name).readBytes()
            val part = MultipartBody.Part.createFormData("image", name, bytes.toRequestBody("image/png".toMediaType()))
            return api.uploadReference(part, key)
        }
        try {
            val user = register("alice")
            assertEquals(1000, user.creditBalance)
            // The fixture publishes more than a full server queue and one catch-up page.
            fixture.resolve("owner").writeText(user.id)
            val seen = mutableListOf<String>()
            withTimeout(12_000) {
                NotificationStreamClient(client) { auth.loginIdentity }.events(2_000_000_000.0).buffer(1)
                    .first { event ->
                        if (event is NotificationStreamEvent.BannerChanged) delay(150)
                        if (event is NotificationStreamEvent.NewNotification) {
                            assertEquals(user.id, event.notification.recipientUserId)
                            seen.add(event.notification.id)
                            event.notification.id == "notice-380"
                        } else false
                    }
            }
            assertEquals((1..380).map { "notice-$it" }, seen)
            repo.start(user.id, origin)
            val room = upload("room.png", "room-upload-android")
            val cup = upload("cup.png", "cup-upload-android")
            assertEquals(cup.id, upload("cup.png", "cup-upload-android").id)
            assertNotEquals(cup.id, room.id)
            withTimeout(10_000) { while (interruptions.get() < 2) delay(50) }
            val folder = repo.createFolder("海边咖啡馆").getOrThrow()
            val draft = AgentCreatePayload(
                maxCreditCost = 10, taskType = "multimodal2video", idea = "海边咖啡馆窗台上的杯子",
                jimengModel = "seedance2.0fast", resolution = "720p", folderKey = folder.key,
                imageIds = listOf(cup.id, room.id), imageNames = listOf(cup.name, room.name),
                imageRoles = listOf("咖啡杯", "窗台"),
            )
            assertTrue(repo.createRun(draft).isFailure)
            assertEquals(1, submissions.size)
            assertEquals(1, fixture.resolve("orders").listFiles()?.size)
            repo.stop()
            // Recreate both repositories offline. No live order state is carried between them.
            offline.set(true)
            auth = AuthRepository(api, store, store, store)
            auth.bootstrap()
            val local = auth.session.value as SessionState.Authenticated
            assertTrue(local.offlineDegraded)
            assertEquals(user.id, local.user.id)
            repo = repository()
            offline.set(false)
            assertTrue(auth.refreshAfterResume(30_000))
            repo.start(user.id, origin)
            val recovered = repo.createRun(draft.copy(maxCreditCost = 20, folderKey = "")).getOrThrow()
            assertEquals(2, submissions.size)
            assertEquals(submissions.first(), submissions.last())
            assertEquals(0, fixture.resolve("orders").listFiles()?.size)
            val ready = withTimeout(12_000) {
                repo.runs.first { list -> list.any {
                    it.id == recovered.id && it.status in setOf("completed", "failed", "cancelled")
                } }.single()
            }
            assertEquals(ready.error, "completed", ready.status)
            assertEquals(draft.imageIds, ready.imageIds)
            assertEquals(folder.key, ready.folderKey)
            assertEquals(10, ready.creditCost)
            assertEquals(990, auth.refreshSession().getOrThrow().creditBalance)
            assertEquals(ready.id, repo.getHistoryGroup(folder.key).getOrThrow().runs.single().id)
            assertTrue(repo.listHistory().getOrThrow().items.any { it.id == folder.key })
            val detail = repo.getRunDetail(ready.id).getOrThrow()
            val media = store.currentConfig.resolveUrl(requireNotNull(detail.finalVideoUrl))
            client.newCall(okhttp3.Request.Builder().url(media).build()).execute().use {
                assertEquals(200, it.code)
                assertArrayEquals(fixture.resolve("clip.mp4").readBytes(), requireNotNull(it.body).bytes())
            }
            repo.stop()
            auth.logout()
            val other = register("bob")
            repo.start(other.id, origin)
            assertTrue(repo.refreshRuns().getOrThrow().isEmpty())
            assertTrue(repo.runs.value.isEmpty())
            assertFalse(repo.listHistory().getOrThrow().items.any { it.id == folder.key })
            assertEquals(1000, auth.refreshSession().getOrThrow().creditBalance)
            repo.stop()
            auth.logout()
            val again = auth.login(user.email, password).getOrThrow()
            assertEquals(user.id, again.id)
            repo.start(again.id, origin)
            assertEquals(ready.id, repo.refreshRuns().getOrThrow().single().id)
            val directed = withTimeout(30_000) { directorRun(api, client, auth, fixture, "$origin#${again.id}") }
            assertEquals(2, chatAttempts.get())
            val delivered = withTimeout(12_000) {
                repo.runs.first { list -> list.any { it.id == directed && it.status == "completed" } }
            }
            assertEquals(setOf(ready.id, directed), delivered.map { it.id }.toSet())
            val film = repo.getHistoryGroup("conversation:conv-android-loopback").getOrThrow()
            assertEquals(directed, film.runs.single().id)
            assertEquals("第1镜", film.plans.single().shots.single().title)
            assertEquals(980, auth.refreshSession().getOrThrow().creditBalance)
            // A failed workspace order is refunded before retry. Two independent tabs
            // race to enable and stop it. Repeating the old enable must not be billable.
            val failed = repo.createRun(draft.copy(idea = "咖啡杯在窗台边缓慢转动")).getOrThrow()
            val detailRetry = withTimeout(12_000) {
                var latest = repo.getRunDetail(failed.id, followRetry = true).getOrThrow()
                while (latest.autoRetry?.canStart != true) {
                    delay(120)
                    latest = repo.getRunDetail(failed.id, followRetry = true).getOrThrow()
                }
                latest
            }
            assertEquals(10, detailRetry.creditRefund)
            val firstRevision = requireNotNull(detailRetry.autoRetry?.revision)
            assertEquals(0L, firstRevision)
            assertTrue(repo.setAutoRetry(failed.id, true, firstRevision).getOrThrow().autoRetry?.enabled == true)
            val otherWindow = repository()
            try {
                otherWindow.start(again.id, origin)
                val stopped = otherWindow.setAutoRetry(failed.id, false, null).getOrThrow()
                assertFalse(requireNotNull(stopped.autoRetry).enabled)
            } finally {
                otherWindow.stop()
            }
            val stale = repo.setAutoRetry(failed.id, true, firstRevision).exceptionOrNull()
            assertEquals(409, (stale as? ApiException)?.error?.statusCode)
            val revision = requireNotNull(repo.getRunDetail(failed.id, followRetry = true).getOrThrow().autoRetry?.revision)
            assertTrue(revision > firstRevision)
            assertEquals(980, auth.refreshSession().getOrThrow().creditBalance)
            repo.setAutoRetry(failed.id, true, revision).getOrThrow()
            val retried = withTimeout(12_000) {
                var latest = repo.getRunDetail(failed.id, followRetry = true).getOrThrow()
                while (latest.status != "completed") {
                    delay(120)
                    latest = repo.getRunDetail(failed.id, followRetry = true).getOrThrow()
                }
                latest
            }
            assertEquals(failed.id, retried.autoRetryRootId)
            assertNotEquals(failed.id, retried.id)
            assertEquals(1, retried.autoRetry?.attempts)
            assertEquals(draft.imageIds, retried.imageIds)
            assertEquals(970, auth.refreshSession().getOrThrow().creditBalance)
            fixture.resolve("checked").writeText(listOf(ready.id, directed, failed.id, retried.id).joinToString("\n"))
        } finally {
            repo.stop()
            client.dispatcher.cancelAll()
            client.connectionPool.evictAll()
        }
    }
}

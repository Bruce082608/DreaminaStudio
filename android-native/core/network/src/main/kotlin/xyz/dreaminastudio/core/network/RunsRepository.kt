package xyz.dreaminastudio.core.network

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.encodeToString
import retrofit2.HttpException
import xyz.dreaminastudio.core.model.AgentCreatePayload
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentRunAutoRetryUpdate
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.DeleteFolderResponse
import xyz.dreaminastudio.core.model.DeleteHistoryRunsResponse
import xyz.dreaminastudio.core.model.FollowUpCreatePayload
import xyz.dreaminastudio.core.model.FollowUpQuoteResponse
import xyz.dreaminastudio.core.model.HistoryDeletePayload
import xyz.dreaminastudio.core.model.HistoryFolderCreatePayload
import xyz.dreaminastudio.core.model.HistoryGroupDetailResponse
import xyz.dreaminastudio.core.model.HistoryGroupRenamePayload
import xyz.dreaminastudio.core.model.HistoryMovePayload
import xyz.dreaminastudio.core.model.HistoryPageResponse
import xyz.dreaminastudio.core.model.MoveRunsResponse
import xyz.dreaminastudio.core.model.OutputFolder
import xyz.dreaminastudio.core.model.OutputFoldersResponse
import xyz.dreaminastudio.core.model.RenameGroupResponse
import java.io.File

class RunsRepository(
    private val api: DreaminaApi,
    private val localCache: RunCache,
    private val eventStreamClient: AgentEventStreamClient,
    pendingDirectory: () -> File,
    private val pollIntervalMs: Long = RECONCILE_POLL_INTERVAL_MS,
) {
    private val pending = PendingSubmissions(pendingDirectory)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val stateMutex = Mutex()

    private val _runs = MutableStateFlow<List<AgentRun>>(emptyList())
    val runs: StateFlow<List<AgentRun>> = _runs.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    // A fresh identity on each login also rejects replies from a previous login of the same user.
    private class Session(val userId: String, val cacheKey: String) {
        var refresh: Any? = null
        @Volatile var synced = false
    }

    @Volatile private var session: Session? = null
    private var sessionJob: Job? = null

    @Synchronized
    fun start(userId: String, apiBaseUrl: String = "") {
        if (userId.isBlank()) return
        val cacheKey = if (apiBaseUrl.isEmpty()) userId else "$apiBaseUrl#$userId"
        if (session?.cacheKey == cacheKey && sessionJob?.isActive == true) return
        stop()
        val owner = Session(userId, cacheKey)
        session = owner
        sessionJob = scope.launch {
            stateMutex.withLock {
                val cached = localCache.getRunsForUser(owner.cacheKey).filter { it.userId == userId }
                if (cached.isNotEmpty() && _runs.value.isEmpty()) publish(owner, cached)
            }
            val reconnects = Channel<Unit>(Channel.CONFLATED)
            launch {
                eventStreamClient.events().collect { event ->
                    when (event) {
                        AgentStreamEvent.Reconnected -> reconnects.trySend(Unit)
                        is AgentStreamEvent.RunUpdated -> if (event.run.userId == owner.userId) {
                            mergeRun(owner, event.run)
                        }
                        is AgentStreamEvent.RunDeleted -> removeRun(owner, event.runId)
                    }
                }
            }
            launch {
                var result = refreshRuns()
                var retries = INITIAL_SYNC_RETRIES
                var recovering = false
                while (isActive) {
                    // The SSE snapshot omits finished and deleted tasks. Refresh once
                    // on recovery, coalescing repeated reconnects from a flaky proxy.
                    recovering = if (recovering) {
                        delay(pollIntervalMs)
                        reconnects.tryReceive().isSuccess
                    } else {
                        withTimeoutOrNull(pollIntervalMs) { reconnects.receive() } != null
                    }
                    if (session !== owner) break
                    if (recovering) {
                        owner.synced = false
                        retries = INITIAL_SYNC_RETRIES
                    } else if (_isRefreshing.value) {
                        continue
                    } else if (_runs.value.none { CreationEngine.isInFlightRun(it) }) {
                        val status = (result.exceptionOrNull() as? ApiException)?.error?.statusCode
                        if (owner.synced || retries <= 0 || status == null || (status != 0 && status < 500)) continue
                        retries--
                    }
                    result = refreshRuns()
                }
            }
        }
    }

    @Synchronized
    fun stop() {
        session = null
        sessionJob?.cancel()
        sessionJob = null
        _runs.value = emptyList()
        _isRefreshing.value = false
    }

    // Disk I/O stays off the main thread and outside the short start/stop/publish monitor.
    @Synchronized
    private fun publish(owner: Session, runs: List<AgentRun>) {
        if (session === owner) _runs.value = runs
    }

    private suspend fun <T> withSession(call: suspend (Session) -> T): Result<T> {
        val owner = session
        return safeApiCall {
            check(owner != null && session === owner) { "登录会话已变更，请刷新重试" }
            val result = call(owner)
            check(session === owner) { "登录会话已变更，请刷新重试" }
            result
        }
    }

    suspend fun refreshRuns(limit: Int = DEFAULT_RUNS_LIMIT): Result<List<AgentRun>> = withSession { owner ->
        val request = Any()
        val before = synchronized(this) {
            check(session === owner) { "登录会话已变更，请刷新重试" }
            owner.refresh = request
            _isRefreshing.value = true
            _runs.value.associateBy { it.id }
        }
        try {
            val remote = api.getAgentRuns(limit = limit, active = false)
            check(remote.all { it.userId == owner.userId }) { "任务账号不匹配，请刷新重试" }
            stateMutex.withLock {
                if (synchronized(this) { session !== owner || owner.refresh !== request }) {
                    return@withLock _runs.value
                }
                // Preserve creations, deletions and newer detail/SSE events received during this GET.
                val current = _runs.value.associateBy { it.id }
                val next = remote.associateBy { it.id }.toMutableMap()
                for (id in before.keys - current.keys) next.remove(id)
                for ((id, local) in current) {
                    val incoming = next[id]
                    val preserve = if (incoming == null) before[id] != local
                        else !shouldAcceptUpdate(local, incoming)
                    if (preserve) next[id] = local
                }
                val sorted = next.values.sortedByDescending { it.createdAt }
                localCache.replaceRunsForUser(owner.cacheKey, sorted)
                publish(owner, sorted)
                owner.synced = true
                sorted
            }
        } finally {
            synchronized(this) {
                if (session === owner && owner.refresh === request) _isRefreshing.value = false
            }
        }
    }

    suspend fun createRun(payload: AgentCreatePayload): Result<AgentRun> = withSession { owner ->
        // A changed quote or unavailable history folder must not create a second debit.
        val signature = DreaminaJson.instance.encodeToString(payload.copy(maxCreditCost = 0, folderKey = ""))
        submit(owner, "create", signature) { key -> api.createAgentRun(payload, idempotencyKey = key) }
    }

    suspend fun cancelRun(runId: String): Result<AgentRun> = withSession { owner ->
        api.cancelAgentRun(runId).also { mergeRun(owner, it) }
    }

    suspend fun deleteRun(runId: String): Result<Unit> = withSession { owner ->
        api.deleteAgentRun(runId).toUnitResult().getOrThrow()
        removeRun(owner, runId)
    }

    suspend fun setAutoRetry(runId: String, enabled: Boolean, expectedRevision: Long?): Result<AgentRun> = withSession { owner ->
        val update = AgentRunAutoRetryUpdate(enabled, expectedRevision.takeIf { enabled })
        api.setAgentRunAutoRetry(runId, update).also { mergeRun(owner, it) }
    }

    suspend fun getRunDetail(runId: String, followRetry: Boolean = false): Result<AgentRun> = withSession { owner ->
        api.getAgentRun(runId, followRetry).also { mergeRun(owner, it) }
    }

    suspend fun listHistory(
        limit: Int = 12,
        cursor: String? = null,
        category: String = "all",
        query: String = "",
    ): Result<HistoryPageResponse> = withSession {
        api.getHistory(limit = limit, cursor = cursor, category = category, q = query)
    }

    suspend fun getHistoryGroup(
        key: String,
        limit: Int = 48,
        offset: Int = 0,
    ): Result<HistoryGroupDetailResponse> = withSession {
        api.getHistoryGroup(key = key, limit = limit, offset = offset)
    }

    suspend fun listFolders(): Result<OutputFoldersResponse> = withSession { api.getOutputFolders() }

    suspend fun createFolder(name: String): Result<OutputFolder> = withSession {
        api.createOutputFolder(HistoryFolderCreatePayload(name = name))
    }

    suspend fun deleteFolder(key: String): Result<DeleteFolderResponse> = withSession {
        api.deleteOutputFolder(key = key)
    }

    suspend fun renameGroup(key: String, name: String): Result<RenameGroupResponse> = withSession {
        api.renameHistoryGroup(HistoryGroupRenamePayload(key = key, name = name))
    }

    suspend fun moveRuns(runIds: List<String>, folderKey: String): Result<MoveRunsResponse> = withSession { owner ->
        val result = api.moveHistoryRuns(HistoryMovePayload(runIds = runIds, folderKey = folderKey))
        if (session === owner) refreshRuns()
        result
    }

    suspend fun deleteHistoryRuns(
        groupKey: String,
        runIds: List<String>,
    ): Result<DeleteHistoryRunsResponse> = withSession { owner ->
        val result = api.deleteHistoryRuns(HistoryDeletePayload(runIds = runIds, groupKey = groupKey))
        for (id in (result.runIds + runIds).distinct()) removeRun(owner, id)
        result
    }

    suspend fun quoteFollowUp(
        runId: String,
        kind: String,
        resolution: String = "",
        mode: String = "",
    ): Result<FollowUpQuoteResponse> = withSession {
        api.quoteFollowUp(runId, kind, resolution, mode)
    }

    suspend fun createFollowUp(
        runId: String,
        payload: FollowUpCreatePayload,
    ): Result<AgentRun> = withSession { owner ->
        val signature = DreaminaJson.instance.encodeToString(payload.copy(maxCreditCost = 0))
        submit(owner, "follow-up:$runId", signature) { key -> api.createFollowUp(runId, payload, idempotencyKey = key) }
    }

    private suspend fun submit(
        owner: Session,
        operation: String,
        signature: String,
        send: suspend (String) -> AgentRun,
    ): AgentRun {
        // Recover an accepted run after a lost response, even across restarts and quote changes.
        val attempt = pending.reserve(owner.cacheKey, operation, signature)
        check(session === owner) { "登录会话已变更，请刷新重试" }
        val created = try {
            send(attempt.key)
        } catch (error: HttpException) {
            // A price change is also a 409. Only explicit retirement permits a fresh
            // key on the next user action. Never resubmit automatically here.
            if (error.code() != 409 || error.response()?.headers()?.values("X-Dreamina-Retired-Key") != listOf("1")) {
                throw error
            }
            if (session === owner) pending.acknowledge(attempt)
            throw ApiException(
                ParsedApiError(409, "原任务已删除，本次未重复扣费。再次提交会创建新任务并重新扣费，请先确认内容。"),
                error,
            )
        }
        mergeRun(owner, created)
        if (session === owner) pending.acknowledge(attempt)
        return created
    }

    private suspend fun mergeRun(owner: Session, incoming: AgentRun) {
        check(incoming.id.isNotBlank() && incoming.userId == owner.userId) { "任务账号或编号不匹配，请刷新重试" }
        stateMutex.withLock {
            if (session !== owner) return
            val current = _runs.value
            val existing = current.firstOrNull { it.id == incoming.id }
            if (existing != null && !shouldAcceptUpdate(existing, incoming)) return
            localCache.upsertRun(owner.cacheKey, incoming)
            val updated = if (existing == null) listOf(incoming) + current
                else current.map { if (it.id == incoming.id) incoming else it }
            publish(owner, updated.sortedByDescending { it.createdAt })
        }
    }

    private suspend fun removeRun(owner: Session, runId: String) {
        if (runId.isBlank()) return
        stateMutex.withLock {
            if (session !== owner) return
            localCache.deleteRun(owner.cacheKey, runId)
            publish(owner, _runs.value.filterNot { it.id == runId })
        }
    }

    private fun shouldAcceptUpdate(existing: AgentRun, incoming: AgentRun): Boolean {
        if (incoming.updatedAt > existing.updatedAt) return true
        if (incoming.updatedAt < existing.updatedAt) return false
        val currentRevision = existing.autoRetry?.revision
        val nextRevision = incoming.autoRetry?.revision
        if (currentRevision != null && nextRevision != null && nextRevision < currentRevision) return false
        val existingInFlight = CreationEngine.isInFlightRun(existing)
        val incomingInFlight = CreationEngine.isInFlightRun(incoming)
        return existingInFlight || !incomingInFlight
    }

    companion object {
        const val DEFAULT_RUNS_LIMIT = 50
        private const val INITIAL_SYNC_RETRIES = 3
        const val RECONCILE_POLL_INTERVAL_MS = 20_000L
    }
}

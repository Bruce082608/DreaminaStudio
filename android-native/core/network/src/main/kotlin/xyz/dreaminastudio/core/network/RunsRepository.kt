package xyz.dreaminastudio.core.network

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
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
import java.util.UUID

class RunsRepository(
    private val api: DreaminaApi,
    private val localCache: LocalRunCache,
    private val eventStreamClient: AgentEventStreamClient,
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val stateMutex = Mutex()

    private val _runs = MutableStateFlow<List<AgentRun>>(emptyList())
    val runs: StateFlow<List<AgentRun>> = _runs.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    private var activeUserId: String? = null
    private var sessionJob: Job? = null

    fun start(userId: String) {
        if (userId.isBlank()) return
        if (activeUserId == userId && sessionJob?.isActive == true) {
            return
        }
        stop()
        activeUserId = userId

        sessionJob = scope.launch {
            // Instant offline hydration from SQLite WAL cache.
            val cached = localCache.getRunsForUser(userId)
            if (cached.isNotEmpty()) {
                stateMutex.withLock {
                    if (_runs.value.isEmpty()) {
                        _runs.value = cached
                    }
                }
            }

            // Initial remote fetch.
            launch { refreshRuns() }

            // Live SSE stream.
            launch {
                eventStreamClient.events().collect { event ->
                    when (event) {
                        is AgentStreamEvent.RunUpdated -> mergeRun(event.run, persist = true)
                        is AgentStreamEvent.RunDeleted -> removeRun(event.runId)
                    }
                }
            }

            // 20-second reconciliation polling fallback while any run is in-flight.
            launch {
                while (isActive) {
                    delay(RECONCILE_POLL_INTERVAL_MS)
                    val hasActiveRuns = _runs.value.any { CreationEngine.isInFlightRun(it) }
                    if (hasActiveRuns) {
                        refreshRuns()
                    }
                }
            }
        }
    }

    fun stop() {
        sessionJob?.cancel()
        sessionJob = null
        activeUserId = null
        _runs.value = emptyList()
        _isRefreshing.value = false
    }

    suspend fun refreshRuns(limit: Int = DEFAULT_RUNS_LIMIT): Result<List<AgentRun>> =
        withContext(Dispatchers.IO) {
            _isRefreshing.value = true
            try {
                val remote = api.getAgentRuns(limit = limit, active = false)
                val userId = activeUserId
                stateMutex.withLock {
                    if (userId != null) {
                        localCache.replaceRunsForUser(userId, remote)
                    } else {
                        localCache.upsertRuns(remote)
                    }
                    _runs.value = remote.sortedByDescending { it.createdAt }
                }
                Result.success(_runs.value)
            } catch (throwable: Throwable) {
                Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
            } finally {
                _isRefreshing.value = false
            }
        }

    suspend fun createRun(
        payload: AgentCreatePayload,
        idempotencyKey: String? = UUID.randomUUID().toString(),
    ): Result<AgentRun> = withContext(Dispatchers.IO) {
        try {
            val created = api.createAgentRun(payload, idempotencyKey = idempotencyKey)
            onRunCreated(created)
            Result.success(created)
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun onRunCreated(run: AgentRun) {
        mergeRun(run, persist = true)
    }

    suspend fun cancelRun(runId: String): Result<AgentRun> = withContext(Dispatchers.IO) {
        try {
            val updated = api.cancelAgentRun(runId)
            mergeRun(updated, persist = true)
            Result.success(updated)
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun deleteRun(runId: String): Result<Unit> = withContext(Dispatchers.IO) {
        try {
            val response = api.deleteAgentRun(runId)
            if (!response.isSuccessful) {
                val parsed = ApiErrorParser.parse(
                    statusCode = response.code(),
                    errorBody = response.errorBody()?.string(),
                )
                return@withContext Result.failure(ApiException(parsed))
            }
            removeRun(runId)
            Result.success(Unit)
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun setAutoRetry(runId: String, enabled: Boolean): Result<AgentRun> =
        withContext(Dispatchers.IO) {
            try {
                val updated = api.setAgentRunAutoRetry(
                    runId = runId,
                    payload = AgentRunAutoRetryUpdate(enabled = enabled),
                )
                mergeRun(updated, persist = true)
                Result.success(updated)
            } catch (throwable: Throwable) {
                Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
            }
        }

    suspend fun getRunDetail(runId: String, followRetry: Boolean = false): Result<AgentRun> =
        withContext(Dispatchers.IO) {
            try {
                val run = api.getAgentRun(runId = runId, followRetry = followRetry)
                mergeRun(run, persist = true)
                Result.success(run)
            } catch (throwable: Throwable) {
                Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
            }
        }

    suspend fun listHistory(
        limit: Int = 12,
        cursor: String? = null,
        category: String = "all",
        query: String = "",
    ): Result<HistoryPageResponse> = withContext(Dispatchers.IO) {
        try {
            Result.success(api.getHistory(limit = limit, cursor = cursor, category = category, q = query))
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun getHistoryGroup(
        key: String,
        limit: Int = 48,
        offset: Int = 0,
    ): Result<HistoryGroupDetailResponse> = withContext(Dispatchers.IO) {
        try {
            Result.success(api.getHistoryGroup(key = key, limit = limit, offset = offset))
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun listFolders(): Result<OutputFoldersResponse> = withContext(Dispatchers.IO) {
        try {
            Result.success(api.getOutputFolders())
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun createFolder(name: String): Result<OutputFolder> = withContext(Dispatchers.IO) {
        try {
            Result.success(api.createOutputFolder(HistoryFolderCreatePayload(name = name)))
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun deleteFolder(key: String): Result<DeleteFolderResponse> = withContext(Dispatchers.IO) {
        try {
            Result.success(api.deleteOutputFolder(key = key))
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun renameGroup(key: String, name: String): Result<RenameGroupResponse> =
        withContext(Dispatchers.IO) {
            try {
                Result.success(api.renameHistoryGroup(HistoryGroupRenamePayload(key = key, name = name)))
            } catch (throwable: Throwable) {
                Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
            }
        }

    suspend fun moveRuns(runIds: List<String>, folderKey: String): Result<MoveRunsResponse> =
        withContext(Dispatchers.IO) {
            try {
                val res = api.moveHistoryRuns(HistoryMovePayload(runIds = runIds, folderKey = folderKey))
                refreshRuns()
                Result.success(res)
            } catch (throwable: Throwable) {
                Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
            }
        }

    suspend fun deleteHistoryRuns(
        groupKey: String,
        runIds: List<String>,
    ): Result<DeleteHistoryRunsResponse> = withContext(Dispatchers.IO) {
        try {
            val res = api.deleteHistoryRuns(HistoryDeletePayload(runIds = runIds, groupKey = groupKey))
            for (deletedId in res.runIds) {
                removeRun(deletedId)
            }
            for (selectedId in runIds) {
                removeRun(selectedId)
            }
            Result.success(res)
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun quoteFollowUp(
        runId: String,
        kind: String,
        resolution: String = "",
        mode: String = "",
    ): Result<FollowUpQuoteResponse> = withContext(Dispatchers.IO) {
        try {
            Result.success(
                api.quoteFollowUp(
                    runId = runId,
                    kind = kind,
                    resolution = resolution,
                    mode = mode,
                ),
            )
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    suspend fun createFollowUp(
        runId: String,
        payload: FollowUpCreatePayload,
        idempotencyKey: String? = UUID.randomUUID().toString(),
    ): Result<AgentRun> = withContext(Dispatchers.IO) {
        try {
            val created = api.createFollowUp(
                runId = runId,
                payload = payload,
                idempotencyKey = idempotencyKey,
            )
            onRunCreated(created)
            Result.success(created)
        } catch (throwable: Throwable) {
            Result.failure(ApiException(ApiErrorParser.parseThrowable(throwable), throwable))
        }
    }

    private suspend fun mergeRun(incoming: AgentRun, persist: Boolean) {
        if (incoming.id.isBlank()) return
        stateMutex.withLock {
            val currentList = _runs.value
            val existing = currentList.firstOrNull { it.id == incoming.id }
            if (existing != null && !shouldAcceptUpdate(existing, incoming)) {
                return
            }
            if (persist) {
                localCache.upsertRun(incoming)
            }
            val updatedList = if (existing == null) {
                (listOf(incoming) + currentList).sortedByDescending { it.createdAt }
            } else {
                currentList
                    .map { if (it.id == incoming.id) incoming else it }
                    .sortedByDescending { it.createdAt }
            }
            _runs.value = updatedList
        }
    }

    private suspend fun removeRun(runId: String) {
        if (runId.isBlank()) return
        stateMutex.withLock {
            localCache.deleteRun(runId)
            _runs.value = _runs.value.filterNot { it.id == runId }
        }
    }

    private fun shouldAcceptUpdate(existing: AgentRun, incoming: AgentRun): Boolean {
        if (incoming.updatedAt > existing.updatedAt) return true
        if (incoming.updatedAt < existing.updatedAt) return false
        val existingInFlight = CreationEngine.isInFlightRun(existing)
        val incomingInFlight = CreationEngine.isInFlightRun(incoming)
        return existingInFlight || !incomingInFlight
    }

    companion object {
        const val DEFAULT_RUNS_LIMIT = 50
        const val RECONCILE_POLL_INTERVAL_MS = 20_000L
    }
}

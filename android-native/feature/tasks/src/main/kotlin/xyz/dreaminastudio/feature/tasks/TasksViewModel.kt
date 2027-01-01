package xyz.dreaminastudio.feature.tasks

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import java.util.Locale
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.media.MediaExportManager
import xyz.dreaminastudio.core.media.MediaExportState
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationContractState
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.FollowUpCreatePayload
import xyz.dreaminastudio.core.model.HistoryCounts
import xyz.dreaminastudio.core.model.HistoryGroup
import xyz.dreaminastudio.core.model.HistoryGroupDetailResponse
import xyz.dreaminastudio.core.model.OutputFolder
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.SessionState
import xyz.dreaminastudio.core.network.ApiException
import xyz.dreaminastudio.core.network.AuthRepository
import xyz.dreaminastudio.core.network.CreationContractRepository
import xyz.dreaminastudio.core.network.RunsRepository
import xyz.dreaminastudio.core.network.ServerConfigStore

enum class GalleryBrowseMode(val label: String) {
    ARTWORKS("作品墙"),
    FOLDERS("文件夹"),
}

enum class GalleryCategory(val raw: String, val label: String) {
    ALL("all", "全部"),
    SINGLE("single", "创作"),
    DIRECTOR("director", "AI 导演"),
    FAILED("failed", "失败"),
}

enum class FollowUpKind(val raw: String, val title: String) {
    FINALIZE("finalize", "样片转正片"),
    UPSCALE("upscale", "视频超分");

    companion object {
        fun fromRaw(raw: String): FollowUpKind =
            if (raw.equals("finalize", ignoreCase = true)) FINALIZE else UPSCALE
    }
}

data class FullscreenViewerState(
    val run: AgentRun,
    val initialIndex: Int = 0,
    val isLoadingDetail: Boolean = false,
    val hasCurrentDetail: Boolean = false,
    val retryRequest: Any? = null,
    val retryError: String? = null,
) {
    // History summaries omit reference IDs and roles, even when a preview is available.
    val remixSource: AgentRun? get() = run.takeUnless { it.summaryOnly }

    val canEnableRetry: Boolean get() = hasCurrentDetail && !isLoadingDetail && retryRequest == null &&
        run.status == "failed" && run.creditCost >= 0 &&
        run.autoRetry?.let { !it.enabled && it.canStart && it.revision != null } == true
    val canStopRetry: Boolean get() = !isLoadingDetail && retryRequest == null && run.autoRetry?.enabled == true
    val retryCreditLimit: Int? get() = run.creditCost.takeIf { canEnableRetry }

    fun withDetail(detail: AgentRun?): FullscreenViewerState {
        val next = detail?.takeIf {
            if (it.summaryOnly || (run.userId.isNotBlank() && it.userId != run.userId)) return@takeIf false
            if (it.id != run.id) {
                // follow_retry can advance to a newer child, never to another order or an older attempt.
                return@takeIf it.autoRetryRootId == (run.autoRetryRootId ?: run.id) && it.createdAt >= run.createdAt
            }
            if (run.summaryOnly) return@takeIf true
            val oldRevision = run.autoRetry?.revision
            val revision = it.autoRetry?.revision
            it.updatedAt >= run.updatedAt && (oldRevision == null || revision == null || revision >= oldRevision)
        }
        return copy(run = next ?: run, isLoadingDetail = false, hasCurrentDetail = next != null, retryRequest = null)
    }

    fun withLiveRun(update: AgentRun): FullscreenViewerState {
        if (update.id != run.id || update.updatedAt < run.updatedAt || (update.summaryOnly && !run.summaryOnly)) return this
        if (run.userId.isNotBlank() && update.userId != run.userId) return this
        val oldRevision = run.autoRetry?.revision
        val revision = update.autoRetry?.revision
        if (oldRevision != null && revision != null && revision < oldRevision) return this
        // SSE and list responses omit the switch even on a still-failed task.
        if (update.updatedAt == run.updatedAt && update.status == run.status &&
            run.autoRetry != null && update.autoRetry == null) return this
        val next = if (CreationEngine.isInFlightRun(update) && update.autoRetry == null && run.autoRetry?.enabled == true) {
            update.copy(autoRetry = run.autoRetry)
        } else update
        return copy(run = next, hasCurrentDetail = hasCurrentDetail && next == run)
    }
}

data class FollowUpSheetState(
    val run: AgentRun,
    val kind: FollowUpKind,
    val availableModes: List<String> = emptyList(),
    val selectedMode: String = "",
    val availableResolutions: List<String> = emptyList(),
    val selectedResolution: String = "",
    val quoteCredits: Int? = null,
    val isQuoting: Boolean = false,
    val quoteError: String? = null,
    val isSubmitting: Boolean = false,
    val submitError: String? = null,
) {
    fun payload() = FollowUpCreatePayload(
        kind = kind.raw,
        resolution = selectedResolution,
        mode = selectedMode,
        maxCreditCost = quoteCredits ?: 0,
    )
}

data class TasksUiState(
    val browseMode: GalleryBrowseMode = GalleryBrowseMode.ARTWORKS,
    val selectedCategory: String = GalleryCategory.ALL.raw,
    val searchQuery: String = "",
    val inFlightRuns: List<AgentRun> = emptyList(),
    val galleryRuns: List<AgentRun> = emptyList(),
    val historyGroups: List<HistoryGroup> = emptyList(),
    val historyCounts: HistoryCounts? = null,
    val nextCursor: String? = null,
    val isLoadingHistory: Boolean = false,
    val isLoadingMore: Boolean = false,
    val isRefreshing: Boolean = false,
    val openedGroupKey: String? = null,
    val openedGroupDetail: HistoryGroupDetailResponse? = null,
    val isLoadingGroupDetail: Boolean = false,
    val folders: List<OutputFolder> = emptyList(),
    val unfiledKey: String = "folder:unfiled",
    val viewerState: FullscreenViewerState? = null,
    val exportState: MediaExportState = MediaExportState.Idle,
    val followUpSheetState: FollowUpSheetState? = null,
    val contractState: CreationContractState,
    val creditBalance: Int = 0,
    val bannerMessage: String? = null,
    val errorMessage: String? = null,
)

object TasksFilterEngine {
    internal fun needsHistoryReload(
        previous: SessionState.Authenticated?,
        current: SessionState.Authenticated?,
    ): Boolean = current != null && (
        previous?.user?.id != current.user.id || (previous.offlineDegraded && !current.offlineDegraded)
    )


    private val PLAN_RUN_KEY_REGEX = Regex("^studio-plan:([A-Za-z0-9_-]+):(\\d+)(?::r(\\d+))?$")
    private val WHITESPACE_REGEX = Regex("\\s+")

    fun splitAndFilterRuns(
        liveRuns: List<AgentRun>,
        historyGroups: List<HistoryGroup>,
        category: String,
        query: String,
        contract: CreationContract,
    ): Pair<List<AgentRun>, List<AgentRun>> {
        val inFlight = liveRuns
            .filter { CreationEngine.isInFlightRun(it) }
            .sortedByDescending { it.createdAt }
        val activeChainKeys = inFlight.map { taskChainKey(it) }.toSet()

        val mergedById = LinkedHashMap<String, AgentRun>()
        for (run in liveRuns) {
            if (!CreationEngine.isInFlightRun(run) && run.id.isNotBlank()) {
                mergedById[run.id] = run
            }
        }
        for (group in historyGroups) {
            val groupRuns = group.runs.ifEmpty { group.covers }
            for (run in groupRuns) {
                if (run.id.isBlank() || CreationEngine.isInFlightRun(run)) continue
                val existing = mergedById[run.id]
                val preferred = if (existing == null || (existing.summaryOnly && !run.summaryOnly)) run else existing
                val cover = preferred.previewUrl?.takeIf { it.isNotBlank() }
                    ?: run.previewUrl?.takeIf { it.isNotBlank() }
                    ?: existing?.previewUrl?.takeIf { it.isNotBlank() }
                mergedById[run.id] = if (cover == preferred.previewUrl) preferred else preferred.copy(previewUrl = cover)
            }
        }

        val collapsed = collapseRunsForDisplay(
            runs = mergedById.values.toList(),
            activeChainKeys = activeChainKeys,
        )

        val normalizedQuery = query.trim().lowercase(Locale.US)
        val filteredGallery = collapsed
            .filter { run ->
                matchesCategory(run, category) && matchesQuery(run, normalizedQuery, contract)
            }
            .sortedByDescending { it.createdAt }

        return inFlight to filteredGallery
    }

    fun taskChainKey(run: AgentRun): String = taskChainIdentity(run).first

    fun collapseRunsForDisplay(
        runs: List<AgentRun>,
        activeChainKeys: Set<String> = emptySet(),
    ): List<AgentRun> {
        if (runs.isEmpty()) return emptyList()

        // 1. Collapse auto-retry and AI Director shot-retry chains.
        val chainCollapsed = ArrayList<AgentRun>(runs.size)
        val byChain = runs.groupBy { taskChainIdentity(it) }
        val byChainKey = LinkedHashMap<String, MutableList<Pair<AgentRun, Int>>>()
        for ((identity, groupRuns) in byChain) {
            val (chainKey, attempt) = identity
            val bucket = byChainKey.getOrPut(chainKey) { mutableListOf() }
            for (run in groupRuns) {
                bucket.add(run to attempt)
            }
        }

        for ((chainKey, candidates) in byChainKey) {
            if (chainKey in activeChainKeys) {
                val completedCandidates = candidates.filter { it.first.status == "completed" }
                if (completedCandidates.isNotEmpty()) {
                    chainCollapsed.add(pickPreferredChainRun(completedCandidates))
                }
            } else {
                chainCollapsed.add(pickPreferredChainRun(candidates))
            }
        }

        // 2. Keep all non-failed runs intact, and keep only the latest failed record per task signature.
        val nonFailed = ArrayList<AgentRun>(chainCollapsed.size)
        val failedByFingerprint = LinkedHashMap<String, AgentRun>()
        for (run in chainCollapsed) {
            if (run.status != "failed") {
                nonFailed.add(run)
                continue
            }
            val fingerprint = failedTaskFingerprint(run)
            val existing = failedByFingerprint[fingerprint]
            if (existing == null || isMoreRecentFailure(candidate = run, existing = existing)) {
                failedByFingerprint[fingerprint] = run
            }
        }

        return (nonFailed + failedByFingerprint.values).sortedByDescending { it.createdAt }
    }

    private fun taskChainIdentity(run: AgentRun): Pair<String, Int> {
        val planMatch = PLAN_RUN_KEY_REGEX.matchEntire(run.idempotencyKey.orEmpty().trim())
        if (planMatch != null) {
            val actionId = planMatch.groupValues[1]
            val shotIndex = planMatch.groupValues[2]
            val attempt = planMatch.groupValues[3].toIntOrNull() ?: 0
            return "plan:$actionId:$shotIndex" to attempt
        }
        val rootId = run.autoRetryRootId?.trim()?.takeIf { it.isNotEmpty() } ?: run.id
        return "retry:$rootId" to 0
    }

    private fun pickPreferredChainRun(candidates: List<Pair<AgentRun, Int>>): AgentRun {
        return candidates.maxWith(
            Comparator { (a, attemptA), (b, attemptB) ->
                val completedCmp = (a.status == "completed").compareTo(b.status == "completed")
                if (completedCmp != 0) return@Comparator completedCmp

                val attemptCmp = attemptA.compareTo(attemptB)
                if (attemptCmp != 0) return@Comparator attemptCmp

                val createdCmp = a.createdAt.compareTo(b.createdAt)
                if (createdCmp != 0) return@Comparator createdCmp

                val updatedCmp = a.updatedAt.compareTo(b.updatedAt)
                if (updatedCmp != 0) return@Comparator updatedCmp

                val detailCmp = (!a.summaryOnly).compareTo(!b.summaryOnly)
                if (detailCmp != 0) return@Comparator detailCmp

                val rootCmp = (!a.autoRetryRootId.isNullOrBlank()).compareTo(!b.autoRetryRootId.isNullOrBlank())
                if (rootCmp != 0) return@Comparator rootCmp

                a.id.compareTo(b.id)
            },
        ).first
    }

    private fun failedTaskFingerprint(run: AgentRun): String {
        val hasTitleSource = run.idea.isNotBlank() ||
            run.scenes.any { it.title.isNotBlank() || it.prompt.isNotBlank() }
        if (!hasTitleSource) {
            return "id:${run.id}"
        }
        val normalizedTitle = TasksFormatters.runTitle(run)
            .trim()
            .lowercase(Locale.US)
            .replace(WHITESPACE_REGEX, " ")
        if (normalizedTitle.isEmpty()) {
            return "id:${run.id}"
        }
        return listOf(
            run.creationMode,
            run.taskType,
            run.jimengModel,
            run.resolution,
            run.ratio,
            run.duration.toString(),
            run.folderKey.orEmpty(),
            normalizedTitle,
        ).joinToString("|")
    }

    private fun isMoreRecentFailure(candidate: AgentRun, existing: AgentRun): Boolean {
        if (candidate.createdAt != existing.createdAt) {
            return candidate.createdAt > existing.createdAt
        }
        if (candidate.updatedAt != existing.updatedAt) {
            return candidate.updatedAt > existing.updatedAt
        }
        if (candidate.summaryOnly != existing.summaryOnly) {
            return !candidate.summaryOnly
        }
        return candidate.id > existing.id
    }

    fun matchesCategory(run: AgentRun, category: String): Boolean = when (category) {
        GalleryCategory.SINGLE.raw -> run.creationMode != "director"
        GalleryCategory.DIRECTOR.raw -> run.creationMode == "director"
        GalleryCategory.FAILED.raw -> run.status == "failed"
        else -> true
    }

    fun matchesQuery(
        run: AgentRun,
        normalizedQuery: String,
        contract: CreationContract,
    ): Boolean {
        if (normalizedQuery.isEmpty()) return true
        val modelName = CreationEngine.modelDisplayName(contract, run.taskType, run.jimengModel)
        val taskLabel = CreationEngine.taskLabel(run.taskType)
        return run.idea.lowercase(Locale.US).contains(normalizedQuery) ||
            run.style.lowercase(Locale.US).contains(normalizedQuery) ||
            run.jimengModel.lowercase(Locale.US).contains(normalizedQuery) ||
            modelName.lowercase(Locale.US).contains(normalizedQuery) ||
            taskLabel.lowercase(Locale.US).contains(normalizedQuery) ||
            run.id.lowercase(Locale.US).contains(normalizedQuery) ||
            run.scenes.any { scene ->
                scene.title.lowercase(Locale.US).contains(normalizedQuery) ||
                    scene.prompt.lowercase(Locale.US).contains(normalizedQuery)
            }
    }
}

class TasksViewModel(
    private val runsRepository: RunsRepository,
    private val contractRepository: CreationContractRepository,
    private val authRepository: AuthRepository,
    private val serverConfigStore: ServerConfigStore,
    private val mediaExportManager: MediaExportManager,
) : ViewModel() {

    private val _uiState = MutableStateFlow(
        TasksUiState(
            contractState = contractRepository.state.value,
            creditBalance = (authRepository.session.value as? SessionState.Authenticated)?.user?.creditBalance ?: 0,
        ),
    )
    val uiState: StateFlow<TasksUiState> = _uiState.asStateFlow()

    val serverConfig: StateFlow<ServerConfig> = serverConfigStore.config

    private var latestLiveRuns: List<AgentRun> = runsRepository.runs.value
    private var historyLoadJob: Job? = null
    private var searchDebounceJob: Job? = null
    private var exportJob: Job? = null
    private var quoteJob: Job? = null
    private var viewerDetailJob: Job? = null

    init {
        viewModelScope.launch {
            runsRepository.runs.collect { runs ->
                latestLiveRuns = runs
                recomputeAndApply { state ->
                    val activeViewer = state.viewerState
                    val updatedViewer = if (activeViewer != null) {
                        val updatedRun = runs.firstOrNull { it.id == activeViewer.run.id }
                        updatedRun?.let(activeViewer::withLiveRun) ?: activeViewer
                    } else {
                        null
                    }
                    state.copy(viewerState = updatedViewer)
                }
            }
        }

        viewModelScope.launch {
            runsRepository.isRefreshing.collect { refreshing ->
                _uiState.update { it.copy(isRefreshing = refreshing) }
            }
        }

        viewModelScope.launch {
            contractRepository.state.collect { contractState ->
                recomputeAndApply { it.copy(contractState = contractState) }
            }
        }

        viewModelScope.launch {
            var previous: SessionState.Authenticated? = null
            authRepository.session.collect { session ->
                val current = session as? SessionState.Authenticated
                _uiState.update { it.copy(creditBalance = current?.user?.creditBalance ?: 0) }
                if (TasksFilterEngine.needsHistoryReload(previous, current)) loadInitialData()
                previous = current
            }
        }
    }

    private fun loadInitialData() {
        loadHistory(reset = true)
        loadFolders()
    }

    fun refresh() {
        viewModelScope.launch {
            runsRepository.refreshRuns().onFailure { error ->
                _uiState.update { it.copy(errorMessage = extractErrorMessage(error, "刷新任务失败")) }
            }
        }
        loadHistory(reset = true)
        loadFolders()
        _uiState.value.openedGroupKey?.let { openGroup(it) }
    }

    fun loadMoreHistory() {
        val state = _uiState.value
        val cursor = state.nextCursor
        if (state.isLoadingHistory || state.isLoadingMore || cursor.isNullOrBlank()) return
        loadHistory(reset = false, cursor = cursor)
    }

    fun setBrowseMode(mode: GalleryBrowseMode) {
        _uiState.update { state ->
            state.copy(
                browseMode = mode,
                openedGroupKey = if (mode == GalleryBrowseMode.ARTWORKS) null else state.openedGroupKey,
                openedGroupDetail = if (mode == GalleryBrowseMode.ARTWORKS) null else state.openedGroupDetail,
            )
        }
        if (mode == GalleryBrowseMode.FOLDERS && _uiState.value.folders.isEmpty()) {
            loadFolders()
        }
    }

    fun setCategory(category: String) {
        if (_uiState.value.selectedCategory == category) return
        recomputeAndApply { it.copy(selectedCategory = category, errorMessage = null) }
        loadHistory(reset = true)
    }

    fun setSearchQuery(query: String) {
        recomputeAndApply { it.copy(searchQuery = query) }
        searchDebounceJob?.cancel()
        searchDebounceJob = viewModelScope.launch {
            delay(320L)
            loadHistory(reset = true)
        }
    }

    fun openGroup(groupKey: String) {
        _uiState.update {
            it.copy(
                browseMode = GalleryBrowseMode.FOLDERS,
                openedGroupKey = groupKey,
                isLoadingGroupDetail = true,
                errorMessage = null,
            )
        }
        viewModelScope.launch {
            runsRepository.getHistoryGroup(key = groupKey).fold(
                onSuccess = { detail ->
                    _uiState.update { state ->
                        if (state.openedGroupKey == groupKey) {
                            state.copy(
                                openedGroupDetail = detail,
                                isLoadingGroupDetail = false,
                            )
                        } else {
                            state
                        }
                    }
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(
                            isLoadingGroupDetail = false,
                            errorMessage = extractErrorMessage(error, "加载分组详情失败"),
                        )
                    }
                },
            )
        }
    }

    fun closeGroup() {
        _uiState.update {
            it.copy(
                openedGroupKey = null,
                openedGroupDetail = null,
                isLoadingGroupDetail = false,
            )
        }
    }

    fun createFolder(name: String) {
        val trimmed = name.trim()
        if (trimmed.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "请输入文件夹名称") }
            return
        }
        viewModelScope.launch {
            runsRepository.createFolder(trimmed).fold(
                onSuccess = { created ->
                    _uiState.update { state ->
                        val updated = listOf(created) + state.folders.filterNot { it.key == created.key }
                        state.copy(
                            folders = updated,
                            bannerMessage = "已创建文件夹「${created.name}」",
                        )
                    }
                    loadHistory(reset = true)
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(error, "创建文件夹失败"))
                    }
                },
            )
        }
    }

    fun renameGroup(key: String, name: String) {
        val trimmed = name.trim()
        if (trimmed.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "名称不能为空") }
            return
        }
        viewModelScope.launch {
            runsRepository.renameGroup(key = key, name = trimmed).fold(
                onSuccess = { renamed ->
                    _uiState.update { state ->
                        val updatedFolders = state.folders.map { folder ->
                            if (folder.key == key) folder.copy(name = renamed.name) else folder
                        }
                        val updatedGroups = state.historyGroups.map { group ->
                            if (group.id == key) group.copy(title = renamed.name, renamed = true) else group
                        }
                        val updatedDetail = if (state.openedGroupKey == key) {
                            state.openedGroupDetail?.copy(title = renamed.name)
                        } else {
                            state.openedGroupDetail
                        }
                        state.copy(
                            folders = updatedFolders,
                            historyGroups = updatedGroups,
                            openedGroupDetail = updatedDetail,
                            bannerMessage = "已重命名为「${renamed.name}」",
                        )
                    }
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(error, "重命名失败"))
                    }
                },
            )
        }
    }

    fun deleteFolder(key: String) {
        viewModelScope.launch {
            runsRepository.deleteFolder(key = key).fold(
                onSuccess = { res ->
                    _uiState.update { state ->
                        val isCurrentlyOpen = state.openedGroupKey == key
                        state.copy(
                            folders = state.folders.filterNot { it.key == key },
                            historyGroups = state.historyGroups.filterNot { it.id == key },
                            openedGroupKey = if (isCurrentlyOpen) null else state.openedGroupKey,
                            openedGroupDetail = if (isCurrentlyOpen) null else state.openedGroupDetail,
                            bannerMessage = if (res.moved > 0) {
                                "已删除文件夹，${res.moved} 个作品已移至未归档"
                            } else {
                                "已删除文件夹"
                            },
                        )
                    }
                    loadHistory(reset = true)
                    loadFolders()
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(error, "删除文件夹失败"))
                    }
                },
            )
        }
    }

    fun moveRuns(runIds: List<String>, folderKey: String) {
        if (runIds.isEmpty()) return
        viewModelScope.launch {
            runsRepository.moveRuns(runIds = runIds, folderKey = folderKey).fold(
                onSuccess = { res ->
                    val folderName = if (folderKey == _uiState.value.unfiledKey || folderKey.isBlank()) {
                        "未归档"
                    } else {
                        _uiState.value.folders.firstOrNull { it.key == folderKey }?.name ?: "目标文件夹"
                    }
                    _uiState.update { state ->
                        state.copy(
                            bannerMessage = "已移动 ${res.moved.coerceAtLeast(runIds.size)} 个作品至「$folderName」",
                        )
                    }
                    loadHistory(reset = true)
                    loadFolders()
                    _uiState.value.openedGroupKey?.let { openGroup(it) }
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(error, "移动作品失败"))
                    }
                },
            )
        }
    }

    fun cancelRun(runId: String) {
        viewModelScope.launch {
            runsRepository.cancelRun(runId).fold(
                onSuccess = {
                    _uiState.update { it.copy(bannerMessage = "已发送取消请求") }
                    launch { authRepository.refreshSession() }
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(error, "取消任务失败"))
                    }
                },
            )
        }
    }

    fun toggleAutoRetry(displayed: AgentRun, enabled: Boolean) {
        val viewer = _uiState.value.viewerState ?: return
        if (viewer.run != displayed || !(if (enabled) viewer.canEnableRetry else viewer.canStopRetry)) return
        val request = Any()
        _uiState.update { it.copy(viewerState = viewer.copy(retryRequest = request, retryError = null)) }
        viewModelScope.launch {
            val result = runsRepository.setAutoRetry(displayed.id, enabled, displayed.autoRetry?.revision)
            val error = result.exceptionOrNull()?.let { extractErrorMessage(it, "更新自动重试失败") }
            // A lost response or a concurrent stop requires a read, never an automatic second PATCH.
            val detail = result.getOrNull() ?: runsRepository.getRunDetail(displayed.id, followRetry = true).getOrNull()
            _uiState.update { state ->
                val active = state.viewerState
                if (active == null || active.retryRequest !== request) state else state.copy(
                    viewerState = active.withDetail(detail).copy(retryError = error),
                )
            }
        }
    }

    fun deleteRun(runId: String) {
        viewModelScope.launch {
            runsRepository.deleteRun(runId).fold(
                onSuccess = {
                    recomputeAndApply { state ->
                        val nextViewer = if (state.viewerState?.run?.id == runId) null else state.viewerState
                        val nextDetail = state.openedGroupDetail?.let { detail ->
                            detail.copy(
                                runs = detail.runs.filterNot { it.id == runId },
                                total = (detail.total - 1).coerceAtLeast(0),
                            )
                        }
                        val nextGroups = state.historyGroups.map { group ->
                            group.copy(
                                runs = group.runs.filterNot { it.id == runId },
                                covers = group.covers.filterNot { it.id == runId },
                            )
                        }
                        state.copy(
                            viewerState = nextViewer,
                            openedGroupDetail = nextDetail,
                            historyGroups = nextGroups,
                            bannerMessage = "已删除创作记录",
                        )
                    }
                    loadHistory(reset = true)
                    loadFolders()
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(error, "删除记录失败"))
                    }
                },
            )
        }
    }

    fun openRunById(runId: String) {
        val cleanId = runId.trim()
        if (cleanId.isEmpty()) return
        val state = _uiState.value
        val existing = runsRepository.runs.value.firstOrNull { it.id == cleanId }
            ?: state.galleryRuns.firstOrNull { it.id == cleanId }
            ?: state.inFlightRuns.firstOrNull { it.id == cleanId }
            ?: state.openedGroupDetail?.runs?.firstOrNull { it.id == cleanId }
        openViewer(existing ?: AgentRun(id = cleanId, summaryOnly = true))
    }

    fun openViewer(run: AgentRun, initialIndex: Int = 0) {
        viewerDetailJob?.cancel()
        exportJob?.cancel()
        _uiState.update {
            it.copy(
                viewerState = FullscreenViewerState(
                    run = run,
                    initialIndex = initialIndex.coerceAtLeast(0),
                    isLoadingDetail = true,
                ),
                exportState = MediaExportState.Idle,
            )
        }
        loadViewerDetail(run.id)
    }

    fun retryViewerDetail() {
        val viewer = _uiState.value.viewerState ?: return
        if (viewer.isLoadingDetail || viewer.retryRequest != null) return
        _uiState.update { it.copy(viewerState = viewer.copy(isLoadingDetail = true, retryError = null)) }
        loadViewerDetail(viewer.run.id)
    }

    private fun loadViewerDetail(runId: String) {
        viewerDetailJob = viewModelScope.launch {
            val detail = runsRepository.getRunDetail(runId, followRetry = true).getOrNull()
            _uiState.update { state ->
                val current = state.viewerState
                if (current?.run?.id == runId) state.copy(viewerState = current.withDetail(detail)) else state
            }
        }
    }

    fun closeViewer() {
        viewerDetailJob?.cancel()
        exportJob?.cancel()
        _uiState.update {
            it.copy(
                viewerState = null,
                exportState = MediaExportState.Idle,
            )
        }
    }

    fun saveToGallery(url: String, filename: String, mimeType: String = "") {
        exportJob?.cancel()
        exportJob = viewModelScope.launch {
            mediaExportManager.saveToGallery(
                rawUrl = url,
                filename = filename,
                mimeTypeHint = mimeType,
            ).collect { exportState ->
                _uiState.update { state ->
                    val nextBanner = if (exportState is MediaExportState.Success) {
                        exportState.message
                    } else {
                        state.bannerMessage
                    }
                    state.copy(
                        exportState = exportState,
                        bannerMessage = nextBanner,
                    )
                }
            }
        }
    }

    fun shareMedia(
        activityContext: Context,
        url: String,
        filename: String,
        mimeType: String = "",
    ) {
        exportJob?.cancel()
        exportJob = viewModelScope.launch {
            mediaExportManager.shareMedia(
                activityContext = activityContext,
                rawUrl = url,
                filename = filename,
                mimeTypeHint = mimeType,
            ).collect { exportState ->
                _uiState.update { it.copy(exportState = exportState) }
            }
        }
    }

    fun resetExportState() {
        _uiState.update { it.copy(exportState = MediaExportState.Idle) }
    }

    fun openFollowUpSheet(run: AgentRun, kind: String) {
        openFollowUpSheet(run, FollowUpKind.fromRaw(kind))
    }

    fun openFollowUpSheet(run: AgentRun, kind: FollowUpKind) {
        if (_uiState.value.followUpSheetState?.isSubmitting == true) return
        val contractState = _uiState.value.contractState
        val contract = contractState.contract
        val pricing = contractState.pricing

        val sheetState = if (kind == FollowUpKind.FINALIZE) {
            val res = contract.novel.finalizeResolution.ifBlank { "1080p" }
            val estimate = CreationEngine.calculateFollowUpCreditCost(
                contract = contract,
                run = run,
                kind = kind.raw,
                resolution = res,
                pricing = pricing,
            )
            FollowUpSheetState(
                run = run,
                kind = kind,
                availableModes = emptyList(),
                selectedMode = "",
                availableResolutions = listOf(res),
                selectedResolution = res,
                quoteCredits = estimate,
                isQuoting = true,
            )
        } else {
            val modes = contract.novel.upscaleModes.filter { mode ->
                CreationEngine.getRunUpscaleTargets(contract, run, mode, pricing).isNotEmpty()
            }.ifEmpty { contract.novel.upscaleModes }
            val defaultMode = modes.firstOrNull().orEmpty()
            val resolutions = CreationEngine.getRunUpscaleTargets(contract, run, defaultMode, pricing)
            val defaultRes = resolutions.firstOrNull().orEmpty()
            val estimate = CreationEngine.calculateFollowUpCreditCost(
                contract = contract,
                run = run,
                kind = kind.raw,
                resolution = defaultRes,
                mode = defaultMode,
                pricing = pricing,
            )
            FollowUpSheetState(
                run = run,
                kind = kind,
                availableModes = modes,
                selectedMode = defaultMode,
                availableResolutions = resolutions,
                selectedResolution = defaultRes,
                quoteCredits = estimate,
                isQuoting = defaultRes.isNotEmpty(),
            )
        }

        _uiState.update { it.copy(followUpSheetState = sheetState) }
        fetchFollowUpQuote(sheetState)
    }

    fun updateUpscaleOption(resolution: String, mode: String) {
        val current = _uiState.value.followUpSheetState ?: return
        if (current.kind != FollowUpKind.UPSCALE || current.isSubmitting) return

        val contractState = _uiState.value.contractState
        val contract = contractState.contract
        val pricing = contractState.pricing

        val nextMode = mode.ifBlank { current.selectedMode }
        val allowedResolutions = CreationEngine.getRunUpscaleTargets(
            contract = contract,
            run = current.run,
            mode = nextMode,
            pricing = pricing,
        )
        val nextResolution = when {
            resolution in allowedResolutions -> resolution
            current.selectedResolution in allowedResolutions -> current.selectedResolution
            else -> allowedResolutions.firstOrNull().orEmpty()
        }
        val localEstimate = CreationEngine.calculateFollowUpCreditCost(
            contract = contract,
            run = current.run,
            kind = FollowUpKind.UPSCALE.raw,
            resolution = nextResolution,
            mode = nextMode,
            pricing = pricing,
        )

        val updated = current.copy(
            selectedMode = nextMode,
            availableResolutions = allowedResolutions,
            selectedResolution = nextResolution,
            quoteCredits = localEstimate,
            isQuoting = nextResolution.isNotEmpty(),
            quoteError = null,
            submitError = null,
        )
        _uiState.update { it.copy(followUpSheetState = updated) }
        fetchFollowUpQuote(updated)
    }

    fun submitFollowUp() {
        val sheet = _uiState.value.followUpSheetState ?: return
        if (sheet.isSubmitting) return
        if (sheet.kind == FollowUpKind.UPSCALE && sheet.selectedResolution.isBlank()) return
        quoteJob?.cancel()
        val pending = sheet.copy(isQuoting = false, isSubmitting = true, submitError = null)
        _uiState.update { it.copy(followUpSheetState = pending) }
        viewModelScope.launch {
            runsRepository.createFollowUp(
                runId = sheet.run.id,
                payload = sheet.payload(),
            ).fold(
                onSuccess = {
                    _uiState.update { state ->
                        if (state.followUpSheetState !== pending) return@update state
                        state.copy(
                            followUpSheetState = null,
                            viewerState = null,
                            bannerMessage = "已提交${sheet.kind.title}任务，正在排队处理",
                        )
                    }
                    launch { authRepository.refreshSession() }
                },
                onFailure = { error ->
                    val message = extractErrorMessage(error, "提交${sheet.kind.title}失败")
                    _uiState.update { state ->
                        if (state.followUpSheetState !== pending) return@update state
                        val revised = (error as? ApiException)?.error?.requiredCredits
                        state.copy(
                            followUpSheetState = pending.copy(
                                isSubmitting = false,
                                quoteCredits = revised ?: pending.quoteCredits,
                                quoteError = if (revised == null) pending.quoteError else null,
                                submitError = message,
                            ),
                        )
                    }
                },
            )
        }
    }

    fun closeFollowUpSheet() {
        if (_uiState.value.followUpSheetState?.isSubmitting == true) return
        quoteJob?.cancel()
        _uiState.update { it.copy(followUpSheetState = null) }
    }

    fun dismissBanner() {
        _uiState.update { it.copy(bannerMessage = null) }
    }

    fun dismissError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    private fun fetchFollowUpQuote(sheet: FollowUpSheetState) {
        quoteJob?.cancel()
        if (sheet.kind == FollowUpKind.UPSCALE && sheet.selectedResolution.isBlank()) {
            _uiState.update { state ->
                val active = state.followUpSheetState ?: return@update state
                state.copy(followUpSheetState = active.copy(isQuoting = false, quoteError = "当前视频暂无更高超分档位"))
            }
            return
        }
        quoteJob = viewModelScope.launch {
            runsRepository.quoteFollowUp(
                runId = sheet.run.id,
                kind = sheet.kind.raw,
                resolution = sheet.selectedResolution,
                mode = sheet.selectedMode,
            ).fold(
                onSuccess = { quote ->
                    _uiState.update { state ->
                        val active = state.followUpSheetState ?: return@update state
                        if (active == sheet) {
                            state.copy(
                                followUpSheetState = active.copy(
                                    quoteCredits = quote.credits,
                                    isQuoting = false,
                                    quoteError = null,
                                ),
                            )
                        } else {
                            state
                        }
                    }
                },
                onFailure = { error ->
                    _uiState.update { state ->
                        val active = state.followUpSheetState ?: return@update state
                        if (active == sheet) {
                            state.copy(
                                followUpSheetState = active.copy(
                                    isQuoting = false,
                                    quoteError = extractErrorMessage(error, "实时报价获取失败，已显示本地估算"),
                                ),
                            )
                        } else {
                            state
                        }
                    }
                },
            )
        }
    }

    private fun loadHistory(reset: Boolean, cursor: String? = null) {
        if (reset) {
            historyLoadJob?.cancel()
        }
        val stateSnapshot = _uiState.value
        val category = stateSnapshot.selectedCategory
        val query = stateSnapshot.searchQuery.trim()

        historyLoadJob = viewModelScope.launch {
            _uiState.update {
                if (reset) {
                    it.copy(isLoadingHistory = true, isLoadingMore = false)
                } else {
                    it.copy(isLoadingMore = true)
                }
            }
            runsRepository.listHistory(
                limit = HISTORY_PAGE_SIZE,
                cursor = if (reset) null else cursor,
                category = category,
                query = query,
            ).fold(
                onSuccess = { page ->
                    recomputeAndApply { state ->
                        val mergedGroups = if (reset) {
                            page.items
                        } else {
                            val existingIds = state.historyGroups.map { it.id }.toSet()
                            state.historyGroups + page.items.filterNot { it.id in existingIds }
                        }
                        state.copy(
                            historyGroups = mergedGroups,
                            historyCounts = page.counts,
                            nextCursor = page.nextCursor,
                            isLoadingHistory = false,
                            isLoadingMore = false,
                        )
                    }
                },
                onFailure = { error ->
                    _uiState.update {
                        it.copy(
                            isLoadingHistory = false,
                            isLoadingMore = false,
                            errorMessage = if (reset && it.galleryRuns.isEmpty()) {
                                extractErrorMessage(error, "加载历史记录失败")
                            } else {
                                it.errorMessage
                            },
                        )
                    }
                },
            )
        }
    }

    private fun loadFolders() {
        viewModelScope.launch {
            runsRepository.listFolders().onSuccess { response ->
                _uiState.update {
                    it.copy(
                        folders = response.folders,
                        unfiledKey = response.unfiledKey.ifBlank { "folder:unfiled" },
                    )
                }
            }
        }
    }

    private fun recomputeAndApply(transform: (TasksUiState) -> TasksUiState) {
        _uiState.update { current ->
            val updated = transform(current)
            val (inFlight, gallery) = TasksFilterEngine.splitAndFilterRuns(
                liveRuns = latestLiveRuns,
                historyGroups = updated.historyGroups,
                category = updated.selectedCategory,
                query = updated.searchQuery,
                contract = updated.contractState.contract,
            )
            updated.copy(
                inFlightRuns = inFlight,
                galleryRuns = gallery,
            )
        }
    }

    private fun extractErrorMessage(error: Throwable, fallback: String): String {
        return (error as? ApiException)?.error?.message?.takeIf { it.isNotBlank() }
            ?: error.message?.takeIf { it.isNotBlank() }
            ?: fallback
    }

    override fun onCleared() {
        historyLoadJob?.cancel()
        searchDebounceJob?.cancel()
        exportJob?.cancel()
        quoteJob?.cancel()
        viewerDetailJob?.cancel()
        super.onCleared()
    }

    companion object {
        private const val HISTORY_PAGE_SIZE = 16

        fun factory(
            runsRepository: RunsRepository,
            contractRepository: CreationContractRepository,
            authRepository: AuthRepository,
            serverConfigStore: ServerConfigStore,
            mediaExportManager: MediaExportManager,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                if (modelClass.isAssignableFrom(TasksViewModel::class.java)) {
                    return TasksViewModel(
                        runsRepository = runsRepository,
                        contractRepository = contractRepository,
                        authRepository = authRepository,
                        serverConfigStore = serverConfigStore,
                        mediaExportManager = mediaExportManager,
                    ) as T
                }
                throw IllegalArgumentException("Unknown ViewModel class: ${modelClass.name}")
            }
        }
    }
}

package xyz.dreaminastudio.feature.inspiration

import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.model.InspirationAnalysisInput
import xyz.dreaminastudio.core.model.InspirationBriefDraft
import xyz.dreaminastudio.core.model.InspirationCandidate
import xyz.dreaminastudio.core.model.InspirationConfig
import xyz.dreaminastudio.core.model.InspirationIdea
import xyz.dreaminastudio.core.model.InspirationReportRecord
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import xyz.dreaminastudio.core.network.ApiException
import xyz.dreaminastudio.core.network.AssetsRepository
import xyz.dreaminastudio.core.network.InspirationRepository
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.network.UploadRepository
import xyz.dreaminastudio.core.network.UploadState
import java.util.UUID

enum class InspirationSection(val label: String) {
    SEARCH("找参考"),
    ANALYZE("提交拆解"),
    REPORTS("拆解报告"),
}

enum class ReportSubTab(val label: String) {
    CONTENT("内容拆解"),
    IDEAS("创作点子"),
}

data class InspirationUiState(
    val currentSection: InspirationSection = InspirationSection.SEARCH,
    val config: InspirationConfig? = null,
    val isLoadingConfig: Boolean = false,
    val configError: String? = null,
    val searchQuery: String = "",
    val candidates: List<InspirationCandidate> = emptyList(),
    val hasSearched: Boolean = false,
    val isSearching: Boolean = false,
    val searchError: String? = null,
    val sourceUrlInput: String = "",
    val extractedUrlPreview: String? = null,
    val uploadedVideo: UploadedReferenceItem? = null,
    val transcriptInput: String = "",
    val charactersInput: String = "",
    val creativeDirectionInput: String = "",
    val audienceNotesInput: String = "",
    val allowAnalysis: Boolean = false,
    val isSubmittingReport: Boolean = false,
    val submitError: String? = null,
    val reports: List<InspirationReportRecord> = emptyList(),
    val selectedReport: InspirationReportRecord? = null,
    val reportSubTab: ReportSubTab = ReportSubTab.CONTENT,
    val isLoadingReports: Boolean = false,
    val reportsError: String? = null,
    val briefDraft: InspirationBriefDraft? = null,
    val selectedIdeaForBrief: InspirationIdea? = null,
    val assetRoleAnnotations: Map<String, String> = emptyMap(),
    val libraryAssets: List<LibraryAsset> = emptyList(),
    val isUploadingAsset: Boolean = false,
    val briefAssetError: String? = null,
    val bannerMessage: String? = null,
) {
    val hasPendingReports: Boolean
        get() = reports.any { InspirationBriefBuilder.isReportPending(it.status) } ||
            InspirationBriefBuilder.isReportPending(selectedReport?.status)

    val selectedBriefAssets: List<LibraryAsset>
        get() {
            val ids = briefDraft?.referenceIds.orEmpty()
            if (ids.isEmpty()) return emptyList()
            val byId = libraryAssets.associateBy { it.id }
            return ids.mapNotNull { byId[it] }
        }
}

class InspirationViewModel(
    private val inspirationRepository: InspirationRepository,
    private val uploadRepository: UploadRepository,
    private val assetsRepository: AssetsRepository,
    private val serverConfigStore: ServerConfigStore,
) : ViewModel() {

    private val _uiState = MutableStateFlow(
        InspirationUiState(
            libraryAssets = assetsRepository.assets.value,
        ),
    )
    val uiState: StateFlow<InspirationUiState> = _uiState.asStateFlow()

    val serverConfig: StateFlow<ServerConfig> = serverConfigStore.config

    private var pollingJob: Job? = null
    private var videoUploadJob: Job? = null
    private var searchJob: Job? = null

    init {
        viewModelScope.launch {
            assetsRepository.assets.collect { assets ->
                _uiState.update { current ->
                    current.copy(libraryAssets = assets)
                }
            }
        }
        loadConfig()
        refreshReports()
    }

    fun selectSection(section: InspirationSection) {
        _uiState.update { current ->
            if (current.currentSection == section) current else current.copy(currentSection = section)
        }
        if (section == InspirationSection.REPORTS && _uiState.value.reports.isEmpty()) {
            refreshReports()
        }
    }

    fun loadConfig() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoadingConfig = true, configError = null) }
            inspirationRepository.getConfig()
                .onSuccess { cfg ->
                    _uiState.update {
                        it.copy(
                            config = cfg,
                            isLoadingConfig = false,
                            configError = null,
                        )
                    }
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(
                            isLoadingConfig = false,
                            configError = extractErrorMessage(err, "读取灵感服务配置失败"),
                        )
                    }
                }
        }
    }

    fun updateSearchQuery(query: String) {
        _uiState.update { it.copy(searchQuery = query, searchError = null) }
    }

    fun search(queryOverride: String? = null) {
        val targetQuery = (queryOverride ?: _uiState.value.searchQuery).trim()
        if (queryOverride != null) {
            _uiState.update { it.copy(searchQuery = queryOverride) }
        }
        val effectiveQuery = targetQuery.ifEmpty { "新角色" }
        searchJob?.cancel()
        searchJob = viewModelScope.launch {
            _uiState.update {
                it.copy(
                    isSearching = true,
                    searchError = null,
                )
            }
            inspirationRepository.search(effectiveQuery)
                .onSuccess { results ->
                    _uiState.update {
                        it.copy(
                            candidates = results,
                            hasSearched = true,
                            isSearching = false,
                            searchError = null,
                        )
                    }
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(
                            hasSearched = true,
                            isSearching = false,
                            searchError = extractErrorMessage(err, "搜索参考视频失败"),
                        )
                    }
                }
        }
    }

    fun useCandidateForAnalysis(candidate: InspirationCandidate) {
        val extracted = InspirationBriefBuilder.extractSupportedShareUrl(candidate.url)
        _uiState.update { current ->
            val prefillCharacters = if (
                current.charactersInput.isBlank() &&
                current.searchQuery.isNotBlank() &&
                current.searchQuery.trim() != "新角色"
            ) {
                current.searchQuery.trim()
            } else {
                current.charactersInput
            }
            current.copy(
                currentSection = InspirationSection.ANALYZE,
                sourceUrlInput = candidate.url,
                extractedUrlPreview = extracted,
                charactersInput = prefillCharacters,
                submitError = null,
                bannerMessage = "已填入参考视频，确认信息后即可开始拆解",
            )
        }
    }

    fun prefillSharedContent(sharedText: String) {
        val extracted = InspirationBriefBuilder.extractSupportedShareUrl(sharedText)
        _uiState.update { current ->
            current.copy(
                currentSection = InspirationSection.ANALYZE,
                sourceUrlInput = sharedText,
                extractedUrlPreview = extracted,
                submitError = null,
                bannerMessage = if (extracted != null) {
                    "已识别分享视频链接"
                } else {
                    "已粘贴分享内容，请确认视频链接或改用本地视频"
                },
            )
        }
    }

    fun uploadLocalVideo(uri: Uri) {
        videoUploadJob?.cancel()
        val metadata = uploadRepository.readMetadata(uri)
        val maxBytes = _uiState.value.config?.maxVideoBytes ?: DEFAULT_MAX_VIDEO_BYTES
        if (metadata.sizeBytes == 0L) {
            _uiState.update { it.copy(submitError = "参考视频为空，请重新选择") }
            return
        }
        if (metadata.sizeBytes > maxBytes && maxBytes > 0L) {
            val maxMb = (maxBytes / (1024L * 1024L)).coerceAtLeast(1L)
            _uiState.update { it.copy(submitError = "参考视频不能超过 $maxMb MB") }
            return
        }

        val localKey = UUID.randomUUID().toString()
        _uiState.update {
            it.copy(
                submitError = null,
                uploadedVideo = UploadedReferenceItem(
                    localKey = localKey,
                    name = metadata.fileName,
                    mediaType = "video",
                    localUriString = uri.toString(),
                    uploadProgress = 0f,
                    isUploading = true,
                ),
            )
        }

        videoUploadJob = viewModelScope.launch {
            uploadRepository.uploadReferenceFlow(uri).collect { state ->
                when (state) {
                    is UploadState.Progress -> {
                        _uiState.update { current ->
                            val item = current.uploadedVideo ?: return@update current
                            current.copy(
                                uploadedVideo = item.copy(
                                    uploadProgress = state.fraction,
                                    isUploading = true,
                                    error = null,
                                ),
                            )
                        }
                    }

                    is UploadState.Success -> {
                        val response = state.response
                        val maxSeconds = _uiState.value.config?.maxVideoSeconds ?: DEFAULT_MAX_VIDEO_SECONDS
                        val duration = response.durationSeconds
                        val durationError = if (duration != null && duration > maxSeconds) {
                            "视频时长约 ${duration.toInt()} 秒，超出 $maxSeconds 秒限制，请先剪短后再提交"
                        } else {
                            null
                        }
                        _uiState.update { current ->
                            current.copy(
                                uploadedVideo = current.uploadedVideo?.copy(
                                    id = response.id,
                                    name = response.name.ifBlank { metadata.fileName },
                                    mediaType = response.mediaType,
                                    durationSeconds = duration,
                                    uploadProgress = 1f,
                                    isUploading = false,
                                    error = durationError,
                                ),
                                submitError = durationError,
                                bannerMessage = if (durationError == null) {
                                    "参考视频已上传，可开始拆解"
                                } else {
                                    current.bannerMessage
                                },
                            )
                        }
                    }

                    is UploadState.Error -> {
                        _uiState.update { current ->
                            current.copy(
                                uploadedVideo = current.uploadedVideo?.copy(
                                    isUploading = false,
                                    error = state.message,
                                ),
                                submitError = state.message,
                            )
                        }
                    }
                }
            }
        }
    }

    fun clearUploadedVideo() {
        videoUploadJob?.cancel()
        videoUploadJob = null
        _uiState.update { it.copy(uploadedVideo = null, submitError = null) }
    }

    fun updateAnalyzeFields(
        sourceUrl: String? = null,
        transcript: String? = null,
        characters: String? = null,
        creativeDirection: String? = null,
        audienceNotes: String? = null,
        allowAnalysis: Boolean? = null,
    ) {
        _uiState.update { current ->
            val nextSource = sourceUrl ?: current.sourceUrlInput
            val nextPreview = if (sourceUrl != null) {
                InspirationBriefBuilder.extractSupportedShareUrl(nextSource)
            } else {
                current.extractedUrlPreview
            }
            current.copy(
                sourceUrlInput = nextSource,
                extractedUrlPreview = nextPreview,
                transcriptInput = transcript ?: current.transcriptInput,
                charactersInput = characters ?: current.charactersInput,
                creativeDirectionInput = creativeDirection ?: current.creativeDirectionInput,
                audienceNotesInput = audienceNotes ?: current.audienceNotesInput,
                allowAnalysis = allowAnalysis ?: current.allowAnalysis,
                submitError = null,
            )
        }
    }

    fun submitReport() {
        val state = _uiState.value
        if (state.isSubmittingReport) return
        if (state.uploadedVideo?.isUploading == true) {
            _uiState.update { it.copy(submitError = "参考视频正在上传，请稍候") }
            return
        }
        val config = state.config
        if (config != null && !config.analysisAvailable) {
            _uiState.update { it.copy(submitError = "视频拆解服务暂未配置，请联系管理员或稍后再试") }
            return
        }
        if (!state.allowAnalysis) {
            _uiState.update { it.copy(submitError = "请先勾选同意将素材提交给分析服务") }
            return
        }
        val uploadedErr = state.uploadedVideo?.error
        if (!uploadedErr.isNullOrBlank()) {
            _uiState.update { it.copy(submitError = uploadedErr) }
            return
        }

        val referenceId = state.uploadedVideo?.id?.takeIf { it.isNotBlank() }.orEmpty()
        val rawUrl = state.sourceUrlInput.trim()
        val resolvedUrl = state.extractedUrlPreview.orEmpty()
        val transcript = state.transcriptInput.trim()

        if (rawUrl.isNotEmpty() && resolvedUrl.isEmpty() && referenceId.isEmpty() && transcript.isEmpty()) {
            _uiState.update {
                it.copy(submitError = "未识别到 B 站或抖音单视频链接，请粘贴作品链接或完整分享文案")
            }
            return
        }
        if (referenceId.isEmpty() && resolvedUrl.isEmpty() && transcript.isEmpty()) {
            _uiState.update {
                it.copy(submitError = "请提供 B 站/抖音链接、上传本地视频或填写字幕稿")
            }
            return
        }

        val payload = InspirationAnalysisInput(
            referenceId = referenceId,
            sourceUrl = if (resolvedUrl.isNotEmpty()) resolvedUrl else rawUrl,
            characters = state.charactersInput.trim(),
            creativeDirection = state.creativeDirectionInput.trim(),
            transcript = transcript,
            audienceNotes = state.audienceNotesInput.trim(),
            allowAnalysis = true,
            analysisProvider = config?.analysisProvider.orEmpty(),
        )

        viewModelScope.launch {
            _uiState.update { it.copy(isSubmittingReport = true, submitError = null) }
            inspirationRepository.createReport(payload)
                .onSuccess { created ->
                    _uiState.update { current ->
                        val updatedList = listOf(created) + current.reports.filterNot { it.id == created.id }
                        current.copy(
                            isSubmittingReport = false,
                            submitError = null,
                            reports = updatedList,
                            selectedReport = created,
                            reportSubTab = ReportSubTab.CONTENT,
                            currentSection = InspirationSection.REPORTS,
                            bannerMessage = "已提交拆解任务，正在队列中处理",
                        )
                    }
                    ensurePollingIfNeeded()
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(
                            isSubmittingReport = false,
                            submitError = extractErrorMessage(err, "提交拆解失败"),
                        )
                    }
                }
        }
    }

    fun refreshReports() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoadingReports = true, reportsError = null) }
            val selectedId = _uiState.value.selectedReport?.id
            val listResult = inspirationRepository.listReports()
            val detailResult = selectedId?.let { inspirationRepository.getReport(it) }

            listResult
                .onSuccess { list ->
                    _uiState.update { current ->
                        val refreshedDetail = detailResult?.getOrNull()
                        current.copy(
                            reports = list,
                            selectedReport = refreshedDetail ?: current.selectedReport?.let { existing ->
                                list.find { it.id == existing.id } ?: existing
                            },
                            isLoadingReports = false,
                            reportsError = null,
                        )
                    }
                    ensurePollingIfNeeded()
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(
                            isLoadingReports = false,
                            reportsError = extractErrorMessage(err, "读取拆解报告失败"),
                        )
                    }
                }
        }
    }

    fun openReport(id: String) {
        if (id.isBlank()) return
        _uiState.update { current ->
            val preview = current.reports.find { it.id == id }
            current.copy(
                currentSection = InspirationSection.REPORTS,
                selectedReport = preview ?: current.selectedReport,
                reportSubTab = ReportSubTab.CONTENT,
                reportsError = null,
            )
        }
        viewModelScope.launch {
            inspirationRepository.getReport(id)
                .onSuccess { detail ->
                    _uiState.update { current ->
                        current.copy(
                            selectedReport = detail,
                            reports = current.reports.map { if (it.id == detail.id) detail else it },
                            reportsError = null,
                        )
                    }
                    ensurePollingIfNeeded()
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(reportsError = extractErrorMessage(err, "读取报告详情失败"))
                    }
                }
        }
    }

    fun closeReportDetail() {
        _uiState.update { it.copy(selectedReport = null) }
    }

    fun selectReportSubTab(tab: ReportSubTab) {
        _uiState.update { it.copy(reportSubTab = tab) }
    }

    fun openBriefEditor(idea: InspirationIdea) {
        val state = _uiState.value
        val report = state.selectedReport
        val ideas = report?.report?.ideas.orEmpty()
        val ideaIndex = ideas.indexOf(idea).takeIf { it >= 0 }
        val initialCharacters = report?.characters?.takeIf { it.isNotBlank() }
            ?: state.charactersInput.trim()
        val initialDirection = report?.creativeDirection?.takeIf { it.isNotBlank() }
            ?: state.creativeDirectionInput.trim()

        _uiState.update {
            it.copy(
                selectedIdeaForBrief = idea,
                briefDraft = InspirationBriefDraft(
                    ideaIndex = ideaIndex,
                    characters = initialCharacters,
                    direction = initialDirection,
                    notes = "",
                    referenceIds = emptyList(),
                ),
                assetRoleAnnotations = emptyMap(),
                briefAssetError = null,
            )
        }
        if (state.libraryAssets.isEmpty()) {
            viewModelScope.launch {
                assetsRepository.refresh()
            }
        }
    }

    fun closeBriefEditor() {
        _uiState.update {
            it.copy(
                briefDraft = null,
                selectedIdeaForBrief = null,
                assetRoleAnnotations = emptyMap(),
                briefAssetError = null,
            )
        }
    }

    fun updateBriefFields(
        direction: String? = null,
        characters: String? = null,
        notes: String? = null,
    ) {
        _uiState.update { current ->
            val draft = current.briefDraft ?: return@update current
            current.copy(
                briefDraft = draft.copy(
                    direction = direction ?: draft.direction,
                    characters = characters ?: draft.characters,
                    notes = notes ?: draft.notes,
                ),
            )
        }
    }

    fun toggleBriefAsset(asset: LibraryAsset) {
        _uiState.update { current ->
            val draft = current.briefDraft ?: return@update current
            val existingIds = draft.referenceIds
            if (asset.id in existingIds) {
                current.copy(
                    briefDraft = draft.copy(referenceIds = existingIds.filterNot { it == asset.id }),
                    assetRoleAnnotations = current.assetRoleAnnotations - asset.id,
                    briefAssetError = null,
                )
            } else if (existingIds.size >= InspirationBriefBuilder.MAX_BRIEF_ASSETS) {
                current.copy(
                    briefAssetError = "最多选择 ${InspirationBriefBuilder.MAX_BRIEF_ASSETS} 张参考图",
                )
            } else {
                current.copy(
                    briefDraft = draft.copy(referenceIds = existingIds + asset.id),
                    briefAssetError = null,
                )
            }
        }
    }

    fun updateBriefRoleAnnotation(assetId: String, role: String) {
        _uiState.update { current ->
            current.copy(
                assetRoleAnnotations = current.assetRoleAnnotations + (assetId to role),
            )
        }
    }

    fun uploadBriefAssetImages(uris: List<Uri>, category: LibraryCategory) {
        if (uris.isEmpty() || _uiState.value.isUploadingAsset) return
        viewModelScope.launch {
            _uiState.update { it.copy(isUploadingAsset = true, briefAssetError = null) }
            val uploadedAssets = mutableListOf<LibraryAsset>()
            var firstError: Throwable? = null
            for (uri in uris) {
                assetsRepository.uploadAsset(uri = uri, category = category)
                    .onSuccess { created -> uploadedAssets += created }
                    .onFailure { err ->
                        if (err is CancellationException) throw err
                        if (firstError == null) firstError = err
                    }
            }
            _uiState.update { current ->
                val draft = current.briefDraft
                val updatedDraft = if (draft != null && uploadedAssets.isNotEmpty()) {
                    val remaining = (InspirationBriefBuilder.MAX_BRIEF_ASSETS - draft.referenceIds.size)
                        .coerceAtLeast(0)
                    val toAttach = uploadedAssets
                        .map { it.id }
                        .filterNot { it in draft.referenceIds }
                        .take(remaining)
                    draft.copy(referenceIds = draft.referenceIds + toAttach)
                } else {
                    draft
                }
                current.copy(
                    briefDraft = updatedDraft,
                    isUploadingAsset = false,
                    briefAssetError = firstError?.let { extractErrorMessage(it, "上传参考图失败") },
                    bannerMessage = if (uploadedAssets.isNotEmpty()) {
                        "已上传并关联 ${uploadedAssets.size} 张参考图"
                    } else {
                        current.bannerMessage
                    },
                )
            }
        }
    }

    fun submitBriefToDirector(
        onSendBriefToDirector: (briefText: String, assets: List<LibraryAsset>) -> Unit,
    ) {
        val state = _uiState.value
        val idea = state.selectedIdeaForBrief ?: return
        val draft = state.briefDraft ?: return
        val selectedAssets = state.selectedBriefAssets
        val briefText = InspirationBriefBuilder.buildDirectorBriefPrompt(
            idea = idea,
            customDirection = draft.direction,
            characters = draft.characters,
            extraNotes = draft.notes,
            selectedAssets = selectedAssets,
            assetRoleAnnotations = state.assetRoleAnnotations,
            insights = state.selectedReport?.report?.insights.orEmpty(),
            sourceUrl = state.selectedReport?.sourceUrl.orEmpty(),
        )
        onSendBriefToDirector(briefText, selectedAssets)
        _uiState.update {
            it.copy(
                briefDraft = null,
                selectedIdeaForBrief = null,
                assetRoleAnnotations = emptyMap(),
                briefAssetError = null,
                bannerMessage = "制作简报已发送给 AI 导演",
            )
        }
    }

    fun dismissBanner() {
        _uiState.update { it.copy(bannerMessage = null) }
    }

    private fun ensurePollingIfNeeded() {
        if (!_uiState.value.hasPendingReports) return
        if (pollingJob?.isActive == true) return
        pollingJob = viewModelScope.launch {
            while (_uiState.value.hasPendingReports) {
                delay(POLL_INTERVAL_MS)
                if (!_uiState.value.hasPendingReports) break
                val selectedId = _uiState.value.selectedReport?.id
                val listResult = inspirationRepository.listReports()
                val detailResult = selectedId?.let { inspirationRepository.getReport(it) }
                listResult.onSuccess { list ->
                    _uiState.update { current ->
                        val updatedDetail = detailResult?.getOrNull()
                        val mergedList = if (updatedDetail != null) {
                            list.map { if (it.id == updatedDetail.id) updatedDetail else it }
                        } else {
                            list
                        }
                        current.copy(
                            reports = mergedList,
                            selectedReport = updatedDetail ?: current.selectedReport?.let { existing ->
                                mergedList.find { it.id == existing.id } ?: existing
                            },
                        )
                    }
                }
            }
        }
    }

    private fun extractErrorMessage(
        error: Throwable,
        fallback: String,
    ): String = (error as? ApiException)?.error?.message?.takeIf { it.isNotBlank() }
        ?: error.message?.takeIf { it.isNotBlank() }
        ?: fallback

    companion object {
        private const val POLL_INTERVAL_MS = 4_000L
        private const val DEFAULT_MAX_VIDEO_SECONDS = 120
        private const val DEFAULT_MAX_VIDEO_BYTES = 104_857_600L

        fun factory(
            inspirationRepository: InspirationRepository,
            uploadRepository: UploadRepository,
            assetsRepository: AssetsRepository,
            serverConfigStore: ServerConfigStore,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                if (modelClass.isAssignableFrom(InspirationViewModel::class.java)) {
                    return InspirationViewModel(
                        inspirationRepository = inspirationRepository,
                        uploadRepository = uploadRepository,
                        assetsRepository = assetsRepository,
                        serverConfigStore = serverConfigStore,
                    ) as T
                }
                throw IllegalArgumentException("Unknown ViewModel class: ${modelClass.name}")
            }
        }
    }
}

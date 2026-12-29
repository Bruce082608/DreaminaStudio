package xyz.dreaminastudio.feature.create

import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.model.AgentCreatePayload
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.CreationContractState
import xyz.dreaminastudio.core.model.CreationDraft
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.MediaKind
import xyz.dreaminastudio.core.model.OutputFolder
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.SessionState
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import xyz.dreaminastudio.core.network.ApiException
import xyz.dreaminastudio.core.network.AuthRepository
import xyz.dreaminastudio.core.network.CreationContractRepository
import xyz.dreaminastudio.core.network.RunsRepository
import xyz.dreaminastudio.core.network.ServerConfigStore
import xyz.dreaminastudio.core.network.UploadRepository
import xyz.dreaminastudio.core.network.UploadState
import java.util.Locale
import java.util.UUID

data class CreateUiState(
    val mediaKind: MediaKind = MediaKind.VIDEO,
    val draft: CreationDraft = CreationDraft(),
    val contractState: CreationContractState,
    val isAdmin: Boolean = false,
    val creditBalance: Int = 0,
    val folders: List<OutputFolder> = emptyList(),
    val unfiledKey: String = "folder:unfiled",
    val imageRefs: List<UploadedReferenceItem> = emptyList(),
    val videoRefs: List<UploadedReferenceItem> = emptyList(),
    val audioRefs: List<UploadedReferenceItem> = emptyList(),
    val frameFirstKey: String? = null,
    val frameLastKey: String? = null,
    val estimatedCredits: Int? = null,
    val revisedQuote: AgentCreatePayload? = null,
    val creditYuanText: String? = null,
    val validationError: String = "",
    val isSubmitting: Boolean = false,
    val submitError: String? = null,
    val successRunId: String? = null,
    val bannerMessage: String? = null,
    val isLoadingFolders: Boolean = false,
    val isCreatingFolder: Boolean = false,
    val folderError: String? = null,
) {
    val firstFrameRef: UploadedReferenceItem?
        get() = frameFirstKey?.let { key -> imageRefs.firstOrNull { it.localKey == key } }

    val lastFrameRef: UploadedReferenceItem?
        get() = frameLastKey?.let { key -> imageRefs.firstOrNull { it.localKey == key } }

    val selectedFolderLabel: String
        get() {
            if (draft.folderKey.isBlank() || draft.folderKey == unfiledKey) return "未归档"
            return folders.firstOrNull { it.key == draft.folderKey }?.name ?: "未归档"
        }

    val isUploadingAny: Boolean
        get() = (imageRefs + videoRefs + audioRefs).any { it.isUploading }

    val canSubmit: Boolean
        get() = !isSubmitting && !isUploadingAny && validationError.isEmpty()
}

class CreateViewModel(
    private val contractRepository: CreationContractRepository,
    private val runsRepository: RunsRepository,
    private val uploadRepository: UploadRepository,
    private val authRepository: AuthRepository,
    private val serverConfigStore: ServerConfigStore,
) : ViewModel() {

    private val _uiState = MutableStateFlow(
        CreateDraftReducer.reconcile(
            CreateUiState(
                contractState = contractRepository.state.value,
                isAdmin = (authRepository.session.value as? SessionState.Authenticated)?.user?.isAdmin == true,
                creditBalance = (authRepository.session.value as? SessionState.Authenticated)?.user?.creditBalance ?: 0,
            ),
        ),
    )
    val uiState: StateFlow<CreateUiState> = _uiState.asStateFlow()

    val serverConfig: StateFlow<ServerConfig> = serverConfigStore.config

    private val uploadJobs = mutableMapOf<String, Job>()
    private var lastPayloadSignature: AgentCreatePayload? = null
    private var pendingIdempotencyKey: String? = null

    init {
        viewModelScope.launch {
            contractRepository.state.collect { contractState ->
                mutateAndReconcile { it.copy(contractState = contractState) }
            }
        }
        viewModelScope.launch {
            authRepository.session.collect { session ->
                val user = (session as? SessionState.Authenticated)?.user
                mutateAndReconcile {
                    it.copy(
                        isAdmin = user?.isAdmin == true,
                        creditBalance = user?.creditBalance ?: 0,
                    )
                }
                if (user != null) {
                    refreshFolders()
                }
            }
        }
        viewModelScope.launch {
            uploadRepository.getUploadPolicy()
        }
        viewModelScope.launch {
            if (contractRepository.state.value.pricing == null) {
                contractRepository.syncContract()
            }
        }
    }

    fun selectMediaKind(kind: MediaKind) {
        if (_uiState.value.mediaKind == kind) return
        val nextTask = CreateDraftReducer.tasksForMediaKind(kind).first().raw
        mutateAndReconcile { state ->
            state.copy(
                mediaKind = kind,
                draft = state.draft.copy(
                    taskType = nextTask,
                    model = "",
                    width = null,
                    height = null,
                ),
                submitError = null,
            )
        }
    }

    fun selectTaskType(taskType: String) {
        val parsed = AgentTaskType.fromRaw(taskType) ?: return
        mutateAndReconcile { state ->
            if (state.draft.taskType == taskType && state.mediaKind == parsed.kind) {
                return@mutateAndReconcile state
            }
            state.copy(
                mediaKind = parsed.kind,
                draft = state.draft.copy(
                    taskType = taskType,
                    width = null,
                    height = null,
                ),
                submitError = null,
            )
        }
    }

    fun updatePrompt(prompt: String) {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(prompt = prompt),
                submitError = null,
            )
        }
    }

    fun insertMention(tag: String) {
        val normalized = tag.trim()
        if (normalized.isEmpty()) return
        mutateAndReconcile { state ->
            val current = state.draft.prompt
            val prefix = when {
                current.isEmpty() -> ""
                current.last().isWhitespace() -> ""
                else -> " "
            }
            val nextPrompt = "$current$prefix$normalized "
            state.copy(
                draft = state.draft.copy(prompt = nextPrompt),
                submitError = null,
            )
        }
    }

    fun selectModel(model: String) {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(model = model),
                submitError = null,
            )
        }
    }

    fun selectRatio(ratio: String) {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(
                    ratio = ratio,
                    width = null,
                    height = null,
                ),
                submitError = null,
            )
        }
    }

    fun setCustomSize(width: Int?, height: Int?) {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(
                    ratio = "",
                    width = width,
                    height = height,
                ),
                submitError = null,
            )
        }
    }

    fun clearCustomSize() {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(
                    width = null,
                    height = null,
                ),
                submitError = null,
            )
        }
    }

    fun selectResolution(resolution: String) {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(resolution = resolution),
                submitError = null,
            )
        }
    }

    fun updateDuration(duration: Int) {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(duration = duration),
                submitError = null,
            )
        }
    }

    fun updateGenerateNum(generateNum: Int) {
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(generateNum = generateNum),
                submitError = null,
            )
        }
    }

    fun selectFolder(folderKey: String) {
        mutateAndReconcile { state ->
            val normalized = if (folderKey == state.unfiledKey) "" else folderKey
            state.copy(
                draft = state.draft.copy(folderKey = normalized),
            )
        }
    }

    fun updateTransitionPrompt(segmentIndex: Int, prompt: String) {
        mutateAndReconcile { state ->
            val updated = state.draft.transitionPrompts.toMutableList()
            while (updated.size <= segmentIndex) {
                updated.add("")
            }
            updated[segmentIndex] = prompt
            state.copy(
                draft = state.draft.copy(transitionPrompts = updated),
                submitError = null,
            )
        }
    }

    fun updateTransitionDuration(segmentIndex: Int, duration: Double) {
        mutateAndReconcile { state ->
            val contract = state.contractState.contract
            val minSeg = contract.multiframeSegmentDurationRange.getOrElse(0) { 1.0 }
            val maxSeg = contract.multiframeSegmentDurationRange.getOrElse(1) { 8.0 }
            val clamped = duration.coerceIn(minSeg, maxSeg)
            val updated = state.draft.transitionDurations.toMutableList()
            while (updated.size <= segmentIndex) {
                updated.add(contract.multiframeDefaultSegmentDuration)
            }
            updated[segmentIndex] = clamped
            state.copy(
                draft = state.draft.copy(transitionDurations = updated),
                submitError = null,
            )
        }
    }

    fun uploadFrameUri(uri: Uri, isFirstFrame: Boolean) {
        val state = _uiState.value
        val metadata = uploadRepository.readMetadata(uri)
        val newKey = "frame_${if (isFirstFrame) "first" else "last"}_${UUID.randomUUID()}"
        val placeholder = UploadedReferenceItem(
            localKey = newKey,
            name = metadata.fileName,
            mediaType = "image",
            localUriString = uri.toString(),
            uploadProgress = 0.02f,
            isUploading = true,
        )

        val oldKeyToCancel = if (isFirstFrame) state.frameFirstKey else state.frameLastKey
        oldKeyToCancel?.let { cancelUploadJob(it) }

        mutateAndReconcile { current ->
            val remainingImages = current.imageRefs.filterNot { it.localKey == oldKeyToCancel }
            val nextFirstKey = if (isFirstFrame) newKey else current.frameFirstKey
            val nextLastKey = if (!isFirstFrame) newKey else current.frameLastKey
            current.copy(
                imageRefs = remainingImages + placeholder,
                frameFirstKey = nextFirstKey,
                frameLastKey = nextLastKey,
                submitError = null,
            )
        }

        launchUpload(localKey = newKey, expectedKind = "image", uri = uri)
    }

    fun uploadUris(uris: List<Uri>, expectedKind: String? = null) {
        if (uris.isEmpty()) return

        val snapshot = _uiState.value
        val contract = snapshot.contractState.contract
        val taskType = snapshot.draft.taskType
        val effectiveModel = snapshot.draft.model.ifEmpty { contract.defaultTaskModels[taskType].orEmpty() }
        val limits = CreationEngine.getReferenceLimits(contract, taskType, effectiveModel)

        if (taskType == AgentTaskType.FRAMES2VIDEO.raw) {
            val firstEmpty = snapshot.firstFrameRef == null
            uris.forEachIndexed { idx, uri ->
                when {
                    idx == 0 && firstEmpty -> uploadFrameUri(uri, isFirstFrame = true)
                    idx == 0 && !firstEmpty -> uploadFrameUri(uri, isFirstFrame = false)
                    idx == 1 -> uploadFrameUri(uri, isFirstFrame = false)
                }
            }
            return
        }

        val itemsToQueue = mutableListOf<Pair<Uri, UploadedReferenceItem>>()
        var currentImages = snapshot.imageRefs.size
        var currentVideos = snapshot.videoRefs.size
        var currentAudios = snapshot.audioRefs.size
        var skippedForLimit = false

        for (uri in uris) {
            val metadata = uploadRepository.readMetadata(uri)
            val resolvedKind = resolveMediaKind(expectedKind, metadata.mimeType)
            val currentTotal = currentImages + currentVideos + currentAudios

            val canAdd = when {
                limits.totalMax > 0 && currentTotal >= limits.totalMax &&
                    taskType == AgentTaskType.MULTIMODAL2VIDEO.raw -> false
                resolvedKind == "image" -> {
                    if (limits.imageMax == 1 && currentImages >= 1) {
                        // Replace single-slot reference (image2video / image_upscale).
                        true
                    } else {
                        currentImages < limits.imageMax
                    }
                }
                resolvedKind == "video" -> currentVideos < limits.videoMax
                resolvedKind == "audio" -> currentAudios < limits.audioMax
                else -> false
            }

            if (!canAdd) {
                skippedForLimit = true
                continue
            }

            val localKey = "${resolvedKind}_${UUID.randomUUID()}"
            val placeholder = UploadedReferenceItem(
                localKey = localKey,
                name = metadata.fileName,
                mediaType = resolvedKind,
                localUriString = uri.toString(),
                uploadProgress = 0.02f,
                isUploading = true,
            )
            itemsToQueue.add(uri to placeholder)
            when (resolvedKind) {
                "image" -> if (limits.imageMax == 1) currentImages = 1 else currentImages += 1
                "video" -> currentVideos += 1
                "audio" -> currentAudios += 1
            }
        }

        if (itemsToQueue.isEmpty()) {
            if (skippedForLimit) {
                _uiState.update { it.copy(submitError = "已达到当前任务的参考素材数量上限") }
            }
            return
        }

        mutateAndReconcile { current ->
            var nextImages = current.imageRefs
            var nextVideos = current.videoRefs
            var nextAudios = current.audioRefs

            itemsToQueue.forEach { (_, item) ->
                when (item.mediaType) {
                    "image" -> {
                        if (limits.imageMax == 1) {
                            nextImages.forEach { cancelUploadJob(it.localKey) }
                            nextImages = listOf(item)
                        } else {
                            nextImages = nextImages + item
                        }
                    }
                    "video" -> nextVideos = nextVideos + item
                    "audio" -> nextAudios = nextAudios + item
                }
            }

            current.copy(
                imageRefs = nextImages,
                videoRefs = nextVideos,
                audioRefs = nextAudios,
                submitError = if (skippedForLimit) "部分素材超过数量上限，已自动忽略" else null,
            )
        }

        itemsToQueue.forEach { (uri, item) ->
            launchUpload(localKey = item.localKey, expectedKind = item.mediaType, uri = uri)
        }
    }

    fun retryUpload(kind: String, localKey: String) {
        val state = _uiState.value
        val list = when (kind) {
            "video" -> state.videoRefs
            "audio" -> state.audioRefs
            else -> state.imageRefs
        }
        val item = list.firstOrNull { it.localKey == localKey } ?: return
        val uriString = item.localUriString ?: return
        val uri = runCatching { Uri.parse(uriString) }.getOrNull() ?: return

        updateReferenceItem(kind, localKey) {
            it.copy(
                isUploading = true,
                uploadProgress = 0.02f,
                error = null,
            )
        }
        launchUpload(localKey = localKey, expectedKind = kind, uri = uri)
    }

    fun swapFrames() {
        mutateAndReconcile { state ->
            if (state.draft.taskType != AgentTaskType.FRAMES2VIDEO.raw) {
                return@mutateAndReconcile state
            }
            state.copy(
                frameFirstKey = state.frameLastKey,
                frameLastKey = state.frameFirstKey,
                submitError = null,
            )
        }
    }

    fun moveMultiframeImage(fromIndex: Int, toIndex: Int) {
        mutateAndReconcile { state ->
            val list = state.imageRefs
            if (fromIndex !in list.indices || toIndex !in list.indices || fromIndex == toIndex) {
                return@mutateAndReconcile state
            }
            val mutable = list.toMutableList()
            val moved = mutable.removeAt(fromIndex)
            mutable.add(toIndex, moved)
            state.copy(
                imageRefs = mutable,
                submitError = null,
            )
        }
    }

    fun removeReference(kind: String, localKey: String) {
        cancelUploadJob(localKey)
        mutateAndReconcile { state ->
            when (kind) {
                "video" -> state.copy(
                    videoRefs = state.videoRefs.filterNot { it.localKey == localKey },
                    submitError = null,
                )
                "audio" -> state.copy(
                    audioRefs = state.audioRefs.filterNot { it.localKey == localKey },
                    submitError = null,
                )
                else -> state.copy(
                    imageRefs = state.imageRefs.filterNot { it.localKey == localKey },
                    frameFirstKey = if (state.frameFirstKey == localKey) null else state.frameFirstKey,
                    frameLastKey = if (state.frameLastKey == localKey) null else state.frameLastKey,
                    submitError = null,
                )
            }
        }
    }

    fun applyRemixFromRun(run: AgentRun) {
        cancelAllUploads()
        _uiState.update { current ->
            CreateDraftReducer.applyRemix(current, run)
        }
    }

    fun applyPromptText(prompt: String) {
        val normalized = prompt.trim()
        mutateAndReconcile { state ->
            state.copy(
                draft = state.draft.copy(prompt = normalized),
                submitError = null,
                successRunId = null,
                bannerMessage = if (normalized.isNotEmpty()) "已填入导演提示词" else null,
            )
        }
    }

    fun applyDirectorShot(shot: StudioPlanShot) {
        cancelAllUploads()
        _uiState.update { current ->
            CreateDraftReducer.applyDirectorShot(current, shot)
        }
    }

    fun attachLibraryAsset(asset: LibraryAsset) {
        val current = _uiState.value
        val needsTaskSwitch = current.draft.taskType == AgentTaskType.TEXT2VIDEO.raw ||
            current.draft.taskType == AgentTaskType.TEXT2IMAGE.raw
        val baseState = if (needsTaskSwitch) {
            val nextTask = if (current.mediaKind == MediaKind.IMAGE) {
                AgentTaskType.IMAGE2IMAGE.raw
            } else {
                AgentTaskType.IMAGE2VIDEO.raw
            }
            CreateDraftReducer.reconcile(
                current.copy(
                    draft = current.draft.copy(
                        taskType = nextTask,
                        width = null,
                        height = null,
                    ),
                    submitError = null,
                ),
            )
        } else {
            CreateDraftReducer.reconcile(current)
        }

        val resolvedUrl = serverConfigStore.currentConfig.resolveUrl(
            asset.thumbUrl?.takeIf { it.isNotBlank() } ?: "/agent/uploads/${asset.id}",
        )
        val item = UploadedReferenceItem(
            localKey = "lib-${asset.id}",
            id = asset.id,
            name = asset.name.ifBlank { "资产" },
            mediaType = asset.mediaType.ifBlank { "image" },
            localUriString = resolvedUrl,
            uploadProgress = 1f,
            isUploading = false,
        )

        val contract = baseState.contractState.contract
        val taskType = baseState.draft.taskType
        val effectiveModel = baseState.draft.model.ifEmpty { contract.defaultTaskModels[taskType].orEmpty() }
        val limits = CreationEngine.getReferenceLimits(contract, taskType, effectiveModel)

        val alreadyPresent = baseState.imageRefs.any { it.id == asset.id || it.localKey == item.localKey }
        val currentTotal = baseState.imageRefs.size + baseState.videoRefs.size + baseState.audioRefs.size
        val totalExceeded = limits.totalMax > 0 &&
            taskType == AgentTaskType.MULTIMODAL2VIDEO.raw &&
            currentTotal >= limits.totalMax

        val nextImages: List<UploadedReferenceItem>
        var nextSubmitError: String? = null
        var nextBanner: String? = "已引入资产「${asset.name}」"

        when {
            limits.imageMax == 1 -> {
                baseState.imageRefs.forEach { cancelUploadJob(it.localKey) }
                nextImages = listOf(item)
            }
            alreadyPresent -> {
                nextImages = baseState.imageRefs
            }
            limits.imageMax <= 0 || baseState.imageRefs.size >= limits.imageMax || totalExceeded -> {
                nextImages = baseState.imageRefs
                nextSubmitError = "已达到当前任务的参考素材数量上限"
                nextBanner = null
            }
            else -> {
                nextImages = baseState.imageRefs + item
            }
        }

        _uiState.value = CreateDraftReducer.reconcile(
            baseState.copy(
                imageRefs = nextImages,
                submitError = nextSubmitError,
                successRunId = null,
                bannerMessage = nextBanner,
            ),
        )
    }

    fun submit() {
        val current = _uiState.value
        if (current.isSubmitting) return

        val reconciled = CreateDraftReducer.reconcile(current)
        if (reconciled.validationError.isNotEmpty()) {
            _uiState.value = reconciled.copy(submitError = reconciled.validationError)
            return
        }

        val payload = CreateDraftReducer.buildPayload(reconciled)
        // A price change after a lost response must still recover the original run.
        val signature = payload.copy(maxCreditCost = 0)
        if (lastPayloadSignature != signature || pendingIdempotencyKey == null) {
            lastPayloadSignature = signature
            pendingIdempotencyKey = UUID.randomUUID().toString()
        }
        val idempotencyKey = pendingIdempotencyKey

        _uiState.value = reconciled.copy(
            isSubmitting = true,
            submitError = null,
            successRunId = null,
        )

        viewModelScope.launch {
            runsRepository.createRun(payload, idempotencyKey = idempotencyKey).fold(
                onSuccess = { createdRun ->
                    lastPayloadSignature = null
                    pendingIdempotencyKey = null
                    _uiState.update { state ->
                        CreateDraftReducer.reconcile(state.copy(
                            isSubmitting = false,
                            submitError = null,
                            successRunId = createdRun.id,
                            revisedQuote = null,
                        ))
                    }
                    // Refresh user balance silently in background.
                    launch { authRepository.refreshSession() }
                },
                onFailure = { error ->
                    val message = (error as? ApiException)?.error?.message
                        ?: error.message
                        ?: "提交生成失败，请稍后重试"
                    _uiState.update { state ->
                        val failed = state.copy(isSubmitting = false, submitError = message)
                        val credits = (error as? ApiException)?.error?.requiredCredits
                        if (credits == null) failed else CreateDraftReducer.reconcile(
                            failed.copy(revisedQuote = payload.copy(maxCreditCost = credits)),
                        )
                    }
                },
            )
        }
    }

    fun dismissSuccessBanner() {
        _uiState.update { it.copy(successRunId = null) }
    }

    fun dismissBanner() {
        _uiState.update { it.copy(bannerMessage = null) }
    }

    fun dismissSubmitError() {
        _uiState.update { it.copy(submitError = null) }
    }

    fun refreshFolders() {
        if (_uiState.value.isLoadingFolders) return
        _uiState.update { it.copy(isLoadingFolders = true, folderError = null) }
        viewModelScope.launch {
            runsRepository.listFolders().fold(
                onSuccess = { response ->
                    _uiState.update { state ->
                        state.copy(
                            folders = response.folders,
                            unfiledKey = response.unfiledKey.ifBlank { "folder:unfiled" },
                            isLoadingFolders = false,
                            folderError = null,
                        )
                    }
                },
                onFailure = { error ->
                    val message = (error as? ApiException)?.error?.message
                        ?: error.message
                        ?: "获取文件夹列表失败"
                    _uiState.update { state ->
                        state.copy(
                            isLoadingFolders = false,
                            folderError = message,
                        )
                    }
                },
            )
        }
    }

    fun createFolder(name: String) {
        val trimmed = name.trim()
        if (trimmed.isEmpty()) {
            _uiState.update { it.copy(folderError = "请输入文件夹名称") }
            return
        }
        if (_uiState.value.isCreatingFolder) return
        _uiState.update { it.copy(isCreatingFolder = true, folderError = null) }
        viewModelScope.launch {
            runsRepository.createFolder(trimmed).fold(
                onSuccess = { created ->
                    _uiState.update { state ->
                        val nextFolders = (listOf(created) + state.folders.filterNot { it.key == created.key })
                        val nextState = state.copy(
                            folders = nextFolders,
                            draft = state.draft.copy(folderKey = created.key),
                            isCreatingFolder = false,
                            folderError = null,
                        )
                        CreateDraftReducer.reconcile(nextState)
                    }
                },
                onFailure = { error ->
                    val message = (error as? ApiException)?.error?.message
                        ?: error.message
                        ?: "创建文件夹失败"
                    _uiState.update { state ->
                        state.copy(
                            isCreatingFolder = false,
                            folderError = message,
                        )
                    }
                },
            )
        }
    }

    fun syncContract() {
        viewModelScope.launch {
            contractRepository.syncContract()
        }
    }

    private fun launchUpload(localKey: String, expectedKind: String, uri: Uri) {
        cancelUploadJob(localKey)
        uploadJobs[localKey] = viewModelScope.launch {
            uploadRepository.uploadReferenceFlow(uri, idempotencyKey = localKey).collect { uploadState ->
                when (uploadState) {
                    is UploadState.Progress -> {
                        updateReferenceItem(expectedKind, localKey) { item ->
                            item.copy(
                                isUploading = true,
                                uploadProgress = uploadState.fraction.coerceIn(0.02f, 0.99f),
                                error = null,
                            )
                        }
                    }
                    is UploadState.Success -> {
                        val response = uploadState.response
                        val actualKind = response.mediaType.ifBlank { expectedKind }
                        updateReferenceItem(expectedKind, localKey) { item ->
                            item.copy(
                                id = response.id,
                                name = response.name.ifBlank { item.name },
                                mediaType = actualKind,
                                durationSeconds = response.durationSeconds,
                                uploadProgress = 1f,
                                isUploading = false,
                                error = null,
                            )
                        }
                        uploadJobs.remove(localKey)
                    }
                    is UploadState.Error -> {
                        updateReferenceItem(expectedKind, localKey) { item ->
                            item.copy(
                                isUploading = false,
                                error = uploadState.message,
                            )
                        }
                        uploadJobs.remove(localKey)
                    }
                }
            }
        }
    }

    private fun updateReferenceItem(
        kind: String,
        localKey: String,
        transform: (UploadedReferenceItem) -> UploadedReferenceItem,
    ) {
        mutateAndReconcile { state ->
            when (kind) {
                "video" -> state.copy(
                    videoRefs = state.videoRefs.map { if (it.localKey == localKey) transform(it) else it },
                )
                "audio" -> state.copy(
                    audioRefs = state.audioRefs.map { if (it.localKey == localKey) transform(it) else it },
                )
                else -> state.copy(
                    imageRefs = state.imageRefs.map { if (it.localKey == localKey) transform(it) else it },
                )
            }
        }
    }

    private fun mutateAndReconcile(transform: (CreateUiState) -> CreateUiState) {
        _uiState.update { current ->
            CreateDraftReducer.reconcile(transform(current))
        }
    }

    private fun resolveMediaKind(expectedKind: String?, mimeType: String?): String {
        if (expectedKind == "image" || expectedKind == "video" || expectedKind == "audio") {
            return expectedKind
        }
        val mime = mimeType?.lowercase(Locale.US).orEmpty()
        return when {
            mime.startsWith("video/") -> "video"
            mime.startsWith("audio/") -> "audio"
            else -> "image"
        }
    }

    private fun cancelUploadJob(localKey: String) {
        uploadJobs.remove(localKey)?.cancel()
    }

    private fun cancelAllUploads() {
        uploadJobs.values.forEach { it.cancel() }
        uploadJobs.clear()
    }

    override fun onCleared() {
        cancelAllUploads()
        super.onCleared()
    }

    companion object {
        fun factory(
            contractRepository: CreationContractRepository,
            runsRepository: RunsRepository,
            uploadRepository: UploadRepository,
            authRepository: AuthRepository,
            serverConfigStore: ServerConfigStore,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                if (modelClass.isAssignableFrom(CreateViewModel::class.java)) {
                    return CreateViewModel(
                        contractRepository = contractRepository,
                        runsRepository = runsRepository,
                        uploadRepository = uploadRepository,
                        authRepository = authRepository,
                        serverConfigStore = serverConfigStore,
                    ) as T
                }
                throw IllegalArgumentException("Unknown ViewModel class: ${modelClass.name}")
            }
        }
    }
}

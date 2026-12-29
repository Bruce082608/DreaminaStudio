package xyz.dreaminastudio.feature.create

import xyz.dreaminastudio.core.model.AgentCreatePayload
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationDraft
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.GenerationPricingResponse
import xyz.dreaminastudio.core.model.MediaKind
import xyz.dreaminastudio.core.model.ModelAvailabilityResponse
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import java.util.Locale
import java.util.UUID
import kotlin.math.roundToInt

/**
 * Pure state-reconciliation, validation, pricing, remix, and payload-building logic
 * for the Native Creation Studio.
 */
object CreateDraftReducer {

    val VIDEO_TASKS: List<AgentTaskType> = listOf(
        AgentTaskType.TEXT2VIDEO,
        AgentTaskType.IMAGE2VIDEO,
        AgentTaskType.MULTIMODAL2VIDEO,
        AgentTaskType.FRAMES2VIDEO,
        AgentTaskType.MULTIFRAME2VIDEO,
    )

    val IMAGE_TASKS: List<AgentTaskType> = listOf(
        AgentTaskType.TEXT2IMAGE,
        AgentTaskType.IMAGE2IMAGE,
        AgentTaskType.IMAGE_UPSCALE,
    )

    fun tasksForMediaKind(mediaKind: MediaKind): List<AgentTaskType> = when (mediaKind) {
        MediaKind.VIDEO -> VIDEO_TASKS
        MediaKind.IMAGE -> IMAGE_TASKS
    }

    fun taskShortDescription(taskType: String): String = when (taskType) {
        AgentTaskType.TEXT2VIDEO.raw -> "文字描述生成动态视频"
        AgentTaskType.IMAGE2VIDEO.raw -> "单图驱动镜头与动态演绎"
        AgentTaskType.MULTIMODAL2VIDEO.raw -> "图片、视频、音频 @ 引用融合"
        AgentTaskType.FRAMES2VIDEO.raw -> "锁定首帧与尾帧精准过渡"
        AgentTaskType.MULTIFRAME2VIDEO.raw -> "2-20 张关键帧串联叙事"
        AgentTaskType.TEXT2IMAGE.raw -> "文字直出高清质感图像"
        AgentTaskType.IMAGE2IMAGE.raw -> "多图风格融合与重绘参考"
        AgentTaskType.IMAGE_UPSCALE.raw -> "无损超分放大至 2K / 4K / 8K"
        else -> ""
    }

    fun reconcile(state: CreateUiState): CreateUiState {
        val contract = state.contractState.contract
        val availability = state.contractState.availability
        val pricing = state.contractState.pricing

        val allowedTasks = tasksForMediaKind(state.mediaKind)
        val taskType = if (allowedTasks.any { it.raw == state.draft.taskType }) {
            state.draft.taskType
        } else {
            allowedTasks.first().raw
        }

        val resolvedModel = resolveModel(
            contract = contract,
            taskType = taskType,
            currentModel = state.draft.model,
            availability = availability,
            isAdmin = state.isAdmin,
        )

        val effectiveModel = resolvedModel.ifEmpty {
            contract.defaultTaskModels[taskType].orEmpty()
        }

        val customSizeAllowed = taskType in setOf(
            AgentTaskType.TEXT2IMAGE.raw,
            AgentTaskType.IMAGE2IMAGE.raw,
        ) && !CreationEngine.isNovelModel(contract, effectiveModel)

        val hasCustomSize = customSizeAllowed &&
            (state.draft.width != null || state.draft.height != null)

        val allowedRatios = CreationEngine.getTaskRatios(contract, taskType, effectiveModel)
        val resolvedWidth: Int?
        val resolvedHeight: Int?
        val resolvedRatio: String
        if (hasCustomSize) {
            resolvedWidth = state.draft.width
            resolvedHeight = state.draft.height
            resolvedRatio = ""
        } else {
            resolvedWidth = null
            resolvedHeight = null
            resolvedRatio = when {
                allowedRatios.isEmpty() -> ""
                state.draft.ratio in allowedRatios -> state.draft.ratio
                state.mediaKind == MediaKind.VIDEO && "16:9" in allowedRatios -> "16:9"
                state.mediaKind == MediaKind.IMAGE && "1:1" in allowedRatios -> "1:1"
                else -> allowedRatios.first()
            }
        }

        val allowedResolutions = CreationEngine.getTaskResolutions(contract, taskType, effectiveModel)
        val resolvedResolution = when {
            allowedResolutions.isEmpty() -> ""
            state.draft.resolution in allowedResolutions -> state.draft.resolution
            state.mediaKind == MediaKind.VIDEO && "720p" in allowedResolutions -> "720p"
            state.mediaKind == MediaKind.IMAGE && "2k" in allowedResolutions -> "2k"
            else -> allowedResolutions.first()
        }

        val durationRange = CreationEngine.getTaskDurationRange(contract, taskType, effectiveModel)
        val resolvedDuration = if (durationRange != null) {
            (state.draft.duration ?: 5).coerceIn(durationRange.first, durationRange.last)
        } else {
            null
        }

        val resolvedGenerateNum = if (taskType in setOf(
                AgentTaskType.TEXT2IMAGE.raw,
                AgentTaskType.IMAGE2IMAGE.raw,
            )
        ) {
            val range = CreationEngine.getGenerateNumRange(contract, effectiveModel)
            state.draft.generateNum.coerceIn(range.first, range.last)
        } else {
            1
        }

        val limits = CreationEngine.getReferenceLimits(contract, taskType, effectiveModel)
        val rawTrimmedImages = if (limits.imageMax <= 0) {
            emptyList()
        } else {
            state.imageRefs.take(limits.imageMax)
        }
        val trimmedVideos = if (limits.videoMax <= 0) {
            emptyList()
        } else {
            state.videoRefs.take(limits.videoMax)
        }
        val trimmedAudios = if (limits.audioMax <= 0) {
            emptyList()
        } else {
            state.audioRefs.take(limits.audioMax)
        }

        val (finalImages, firstKey, lastKey) = if (taskType == AgentTaskType.FRAMES2VIDEO.raw) {
            reconcileFramesSlots(
                images = rawTrimmedImages,
                firstKey = state.frameFirstKey,
                lastKey = state.frameLastKey,
            )
        } else if (taskType == AgentTaskType.MULTIMODAL2VIDEO.raw) {
            Triple(assignImageRoles(rawTrimmedImages), null, null)
        } else {
            Triple(rawTrimmedImages, null, null)
        }

        val (transitionPrompts, transitionDurations) = if (taskType == AgentTaskType.MULTIFRAME2VIDEO.raw) {
            reconcileMultiframeTransitions(
                contract = contract,
                imageCount = finalImages.size,
                existingPrompts = state.draft.transitionPrompts,
                existingDurations = state.draft.transitionDurations,
            )
        } else {
            emptyList<String>() to emptyList<Double>()
        }

        val videoDurations = trimmedVideos.mapNotNull { item ->
            item.durationSeconds?.takeIf { it > 0.0 }
        }

        val reconciledDraft = state.draft.copy(
            taskType = taskType,
            model = resolvedModel,
            ratio = resolvedRatio,
            resolution = resolvedResolution,
            duration = resolvedDuration,
            generateNum = resolvedGenerateNum,
            width = resolvedWidth,
            height = resolvedHeight,
            imageCount = finalImages.size,
            videoCount = trimmedVideos.size,
            audioCount = trimmedAudios.size,
            referenceVideoDurations = videoDurations,
            transitionPrompts = transitionPrompts,
            transitionDurations = transitionDurations,
        )

        val estimatedCredits = CreationEngine.calculateTaskCreditCost(
            contract = contract,
            draft = reconciledDraft,
            pricing = pricing,
        )
        val creditYuanText = formatCreditYuanText(estimatedCredits, pricing)

        val validationError = validate(
            contract = contract,
            availability = availability,
            draft = reconciledDraft,
            imageRefs = finalImages,
            videoRefs = trimmedVideos,
            audioRefs = trimmedAudios,
        )

        val reconciled = state.copy(
            draft = reconciledDraft,
            imageRefs = finalImages,
            videoRefs = trimmedVideos,
            audioRefs = trimmedAudios,
            frameFirstKey = firstKey,
            frameLastKey = lastKey,
            estimatedCredits = estimatedCredits,
            creditYuanText = creditYuanText,
            validationError = validationError,
        )
        // Only the exact submitted draft may display and confirm a revised server quote.
        val quote = state.revisedQuote ?: return reconciled
        if (buildPayload(reconciled).copy(maxCreditCost = quote.maxCreditCost) != quote) {
            return reconciled.copy(revisedQuote = null)
        }
        return reconciled.copy(
            estimatedCredits = quote.maxCreditCost,
            creditYuanText = formatCreditYuanText(quote.maxCreditCost, pricing),
        )
    }

    fun resolveModel(
        contract: CreationContract,
        taskType: String,
        currentModel: String,
        availability: ModelAvailabilityResponse?,
        isAdmin: Boolean,
    ): String {
        val visibleModels = CreationEngine.getTaskModels(contract, taskType)
            .filter { CreationEngine.isModelVisibleTo(contract, it, isAdmin) }
        if (visibleModels.isEmpty()) return ""

        if (currentModel.isNotEmpty() && currentModel in visibleModels) {
            return currentModel
        }

        val defaultModel = CreationEngine.getDefaultTaskModel(contract, taskType, availability)
        if (defaultModel.isNotEmpty() && defaultModel in visibleModels) {
            return defaultModel
        }

        val firstAvailable = visibleModels.firstOrNull {
            CreationEngine.isModelAvailable(taskType, it, availability)
        }
        return firstAvailable ?: visibleModels.first()
    }

    // A failed first upload can be removed without turning the existing @图2 into @图1.
    // Reserve all imported labels before assigning any positional defaults.
    private fun assignImageRoles(items: List<UploadedReferenceItem>): List<UploadedReferenceItem> {
        val taken = items.mapTo(mutableSetOf()) { it.imageRole }
        return items.mapIndexed { index, item ->
            if (item.imageRole.isNotBlank()) return@mapIndexed item
            var number = index + 1
            while (!taken.add("图$number")) number++
            item.copy(imageRole = "图$number")
        }
    }

    private fun mentionTargets(state: CreateUiState): Map<String, String> = buildMap {
        for (item in state.imageRefs) {
            if (item.imageRole.isNotBlank()) put(item.imageRole, item.localKey)
        }
        fun aliases(items: List<UploadedReferenceItem>, kind: String, vararg labels: String) {
            items.forEachIndexed { index, item ->
                for (label in labels) putIfAbsent(label + (index + 1), item.localKey)
                put(kind + "_file_" + (index + 1), item.localKey)
            }
        }
        aliases(state.imageRefs, "image", "图", "图片")
        aliases(state.videoRefs, "video", "视频")
        aliases(state.audioRefs, "audio", "音频")
    }

    fun editReferences(state: CreateUiState, next: CreateUiState): CreateUiState {
        val prompt = state.draft.prompt
        if ('@' !in prompt || (state.draft.taskType != AgentTaskType.MULTIMODAL2VIDEO.raw &&
                state.imageRefs.none { it.imageRole.isNotBlank() })) return next
        val before = mentionTargets(state)
        val after = mentionTargets(next)
        val labels = before.keys.sortedByDescending { it.length }
        for (offset in prompt.indices) {
            if (prompt[offset] != '@') continue
            val name = labels.firstOrNull {
                val end = prompt.getOrNull(offset + 1 + it.length)
                prompt.startsWith(it, offset + 1) && (end == null ||
                    end !in 'a'..'z' && end !in 'A'..'Z' && end !in '0'..'9' && end != '_')
            } ?: continue
            if (before[name] != after[name]) {
                return state.copy(submitError = "请先修改提示词中的 @$name，避免引用到其他素材。")
            }
        }
        return next
    }

    private fun reconcileFramesSlots(
        images: List<UploadedReferenceItem>,
        firstKey: String?,
        lastKey: String?,
    ): Triple<List<UploadedReferenceItem>, String?, String?> {
        if (images.isEmpty()) return Triple(emptyList(), null, null)
        val byKey = images.associateBy { it.localKey }

        var resolvedFirst = firstKey?.takeIf { it in byKey }
        var resolvedLast = lastKey?.takeIf { it in byKey && it != resolvedFirst }

        val remaining = images.map { it.localKey }.filter { it != resolvedFirst && it != resolvedLast }
        val iter = remaining.iterator()
        if (resolvedFirst == null && resolvedLast == null && iter.hasNext()) {
            resolvedFirst = iter.next()
            if (iter.hasNext()) {
                resolvedLast = iter.next()
            }
        } else if (resolvedFirst != null && resolvedLast == null && iter.hasNext()) {
            resolvedLast = iter.next()
        } else if (resolvedFirst == null && resolvedLast != null && iter.hasNext()) {
            resolvedFirst = iter.next()
        }

        val ordered = listOfNotNull(
            resolvedFirst?.let { byKey[it] },
            resolvedLast?.let { byKey[it] },
        )
        return Triple(ordered, resolvedFirst, resolvedLast)
    }

    private fun reconcileMultiframeTransitions(
        contract: CreationContract,
        imageCount: Int,
        existingPrompts: List<String>,
        existingDurations: List<Double>,
    ): Pair<List<String>, List<Double>> {
        val segmentCount = (imageCount - 1).coerceAtLeast(0)
        if (segmentCount == 0) {
            return emptyList<String>() to emptyList()
        }
        val minSeg = contract.multiframeSegmentDurationRange.getOrElse(0) { 1.0 }
        val maxSeg = contract.multiframeSegmentDurationRange.getOrElse(1) { 8.0 }
        val defaultSeg = contract.multiframeDefaultSegmentDuration.coerceIn(minSeg, maxSeg)

        if (imageCount == 2) {
            val dur = (existingDurations.firstOrNull() ?: defaultSeg).coerceIn(minSeg, maxSeg)
            return emptyList<String>() to listOf(dur)
        }

        val prompts = List(segmentCount) { index -> existingPrompts.getOrNull(index).orEmpty() }
        val durations = List(segmentCount) { index ->
            (existingDurations.getOrNull(index) ?: defaultSeg).coerceIn(minSeg, maxSeg)
        }
        return prompts to durations
    }

    fun validate(
        contract: CreationContract,
        availability: ModelAvailabilityResponse?,
        draft: CreationDraft,
        imageRefs: List<UploadedReferenceItem>,
        videoRefs: List<UploadedReferenceItem>,
        audioRefs: List<UploadedReferenceItem>,
    ): String {
        val allRefs = imageRefs + videoRefs + audioRefs
        if (allRefs.any { it.isUploading }) {
            return "参考素材上传中，请稍候…"
        }
        allRefs.firstOrNull { !it.error.isNullOrBlank() }?.error?.let { return it }
        if (allRefs.any { it.id.isNullOrBlank() }) {
            return "部分参考素材未上传完成，请重试或移除"
        }
        val effectiveModel = draft.model.ifEmpty { contract.defaultTaskModels[draft.taskType].orEmpty() }
        if (!CreationEngine.isModelAvailable(draft.taskType, effectiveModel, availability)) {
            return "当前所选模型暂不可用，请切换其他模型"
        }
        return CreationEngine.validateGenerationDraft(contract, draft)
    }

    fun formatCreditYuanText(
        credits: Int?,
        pricing: GenerationPricingResponse?,
    ): String? {
        if (credits == null || credits <= 0) return null
        val hint = CreationEngine.creditYuanHint(pricing) ?: return null
        val yuan = credits * hint
        return String.format(Locale.US, "≈ ¥%.2f", yuan)
    }

    fun buildPayload(state: CreateUiState): AgentCreatePayload {
        val contract = state.contractState.contract
        val draft = state.draft
        val taskType = draft.taskType
        val effectiveModel = draft.model.ifEmpty { contract.defaultTaskModels[taskType].orEmpty() }
        val durationRange = CreationEngine.getTaskDurationRange(contract, taskType, effectiveModel)
        val isMultimodal = taskType == AgentTaskType.MULTIMODAL2VIDEO.raw
        val isMultiframe = taskType == AgentTaskType.MULTIFRAME2VIDEO.raw
        val usePerSegmentPrompts = isMultiframe && state.imageRefs.size >= 3

        val readyImages = state.imageRefs.filter { !it.id.isNullOrBlank() && it.error.isNullOrBlank() }
        val readyVideos = state.videoRefs.filter { !it.id.isNullOrBlank() && it.error.isNullOrBlank() }
        val readyAudios = state.audioRefs.filter { !it.id.isNullOrBlank() && it.error.isNullOrBlank() }

        val customSizeAllowed = taskType in setOf(
            AgentTaskType.TEXT2IMAGE.raw,
            AgentTaskType.IMAGE2IMAGE.raw,
        ) && !CreationEngine.isNovelModel(contract, effectiveModel)
        val hasCustomSize = customSizeAllowed && draft.width != null && draft.height != null

        val resolvedDuration = when {
            durationRange != null -> draft.duration ?: 5
            isMultiframe && draft.transitionDurations.isNotEmpty() ->
                draft.transitionDurations.sum().roundToInt().coerceAtLeast(2)
            else -> 5
        }

        val resolvedFolderKey = if (draft.folderKey == state.unfiledKey) "" else draft.folderKey

        return AgentCreatePayload(
            maxCreditCost = state.estimatedCredits ?: 0,
            creationMode = "single",
            taskType = taskType,
            idea = if (taskType == AgentTaskType.IMAGE_UPSCALE.raw || usePerSegmentPrompts) {
                ""
            } else {
                draft.prompt.trim()
            },
            directorStyle = draft.directorStyle,
            duration = resolvedDuration,
            style = draft.style,
            ratio = if (hasCustomSize) "" else draft.ratio,
            jimengModel = draft.model,
            resolution = draft.resolution,
            generateNum = if (taskType in setOf(
                    AgentTaskType.TEXT2IMAGE.raw,
                    AgentTaskType.IMAGE2IMAGE.raw,
                )
            ) {
                draft.generateNum
            } else {
                1
            },
            width = if (hasCustomSize) draft.width else null,
            height = if (hasCustomSize) draft.height else null,
            imageNames = readyImages.map { it.name },
            imageRoles = if (isMultimodal) {
                readyImages.map { it.imageRole }
            } else {
                emptyList()
            },
            imageIds = readyImages.mapNotNull { it.id },
            videoNames = readyVideos.map { it.name },
            videoIds = readyVideos.mapNotNull { it.id },
            audioNames = readyAudios.map { it.name },
            audioIds = readyAudios.mapNotNull { it.id },
            transitionPrompts = if (usePerSegmentPrompts) {
                draft.transitionPrompts.map { it.trim() }
            } else {
                emptyList()
            },
            transitionDurations = if (isMultiframe) {
                draft.transitionDurations
            } else {
                emptyList()
            },
            folderKey = resolvedFolderKey,
        )
    }

    fun applyRemix(state: CreateUiState, run: AgentRun): CreateUiState {
        if (run.summaryOnly) return state.copy(submitError = "任务详情尚未加载，请联网后重试。")
        val parsedTask = AgentTaskType.fromRaw(run.taskType)
        val fallbackKind = MediaKind.fromRaw(run.mediaType)
        val targetKind = parsedTask?.kind ?: fallbackKind
        val targetTaskType = if (parsedTask != null) {
            parsedTask.raw
        } else {
            tasksForMediaKind(targetKind).first().raw
        }

        val hasCustomSize = run.width != null && run.height != null
        val restoredImages = restoreUploadedReferences(
            ids = run.imageIds,
            names = run.imageNames,
            roles = run.imageRoles,
            mediaType = "image",
            keyPrefix = "remix_img",
            fallbackNamePrefix = "参考图",
        )
        val restoredVideos = restoreUploadedReferences(
            ids = run.videoIds,
            names = run.videoNames,
            mediaType = "video",
            keyPrefix = "remix_vid",
            fallbackNamePrefix = "参考视频",
        )
        val restoredAudios = restoreUploadedReferences(
            ids = run.audioIds,
            names = run.audioNames,
            mediaType = "audio",
            keyPrefix = "remix_aud",
            fallbackNamePrefix = "参考音频",
        )

        val nextDraft = state.draft.copy(
            taskType = targetTaskType,
            prompt = run.idea,
            model = run.jimengModel,
            ratio = if (hasCustomSize) "" else run.ratio,
            resolution = run.resolution,
            duration = run.duration.takeIf { it > 0 },
            generateNum = run.generateNum.coerceAtLeast(1),
            width = run.width,
            height = run.height,
            transitionPrompts = run.transitionPrompts,
            transitionDurations = run.transitionDurations,
            folderKey = run.folderKey.orEmpty(),
            style = run.style.ifBlank { state.draft.style },
        )

        val nextState = state.copy(
            mediaKind = targetKind,
            draft = nextDraft,
            imageRefs = restoredImages,
            videoRefs = restoredVideos,
            audioRefs = restoredAudios,
            frameFirstKey = restoredImages.getOrNull(0)?.localKey,
            frameLastKey = restoredImages.getOrNull(1)?.localKey,
            submitError = null,
            successRunId = null,
            bannerMessage = null,
        )
        return reconcile(nextState)
    }

    /**
     * Maps a Director [StudioPlanShot] and its ready references into a reconciled [CreateUiState].
     */
    fun applyDirectorShot(state: CreateUiState, shot: StudioPlanShot): CreateUiState {
        val shotDraft = shot.draft
        val rawTaskType = shotDraft?.taskType?.takeIf { it.isNotBlank() } ?: shot.taskType
        val parsedTask = AgentTaskType.fromRaw(rawTaskType)
        val fallbackKind = MediaKind.fromRaw(shot.mediaType)
        val targetKind = parsedTask?.kind ?: fallbackKind
        val targetTaskType = parsedTask?.raw ?: tasksForMediaKind(targetKind).first().raw

        val imageRefs = mutableListOf<UploadedReferenceItem>()
        val videoRefs = mutableListOf<UploadedReferenceItem>()
        val audioRefs = mutableListOf<UploadedReferenceItem>()

        if (shot.references.isNotEmpty()) {
            shot.references
                .filter { !it.pending && it.id.isNotBlank() }
                .forEachIndexed { idx, ref ->
                    val kind = when (ref.mediaType.trim().lowercase(Locale.US)) {
                        "video" -> "video"
                        "audio" -> "audio"
                        else -> "image"
                    }
                    val fallbackName = when (kind) {
                        "video" -> "参考视频${videoRefs.size + 1}"
                        "audio" -> "参考音频${audioRefs.size + 1}"
                        else -> "参考图${imageRefs.size + 1}"
                    }
                    val item = UploadedReferenceItem(
                        localKey = "director_${kind}_${idx}_${UUID.randomUUID()}",
                        id = ref.id.trim(),
                        imageRole = if (kind == "image") ref.role?.trim().orEmpty().ifBlank {
                            val position = shotDraft?.imageIds?.indexOf(ref.id) ?: -1
                            shotDraft?.imageRoles?.getOrNull(position)?.trim().orEmpty()
                        } else "",
                        name = ref.name.trim().ifEmpty {
                            ref.role?.trim()?.takeIf { it.isNotEmpty() } ?: fallbackName
                        },
                        mediaType = kind,
                        uploadProgress = 1f,
                        isUploading = false,
                    )
                    when (kind) {
                        "video" -> videoRefs.add(item)
                        "audio" -> audioRefs.add(item)
                        else -> imageRefs.add(item)
                    }
                }
        } else if (shotDraft != null) {
            imageRefs.addAll(
                restoreUploadedReferences(
                    ids = shotDraft.imageIds,
                    names = shotDraft.imageNames,
                    roles = shotDraft.imageRoles,
                    mediaType = "image",
                    keyPrefix = "director_img",
                    fallbackNamePrefix = "参考图",
                ),
            )
            videoRefs.addAll(
                restoreUploadedReferences(
                    ids = shotDraft.videoIds,
                    names = shotDraft.videoNames,
                    mediaType = "video",
                    keyPrefix = "director_vid",
                    fallbackNamePrefix = "参考视频",
                ),
            )
            audioRefs.addAll(
                restoreUploadedReferences(
                    ids = shotDraft.audioIds,
                    names = shotDraft.audioNames,
                    mediaType = "audio",
                    keyPrefix = "director_aud",
                    fallbackNamePrefix = "参考音频",
                ),
            )
        }

        val targetPrompt = shotDraft?.idea?.takeIf { it.isNotBlank() } ?: shot.prompt
        val targetModel = shotDraft?.jimengModel?.takeIf { it.isNotBlank() } ?: shot.model
        val targetWidth = shotDraft?.width
        val targetHeight = shotDraft?.height
        val hasCustomSize = targetWidth != null && targetHeight != null
        val targetRatio = if (hasCustomSize) {
            ""
        } else {
            shotDraft?.ratio?.takeIf { it.isNotBlank() } ?: shot.ratio
        }
        val targetResolution = shotDraft?.resolution?.takeIf { it.isNotBlank() } ?: shot.resolution
        val targetDuration = shot.duration?.takeIf { it > 0 } ?: shotDraft?.duration?.takeIf { it > 0 }
        val targetGenerateNum = (shotDraft?.generateNum?.takeIf { it > 0 } ?: shot.generateNum).coerceAtLeast(1)

        val nextDraft = state.draft.copy(
            taskType = targetTaskType,
            prompt = targetPrompt,
            directorStyle = shotDraft?.directorStyle ?: state.draft.directorStyle,
            model = targetModel,
            ratio = targetRatio,
            resolution = targetResolution,
            duration = targetDuration,
            generateNum = targetGenerateNum,
            width = targetWidth,
            height = targetHeight,
            transitionPrompts = shotDraft?.transitionPrompts ?: emptyList(),
            transitionDurations = shotDraft?.transitionDurations ?: emptyList(),
            folderKey = shotDraft?.folderKey.orEmpty(),
            style = shotDraft?.style?.takeIf { it.isNotBlank() } ?: state.draft.style,
        )

        val shotLabel = shot.title.trim().ifEmpty { "镜头 ${shot.index + 1}" }
        val nextState = state.copy(
            mediaKind = targetKind,
            draft = nextDraft,
            imageRefs = imageRefs,
            videoRefs = videoRefs,
            audioRefs = audioRefs,
            frameFirstKey = imageRefs.getOrNull(0)?.localKey,
            frameLastKey = imageRefs.getOrNull(1)?.localKey,
            submitError = null,
            successRunId = null,
            bannerMessage = "已载入分镜「$shotLabel」到创作台",
        )
        return reconcile(nextState)
    }

    private fun restoreUploadedReferences(
        ids: List<String>,
        names: List<String>,
        mediaType: String,
        keyPrefix: String,
        fallbackNamePrefix: String,
        roles: List<String> = emptyList(),
    ): List<UploadedReferenceItem> = ids.mapIndexedNotNull { idx, id ->
        val cleanId = id.trim()
        if (cleanId.isEmpty()) return@mapIndexedNotNull null
        UploadedReferenceItem(
            localKey = "${keyPrefix}_${idx}_${UUID.randomUUID()}",
            id = cleanId,
            imageRole = roles.getOrNull(idx)?.trim().orEmpty(),
            name = names.getOrElse(idx) { "$fallbackNamePrefix${idx + 1}" },
            mediaType = mediaType,
            uploadProgress = 1f,
            isUploading = false,
        )
    }

    fun buildMentionTag(kind: String, oneBasedIndex: Int): String = when (kind) {
        "video" -> "@视频$oneBasedIndex"
        "audio" -> "@音频$oneBasedIndex"
        else -> "@图$oneBasedIndex"
    }
}

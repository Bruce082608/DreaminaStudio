package xyz.dreaminastudio.core.model

import kotlin.math.ceil
import kotlin.math.exp
import kotlin.math.floor

data class ProviderGroup(
    val key: String,
    val label: String,
    val description: String,
)

data class ReferenceLimits(
    val imageMin: Int,
    val imageMax: Int,
    val videoMax: Int,
    val audioMax: Int,
    val totalMax: Int,
    val requiresVisual: Boolean,
    val mediaDurationRange: IntRange? = null,
)

object CreationEngine {

    val modelProviderGroups: List<ProviderGroup> = listOf(
        ProviderGroup("jimeng", "即梦", "即梦官方会员通道 · 按 5 秒计价"),
        ProviderGroup("novel", "即梦新版", "即梦短剧 CLI 通道 · 新模型 · 按秒计价"),
        ProviderGroup("minimax", "MiniMax", "MiniMax H3 官方 API · 按条计价"),
        ProviderGroup("ark", "方舟", "火山方舟 Seedance 2.0 官方 API · 按条计价"),
        ProviderGroup("comfyui", "本地", "本机 ComfyUI Wan2.2 · 仅管理员"),
    )

    val videoModelDisplayNames: Map<String, String> = mapOf(
        "seedance2.0" to "Seedance 2.0",
        "seedance2.0fast" to "Seedance 2.0 Fast",
        "seedance2.0_vip" to "Seedance 2.0 VIP",
        "seedance2.0fast_vip" to "Seedance 2.0 Fast VIP",
        "seedance2.0mini" to "Seedance 2.0 Mini",
        "seedance2.5" to "Seedance 2.5",
        "minimax_h3" to "MiniMax H3",
        "minimax_h3_highspeed" to "MiniMax H3 Highspeed",
        "minimax_h3_lite" to "MiniMax H3 Lite",
        "minimax_h3_max" to "MiniMax H3 Max",
        "ark_seedance2.0" to "Seedance 2.0 · 方舟按条",
        "ark_seedance2.0_fast" to "Seedance 2.0 Fast · 方舟按条",
        "ark_seedance2.0_mini" to "Seedance 2.0 Mini · 方舟按条",
        "local_wan2.2" to "Wan2.2 · 本地",
        "novel_seedance2.5" to "Seedance 2.5 · 新版",
        "novel_seedance2.5_flash" to "Seedance 2.5 Flash",
        "novel_seedance2.5_draft" to "Seedance 2.5 样片",
        "novel_seedance2.0_vip" to "Seedance 2.0 VIP · 新版",
        "novel_seedance2.0fast_vip" to "Seedance 2.0 Fast VIP · 新版",
        "novel_seedance2.0mini" to "Seedance 2.0 Mini · 新版",
        "novel_wan3.0" to "Wan 3.0",
        "novel_happyhorse1.1" to "HappyHorse 1.1",
        "novel_happywan" to "HappyWan",
        "novel_happywan_prime" to "HappyWan Prime",
        "novel_kling4.5" to "可灵 4.5 Preview",
        "novel_kling4.5_draft" to "可灵 4.5 样片",
        "novel_kling4.0" to "可灵 4.0",
        "novel_pixverse_v7" to "PixVerse V7",
        "novel_seedance2.5_final" to "Seedance 2.5 正片",
        "novel_kling4.5_final" to "可灵 4.5 正片",
        "novel_video_upscale" to "视频超分",
    )

    val modelMenuLabels: Map<String, String> = mapOf(
        "minimax_h3" to "H3",
        "minimax_h3_highspeed" to "H3 Highspeed",
        "minimax_h3_lite" to "H3 Lite",
        "minimax_h3_max" to "H3 Max",
        "ark_seedance2.0" to "Seedance 2.0",
        "ark_seedance2.0_fast" to "Seedance 2.0 Fast",
        "ark_seedance2.0_mini" to "Seedance 2.0 Mini",
        "local_wan2.2" to "Wan2.2",
        "novel_seedance2.5" to "Seedance 2.5",
        "novel_seedance2.0_vip" to "Seedance 2.0 VIP",
        "novel_seedance2.0fast_vip" to "Seedance 2.0 Fast VIP",
        "novel_seedance2.0mini" to "Seedance 2.0 Mini",
    )

    val videoUpscaleModeLabels: Map<String, String> = mapOf(
        "fast" to "快速版",
        "standard" to "标准版",
        "cinema" to "影院版",
    )

    val followUpTaskLabels: Map<String, String> = mapOf(
        "video_finalize" to "样片转正片",
        "video_upscale" to "视频超分",
    )

    private val resolutionShortSides: Map<String, Int> = mapOf(
        "480p" to 480,
        "720p" to 720,
        "768p" to 768,
        "1080p" to 1080,
        "2k" to 1440,
        "4k" to 2160,
    )

    private const val DRAFT_VALID_SECONDS = 7L * 24L * 3600L - 3600L

    private val IN_FLIGHT_STATUSES = setOf("queued", "generating", "reconciling")
    private val SIMULATED_STATUSES = setOf("queued", "generating")

    private const val START_PERCENT = 5.0
    private const val EXPECTED_PERCENT = 90.0
    private const val MAX_PERCENT = 99.0
    private const val TAIL_TIME_CONSTANT = 0.5
    private const val TAIL_SLOPE = (MAX_PERCENT - EXPECTED_PERCENT) / TAIL_TIME_CONSTANT
    private const val LINEAR = 2.0 * (EXPECTED_PERCENT - START_PERCENT) - TAIL_SLOPE
    private const val QUADRATIC = (TAIL_SLOPE - LINEAR) / 2.0

    fun modelProvider(contract: CreationContract, model: String): String =
        contract.modelProviders[model] ?: "jimeng"

    fun isNovelModel(contract: CreationContract, model: String): Boolean =
        modelProvider(contract, model) == "novel"

    fun isPerVideoModel(contract: CreationContract, model: String): Boolean =
        modelProvider(contract, model) !in setOf("jimeng", "novel")

    fun isAdminOnlyModel(contract: CreationContract, model: String): Boolean =
        modelProvider(contract, model) == "comfyui"

    fun isModelVisibleTo(contract: CreationContract, model: String, isAdmin: Boolean): Boolean =
        isAdmin || !isAdminOnlyModel(contract, model)

    fun taskMediaKind(taskType: String): MediaKind =
        if (taskType in setOf("text2image", "image2image", "image_upscale")) {
            MediaKind.IMAGE
        } else {
            MediaKind.VIDEO
        }

    fun isFollowUpTaskType(taskType: String): Boolean =
        followUpTaskLabels.containsKey(taskType)

    fun taskLabel(taskType: String): String {
        followUpTaskLabels[taskType]?.let { return it }
        return AgentTaskType.fromRaw(taskType)?.label ?: AgentTaskType.TEXT2VIDEO.label
    }

    fun modelDisplayName(contract: CreationContract, taskType: String, model: String): String {
        if (model.isEmpty()) return "官方默认"
        if (taskMediaKind(taskType) == MediaKind.IMAGE) {
            val option = contract.imageModelOptions.firstOrNull { it.value == model }
            return option?.label ?: "Seedream $model"
        }
        return contract.modelLabels[model] ?: videoModelDisplayNames[model] ?: model
    }

    fun modelMenuLabel(contract: CreationContract, taskType: String, model: String): String =
        contract.modelLabels[model] ?: modelMenuLabels[model] ?: modelDisplayName(contract, taskType, model)

    fun getTaskModels(contract: CreationContract, taskType: String): List<String> = when (taskType) {
        "text2image" -> contract.imageModelOptions.map { it.value }
        "image2image" -> contract.image2imageModels.ifEmpty { contract.imageModelOptions.map { it.value } }
        else -> contract.videoTaskModels[taskType].orEmpty()
    }

    /** Why a model cannot be used right now; null when it is not locked. */
    fun modelLockMessage(
        taskType: String,
        model: String,
        availability: ModelAvailabilityResponse?,
    ): String? {
        val key = if (taskType in setOf("multiframe2video", "image_upscale")) taskType else model
        return availability?.locked?.get(key)
    }

    fun isModelAvailable(
        taskType: String,
        model: String,
        availability: ModelAvailabilityResponse?,
    ): Boolean {
        val key = if (taskType in setOf("multiframe2video", "image_upscale")) taskType else model
        return availability?.enabled?.get(key) != false
    }

    fun getAvailableTaskModels(
        contract: CreationContract,
        taskType: String,
        availability: ModelAvailabilityResponse?,
    ): List<String> = getTaskModels(contract, taskType).filter {
        isModelAvailable(taskType, it, availability)
    }

    fun getDefaultTaskModel(
        contract: CreationContract,
        taskType: String,
        availability: ModelAvailabilityResponse?,
    ): String {
        val models = getAvailableTaskModels(contract, taskType, availability)
        val configured = if (contract.videoTaskModels.containsKey(taskType)) {
            availability?.defaultVideoModel.orEmpty()
        } else {
            ""
        }
        val fallbacks = models.filter { modelProvider(contract, it) == "jimeng" }.sorted()
        val candidates = listOf(configured, contract.defaultTaskModels[taskType].orEmpty()) + fallbacks
        return candidates.firstOrNull { it.isNotEmpty() && it in models }.orEmpty()
    }

    fun getSelectedTaskModel(
        contract: CreationContract,
        taskType: String,
        selectedModel: String?,
        availability: ModelAvailabilityResponse?,
    ): String {
        val supported = getTaskModels(contract, taskType)
        return if (!selectedModel.isNullOrEmpty() && selectedModel in supported) {
            selectedModel
        } else {
            getDefaultTaskModel(contract, taskType, availability)
        }
    }

    fun getGenerateNumRange(contract: CreationContract, model: String = ""): IntRange {
        val raw = if (isNovelModel(contract, model)) {
            contract.novel.generateNumRange
        } else {
            contract.generateNumRange
        }
        val min = raw.getOrElse(0) { 1 }
        val max = raw.getOrElse(1) { 10 }.coerceAtLeast(min)
        return min..max
    }

    fun getTaskRatios(
        contract: CreationContract,
        taskType: String,
        model: String = "",
    ): List<String> = when (taskType) {
        "text2image", "image2image" -> contract.imageModelRatios[model] ?: contract.imageRatioOptions
        "text2video", "multimodal2video" -> contract.videoModelRatios[model] ?: contract.videoRatioOptions
        else -> emptyList()
    }

    fun getTaskResolutions(
        contract: CreationContract,
        taskType: String,
        model: String,
    ): List<String> {
        val effectiveModel = model.ifEmpty { contract.defaultTaskModels[taskType].orEmpty() }
        return when (taskType) {
            "text2image", "image2image" -> {
                contract.imageModelOptions.firstOrNull { it.value == effectiveModel }?.resolutions.orEmpty()
            }
            "image_upscale" -> contract.imageUpscaleResolutions
            "multiframe2video" -> listOf("720p", "1080p")
            else -> contract.videoModelSpecs[effectiveModel]?.resolutions.orEmpty()
        }
    }

    fun getTaskDurationRange(
        contract: CreationContract,
        taskType: String,
        model: String,
    ): IntRange? {
        if (taskType !in setOf("text2video", "image2video", "frames2video", "multimodal2video")) {
            return null
        }
        val effectiveModel = model.ifEmpty { contract.defaultTaskModels[taskType].orEmpty() }
        val spec = contract.videoModelSpecs[effectiveModel] ?: return null
        if (spec.duration.size < 2) return null
        return spec.duration[0]..spec.duration[1]
    }

    fun getReferenceLimits(
        contract: CreationContract,
        taskType: String,
        model: String,
    ): ReferenceLimits {
        return when (taskType) {
            "multimodal2video" -> {
                val limits = contract.multimodalReferenceLimits[model]
                    ?: contract.multimodalReferenceLimits["default"]
                    ?: MultimodalReferenceLimit()
                val durationRange = if (limits.mediaDuration.size >= 2) {
                    limits.mediaDuration[0]..limits.mediaDuration[1]
                } else {
                    null
                }
                ReferenceLimits(
                    imageMin = 0,
                    imageMax = limits.image,
                    videoMax = limits.video,
                    audioMax = limits.audio,
                    totalMax = limits.total,
                    requiresVisual = limits.requiresVisual,
                    mediaDurationRange = durationRange,
                )
            }
            "image2image" -> {
                val minImg = contract.image2imageInputRange.getOrElse(0) { 1 }
                val maxImg = contract.imageModelReferenceLimits[model]
                    ?: contract.image2imageInputRange.getOrElse(1) { 10 }
                ReferenceLimits(
                    imageMin = minImg,
                    imageMax = maxImg,
                    videoMax = 0,
                    audioMax = 0,
                    totalMax = maxImg,
                    requiresVisual = true,
                )
            }
            "image_upscale", "image2video" -> ReferenceLimits(
                imageMin = 1,
                imageMax = 1,
                videoMax = 0,
                audioMax = 0,
                totalMax = 1,
                requiresVisual = true,
            )
            "frames2video" -> ReferenceLimits(
                imageMin = 2,
                imageMax = 2,
                videoMax = 0,
                audioMax = 0,
                totalMax = 2,
                requiresVisual = true,
            )
            "multiframe2video" -> {
                val minImg = contract.multiframeImageRange.getOrElse(0) { 2 }
                val maxImg = contract.multiframeImageRange.getOrElse(1) { 20 }
                ReferenceLimits(
                    imageMin = minImg,
                    imageMax = maxImg,
                    videoMax = 0,
                    audioMax = 0,
                    totalMax = maxImg,
                    requiresVisual = true,
                )
            }
            else -> ReferenceLimits(
                imageMin = 0,
                imageMax = 0,
                videoMax = 0,
                audioMax = 0,
                totalMax = 0,
                requiresVisual = false,
            )
        }
    }

    fun taskRequiresPrompt(taskType: String, imageCount: Int = 0): Boolean {
        if (taskType in setOf("text2image", "image2image", "text2video", "image2video")) return true
        if (taskType == "multiframe2video") return imageCount == 2
        return false
    }

    fun validateGenerationDraft(contract: CreationContract, draft: CreationDraft): String {
        val taskType = draft.taskType
        val parsedType = AgentTaskType.fromRaw(taskType)
            ?: return "不支持的任务类型：${taskType.ifEmpty { "未指定" }}"
        val label = parsedType.label

        val effectiveModel = draft.model.ifEmpty { contract.defaultTaskModels[taskType].orEmpty() }
        val supportedModels = getTaskModels(contract, taskType)
        if (supportedModels.isNotEmpty() && effectiveModel !in supportedModels) {
            return "${label}不支持模型 ${effectiveModel.ifEmpty { "未指定" }}"
        }

        val hasCustomSize = draft.width != null || draft.height != null
        if (hasCustomSize) {
            if (taskType !in setOf("text2image", "image2image")) {
                return "仅文生图 / 图生图支持自定义宽高"
            }
            if (isNovelModel(contract, effectiveModel)) {
                return "模型 $effectiveModel 不支持自定义宽高，请选择画幅比例"
            }
            val width = draft.width
            val height = draft.height
            if (width == null || height == null) {
                return "自定义宽高必须同时提供宽度与高度"
            }
            if (draft.ratio.isNotEmpty()) {
                return "自定义宽高与画幅 ratio 不能同时使用"
            }
            val limits = contract.customSizeLimits[draft.resolution]
                ?: return "分辨率 ${draft.resolution.ifEmpty { "未指定" }} 不支持自定义宽高"
            if (width < limits.minSide || width > limits.maxSide ||
                height < limits.minSide || height > limits.maxSide
            ) {
                return "${draft.resolution} 分辨率的宽高必须在 ${limits.minSide}-${limits.maxSide} 像素之间"
            }
            if (width.toLong() * height.toLong() > limits.maxPixels) {
                return "${draft.resolution} 分辨率的总像素不能超过 ${limits.maxPixels}"
            }
        } else {
            val allowedRatios = getTaskRatios(contract, taskType, effectiveModel)
            if (draft.ratio.isNotEmpty() && allowedRatios.isNotEmpty() && draft.ratio !in allowedRatios) {
                return "${label}不支持画幅 ${draft.ratio}"
            }
            if (draft.ratio.isEmpty() && allowedRatios.isNotEmpty() &&
                effectiveModel in contract.ratioRequiredModels
            ) {
                return "模型 $effectiveModel 必须选择画幅比例"
            }
        }

        if (draft.resolution.isEmpty()) {
            return "请先选择生成分辨率"
        }
        val allowedResolutions = getTaskResolutions(contract, taskType, effectiveModel)
        if (draft.resolution !in allowedResolutions) {
            val modelPart = if (effectiveModel.isNotEmpty()) "模型 $effectiveModel " else ""
            return "${label}${modelPart}不支持分辨率 ${draft.resolution}"
        }

        if (taskType in setOf("text2image", "image2image")) {
            val range = getGenerateNumRange(contract, effectiveModel)
            if (draft.generateNum !in range) {
                return "生成张数必须在 ${range.first}-${range.last} 之间"
            }
        } else if (draft.generateNum != 1) {
            return "该任务类型不支持一次生成多个结果"
        }

        val limits = getReferenceLimits(contract, taskType, effectiveModel)
        if (taskType == "multimodal2video") {
            if (draft.imageCount > limits.imageMax) {
                return "全能参考最多上传 ${limits.imageMax} 张图片"
            }
            if (draft.videoCount > limits.videoMax) {
                return "全能参考最多上传 ${limits.videoMax} 个视频"
            }
            if (draft.audioCount > limits.audioMax) {
                return "全能参考最多上传 ${limits.audioMax} 个音频"
            }
            val total = draft.imageCount + draft.videoCount + draft.audioCount
            if (total > limits.totalMax) {
                return "全能参考素材总数不能超过 ${limits.totalMax} 个"
            }
            if (total == 0) {
                return "全能参考至少需要上传一个参考素材"
            }
            if (limits.requiresVisual && draft.imageCount + draft.videoCount == 0) {
                return "当前模型的全能参考至少需要一张图片或一个视频"
            }
            val perSecondLabel = when (modelProvider(contract, effectiveModel)) {
                "ark" -> "方舟"
                "minimax" -> "MiniMax"
                else -> null
            }
            if (perSecondLabel != null &&
                draft.videoCount > 0 &&
                draft.referenceVideoDurations.size == draft.videoCount
            ) {
                if (draft.referenceVideoDurations.any { !(it >= 2.0 && it <= 15.0) }) {
                    return "${perSecondLabel}通道的每个参考视频时长必须在 2-15 秒之间"
                }
                if (draft.referenceVideoDurations.sum() > 15.0) {
                    return "${perSecondLabel}通道的参考视频总时长不能超过 15 秒"
                }
            }
        } else {
            if (draft.videoCount > 0 || draft.audioCount > 0) {
                return "该任务类型不支持上传视频或音频素材"
            }
            if (draft.imageCount < limits.imageMin) {
                return when (taskType) {
                    "frames2video" -> "首尾帧任务需要上传首帧与尾帧两张图片"
                    "multiframe2video" -> "智能多帧至少需要上传 2 张图片"
                    else -> "请先上传该任务需要的输入图片"
                }
            }
            if (draft.imageCount > limits.imageMax) {
                return if (limits.imageMax == 0) {
                    "该任务类型不支持上传图片素材"
                } else {
                    "该任务最多上传 ${limits.imageMax} 张图片"
                }
            }
        }

        if (taskType == "multiframe2video") {
            val segmentCount = draft.imageCount - 1
            val durations = if (draft.transitionDurations.isNotEmpty()) {
                draft.transitionDurations
            } else {
                List(segmentCount) { contract.multiframeDefaultSegmentDuration }
            }
            if (!(draft.imageCount == 2 && durations.size == 1) && durations.size != segmentCount) {
                return "${draft.imageCount} 张图片需要提供 $segmentCount 段转场时长"
            }
            val minSeg = contract.multiframeSegmentDurationRange.getOrElse(0) { 1.0 }
            val maxSeg = contract.multiframeSegmentDurationRange.getOrElse(1) { 8.0 }
            if (durations.any { !(it >= minSeg && it <= maxSeg) }) {
                return "每段转场时长必须在 1-8 秒之间"
            }
            if (durations.sum() < contract.multiframeMinTotalDuration) {
                return "智能多帧总时长必须不少于 2 秒"
            }
            if (draft.imageCount == 2) {
                if (draft.prompt.trim().isEmpty()) {
                    return "两张图片的智能多帧需要填写提示词"
                }
            } else {
                val prompts = draft.transitionPrompts.map { it.trim() }
                if (prompts.size != segmentCount || prompts.any { it.isEmpty() }) {
                    return "${draft.imageCount} 张图片需要提供 $segmentCount 条转场提示词"
                }
            }
        } else {
            val durationRange = getTaskDurationRange(contract, taskType, effectiveModel)
            if (durationRange != null) {
                val effectiveDuration = draft.duration ?: 5
                if (effectiveDuration !in durationRange) {
                    return "模型 $effectiveModel 的视频时长必须在 ${durationRange.first}-${durationRange.last} 秒之间"
                }
            }
        }

        if (taskRequiresPrompt(taskType, draft.imageCount) && draft.prompt.trim().isEmpty()) {
            return "请先填写生成提示词"
        }
        return ""
    }

    // ------------------------------------------------------------------
    // Exact integer pricing formulas (parity with creation.js & billing.py)
    // ------------------------------------------------------------------

    private fun ceilDiv(numerator: Long, denominator: Long): Long {
        require(denominator > 0L)
        return if (numerator <= 0L) 0L else (numerator + denominator - 1L) / denominator
    }

    private fun creditsPerYuanHundredths(creditsPerYuan: Double): Long =
        floor(creditsPerYuan * 100.0 + 0.5).toLong()

    fun arkOutputPixels(
        contract: CreationContract,
        resolution: String,
        ratio: String = "",
    ): Pair<Int, Int>? {
        val table = contract.arkPricing.outputPixels[resolution] ?: return null
        val exact = table[ratio]
        if (exact != null && exact.size >= 2) {
            return exact[0] to exact[1]
        }
        val largest = table.values
            .filter { it.size >= 2 }
            .maxByOrNull { it[0].toLong() * it[1].toLong() }
            ?: return null
        return largest[0] to largest[1]
    }

    fun arkBilledSeconds(
        contract: CreationContract,
        duration: Int,
        inputVideoSeconds: Double = 0.0,
    ): Long {
        val outputSeconds = duration.coerceAtLeast(0).toLong()
        if (inputVideoSeconds > 0.0) {
            val inputSeconds = maxOf(
                ceil(inputVideoSeconds - 1e-9).toLong(),
                contract.arkPricing.minInputVideoSeconds.toLong(),
            )
            return outputSeconds + inputSeconds
        }
        return outputSeconds
    }

    fun calculateArkCreditCost(
        contract: CreationContract,
        model: String,
        resolution: String,
        ratio: String,
        duration: Int,
        inputVideoSeconds: Double = 0.0,
        pricing: GenerationPricingResponse? = null,
    ): Int? {
        val prices = contract.arkPricing.tokenPricesYuanPerMillion[model]?.get(resolution)
        val size = arkOutputPixels(contract, resolution, ratio)
        if (prices == null || prices.size < 2 || size == null || pricing == null) return null
        if (!pricing.arkCreditsPerYuan.isFinite() || pricing.arkCreditsPerYuan <= 0.0) return null

        val hasInputVideo = inputVideoSeconds > 0.0
        val unit = (if (hasInputVideo) prices[1] else prices[0]).toLong()
        val billedSeconds = arkBilledSeconds(contract, duration, inputVideoSeconds)
        val hundredths = creditsPerYuanHundredths(pricing.arkCreditsPerYuan)
        val numerator = billedSeconds *
            size.first.toLong() *
            size.second.toLong() *
            contract.arkPricing.fps.toLong() *
            unit *
            hundredths
        val denominator = 1024L * 1_000_000L * 100L
        val credits = ceilDiv(numerator, denominator)
        return maxOf(credits, pricing.arkMinimumCredits.toLong()).toInt()
    }

    fun minimaxEstimatedCostFen(
        contract: CreationContract,
        model: String,
        resolution: String,
        duration: Int,
        inputVideoSeconds: Double = 0.0,
        imageCount: Int = 0,
    ): Long {
        val prices = contract.minimaxPricing.pricesFen[model]?.get(resolution) ?: return 0L
        if (prices.size < 3) return 0L
        val outputFen = prices[0].toLong()
        val inputFen = prices[1].toLong()
        val imageFen = prices[2].toLong()
        val inputSeconds = if (inputVideoSeconds > 0.0) {
            ceil(inputVideoSeconds - 1e-9).toLong()
        } else {
            0L
        }
        val freeImages = contract.minimaxPricing.freeImages[model]
            ?: contract.minimaxPricing.defaultFreeImages
        val billableImages = maxOf(imageCount - freeImages, 0).toLong()
        return outputFen * duration.coerceAtLeast(0).toLong() +
            inputFen * inputSeconds +
            imageFen * billableImages
    }

    fun calculateMinimaxCreditCost(
        contract: CreationContract,
        model: String,
        resolution: String,
        duration: Int,
        inputVideoSeconds: Double = 0.0,
        imageCount: Int = 0,
        pricing: GenerationPricingResponse? = null,
    ): Int? {
        val prices = contract.minimaxPricing.pricesFen[model]?.get(resolution)
        if (prices == null || prices.size < 3 || pricing == null) return null
        if (!pricing.minimaxCreditsPerYuan.isFinite() || pricing.minimaxCreditsPerYuan <= 0.0) {
            return null
        }
        val costFen = minimaxEstimatedCostFen(
            contract = contract,
            model = model,
            resolution = resolution,
            duration = duration,
            inputVideoSeconds = inputVideoSeconds,
            imageCount = imageCount,
        )
        val hundredths = creditsPerYuanHundredths(pricing.minimaxCreditsPerYuan)
        val credits = ceilDiv(costFen * hundredths, 10_000L)
        return maxOf(credits, pricing.minimaxMinimumCredits.toLong()).toInt()
    }

    fun creditYuanHint(pricing: GenerationPricingResponse?): Double? =
        pricing?.creditYuanHint?.takeIf { it.isFinite() && it > 0.0 }

    fun calculateNovelVideoCreditCost(
        model: String,
        resolution: String,
        duration: Double,
        pricing: GenerationPricingResponse?,
    ): Int? {
        val pricePer5 = pricing?.novelVideoModels?.get(model)?.get(resolution) ?: return null
        if (pricePer5 <= 0) return null
        val seconds = maxOf(ceil(duration.coerceAtLeast(0.0) - 1e-9).toLong(), 1L)
        return maxOf(ceilDiv(pricePer5.toLong() * seconds, 5L), 1L).toInt()
    }

    fun calculateVideoUpscaleCreditCost(
        mode: String,
        resolution: String,
        duration: Double,
        pricing: GenerationPricingResponse?,
    ): Int? {
        val perSecond = pricing?.videoUpscale?.get(mode)?.get(resolution) ?: return null
        if (perSecond <= 0) return null
        val seconds = maxOf(ceil(duration.coerceAtLeast(0.0) - 1e-9).toLong(), 1L)
        return (perSecond.toLong() * seconds).toInt()
    }

    fun calculateTaskCreditCost(
        contract: CreationContract,
        draft: CreationDraft,
        pricing: GenerationPricingResponse?,
    ): Int? {
        if (pricing == null) return null
        val effectiveModel = draft.model.ifEmpty { contract.defaultTaskModels[draft.taskType].orEmpty() }
        if (draft.taskType in setOf("text2image", "image2image")) {
            val perImage = pricing.imageModels[effectiveModel]?.get(draft.resolution) ?: return null
            return perImage * maxOf(draft.generateNum, 1)
        }
        if (draft.taskType == "image_upscale") {
            return pricing.imageUpscale[draft.resolution]
        }

        val provider = modelProvider(contract, effectiveModel)
        val videoSeconds = draft.referenceVideoDurations.sum()
        val duration = draft.duration ?: 5
        return when (provider) {
            "ark" -> calculateArkCreditCost(
                contract = contract,
                model = effectiveModel,
                resolution = draft.resolution,
                ratio = draft.ratio,
                duration = duration,
                inputVideoSeconds = videoSeconds,
                pricing = pricing,
            )
            "minimax" -> calculateMinimaxCreditCost(
                contract = contract,
                model = effectiveModel,
                resolution = draft.resolution,
                duration = duration,
                inputVideoSeconds = videoSeconds,
                imageCount = draft.imageCount,
                pricing = pricing,
            )
            "comfyui" -> pricing.localVideoPerVideo
            "novel" -> calculateNovelVideoCreditCost(
                model = effectiveModel,
                resolution = draft.resolution,
                duration = duration.toDouble(),
                pricing = pricing,
            )
            else -> {
                val resKey = draft.resolution.ifEmpty { "720p" }
                val multiplier = pricing.videoResolutionMultipliers[resKey] ?: return null
                if (draft.taskType == "multiframe2video") {
                    val activeMultiframePrice = pricing.multiframePer5Seconds
                    val segmentCount = maxOf(draft.imageCount - 1, 1)
                    val totalDuration = if (draft.transitionDurations.isNotEmpty()) {
                        draft.transitionDurations.sum()
                    } else {
                        segmentCount.toDouble() * contract.multiframeDefaultSegmentDuration
                    }
                    val blocks = maxOf(ceil(totalDuration / 5.0 - 1e-9).toLong(), 1L)
                    (blocks * activeMultiframePrice.toLong() * multiplier.toLong()).toInt()
                } else {
                    val pricePer5 = pricing.videoModels[effectiveModel] ?: return null
                    val blocks = maxOf(ceilDiv(duration.coerceAtLeast(0).toLong(), 5L), 1L)
                    (blocks * pricePer5.toLong() * multiplier.toLong()).toInt()
                }
            }
        }
    }

    fun canFinalizeRun(
        contract: CreationContract,
        run: AgentRun?,
        availability: ModelAvailabilityResponse? = null,
        nowSeconds: Double = System.currentTimeMillis() / 1000.0,
    ): Boolean {
        if (run == null) return false
        return run.status == "completed" &&
            contract.novel.finalModelFor(run.jimengModel).isNotEmpty() &&
            (nowSeconds - run.createdAt) <= DRAFT_VALID_SECONDS &&
            availability?.enabled?.get(contract.novel.finalModelFor(run.jimengModel)) == true
    }

    fun getRunUpscaleTargets(
        contract: CreationContract,
        run: AgentRun?,
        mode: String = "fast",
        pricing: GenerationPricingResponse? = null,
    ): List<String> {
        val modeTargets = contract.novel.upscaleModeTargets[mode].orEmpty()
        val pricedTargets = pricing?.videoUpscale?.get(mode)
        val sourceSide = resolutionShortSides[run?.resolution?.lowercase().orEmpty()] ?: 0
        return modeTargets.filter { target ->
            (pricedTargets == null || pricedTargets.containsKey(target)) &&
                (resolutionShortSides[target] ?: 0) > sourceSide
        }
    }

    fun canUpscaleRun(
        contract: CreationContract,
        run: AgentRun?,
        availability: ModelAvailabilityResponse? = null,
    ): Boolean {
        if (run == null) return false
        val media = run.mediaType.ifEmpty { "video" }
        return run.status == "completed" &&
            media == "video" &&
            availability?.enabled?.get(contract.novel.upscaleModel) == true &&
            contract.novel.upscaleModes.any { mode ->
                getRunUpscaleTargets(contract, run, mode).isNotEmpty()
            }
    }

    fun calculateFollowUpCreditCost(
        contract: CreationContract,
        run: AgentRun?,
        kind: String,
        resolution: String = "",
        mode: String = "fast",
        pricing: GenerationPricingResponse? = null,
    ): Int? {
        val seconds = maxOf(run?.duration ?: 0, 1).toDouble()
        return if (kind == "finalize") {
            calculateNovelVideoCreditCost(
                model = contract.novel.finalModelFor(run?.jimengModel.orEmpty()),
                resolution = contract.novel.finalizeResolution,
                duration = seconds,
                pricing = pricing,
            )
        } else {
            calculateVideoUpscaleCreditCost(
                mode = mode,
                resolution = resolution,
                duration = seconds,
                pricing = pricing,
            )
        }
    }

    // ------------------------------------------------------------------
    // Output extraction & simulated live progress
    // ------------------------------------------------------------------

    fun resolveOriginalMediaUrl(run: AgentRun): String? {
        val scene = run.scenes.firstOrNull()
        val isImage = run.mediaType.equals("image", ignoreCase = true) ||
            taskMediaKind(run.taskType) == MediaKind.IMAGE
        return if (isImage) {
            scene?.mediaUrls?.firstOrNull { it.isNotBlank() }
                ?: run.finalVideoUrl?.takeIf { it.isNotBlank() }
                ?: scene?.videoUrl?.takeIf { it.isNotBlank() }
        } else {
            run.finalVideoUrl?.takeIf { it.isNotBlank() }
                ?: scene?.videoUrl?.takeIf { it.isNotBlank() }
                ?: scene?.mediaUrls?.firstOrNull { it.isNotBlank() }
        }
    }

    fun resolvePrimaryPreviewUrl(run: AgentRun): String? =
        run.previewUrl?.takeIf { it.isNotBlank() } ?: resolveOriginalMediaUrl(run)

    fun resolveAllMediaUrls(run: AgentRun): List<String> {
        val isImage = run.mediaType.equals("image", ignoreCase = true) ||
            taskMediaKind(run.taskType) == MediaKind.IMAGE
        val sceneUrls = run.scenes.flatMap { scene ->
            val media = scene.mediaUrls.filter { it.isNotBlank() }
            if (media.isNotEmpty()) {
                media
            } else {
                listOfNotNull(scene.videoUrl?.takeIf { it.isNotBlank() })
            }
        }
        val combined = if (!isImage && !run.finalVideoUrl.isNullOrBlank()) {
            listOf(run.finalVideoUrl) + sceneUrls
        } else if (isImage) {
            sceneUrls + listOfNotNull(run.finalVideoUrl?.takeIf { it.isNotBlank() })
        } else {
            sceneUrls
        }
        return combined.distinct()
    }

    fun isInFlightRun(run: AgentRun): Boolean = run.status in IN_FLIGHT_STATUSES

    fun computeLiveProgress(
        run: AgentRun,
        nowEpochMs: Long = System.currentTimeMillis(),
    ): Float {
        val reported = run.progress.toFloat().coerceIn(0f, 100f)
        val startedAt = run.generationStartedAt ?: return reported
        val expectedSec = run.expectedGenerationSeconds ?: return reported
        if (run.status !in SIMULATED_STATUSES ||
            run.stage == "result_ready" ||
            startedAt <= 0.0 ||
            expectedSec <= 0
        ) {
            return reported
        }
        val elapsed = ((nowEpochMs / 1000.0) - startedAt).coerceAtLeast(0.0)
        val x = elapsed / expectedSec.toDouble()
        val simulated = if (x <= 1.0) {
            START_PERCENT + LINEAR * x + QUADRATIC * x * x
        } else {
            EXPECTED_PERCENT + (MAX_PERCENT - EXPECTED_PERCENT) *
                (1.0 - exp(-(x - 1.0) / TAIL_TIME_CONSTANT))
        }.coerceAtMost(MAX_PERCENT)
        return maxOf(reported, simulated.toFloat())
    }
}

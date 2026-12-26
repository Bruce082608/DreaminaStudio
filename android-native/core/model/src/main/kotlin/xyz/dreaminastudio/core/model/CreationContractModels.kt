package xyz.dreaminastudio.core.model

import kotlinx.serialization.Serializable

@Serializable
data class ImageModelOption(
    val value: String,
    val label: String,
    val resolutions: List<String> = emptyList(),
)

@Serializable
data class CustomSizeLimit(
    val minSide: Int,
    val maxSide: Int,
    val maxPixels: Long,
)

@Serializable
data class VideoModelSpec(
    val resolutions: List<String> = emptyList(),
    val duration: List<Int> = emptyList(),
) {
    val minDurationSeconds: Int
        get() = duration.getOrElse(0) { 4 }

    val maxDurationSeconds: Int
        get() = duration.getOrElse(1) { 15 }
}

@Serializable
data class MultimodalReferenceLimit(
    val image: Int = 0,
    val video: Int = 0,
    val audio: Int = 0,
    val total: Int = 0,
    val requiresVisual: Boolean = true,
    val mediaDuration: List<Int> = emptyList(),
)

@Serializable
data class NovelContract(
    val generateNumRange: List<Int> = listOf(1, 4),
    val draftModel: String = "",
    val finalizeModel: String = "",
    val draftFinalModels: Map<String, String> = emptyMap(),
    val upscaleModel: String = "",
    val finalizeResolution: String = "1080p",
    val upscaleResolutions: List<String> = emptyList(),
    val upscaleModes: List<String> = emptyList(),
    val upscaleModeTargets: Map<String, List<String>> = emptyMap(),
) {
    /** Pseudo model a sample's final video is listed and priced as; empty when [model] is no sample. */
    fun finalModelFor(model: String): String =
        draftFinalModels[model] ?: if (model.isNotEmpty() && model == draftModel) finalizeModel else ""
}

@Serializable
data class ArkPricingContract(
    val tokenPricesYuanPerMillion: Map<String, Map<String, List<Int>>> = emptyMap(),
    val outputPixels: Map<String, Map<String, List<Int>>> = emptyMap(),
    val fps: Int = 24,
    val minInputVideoSeconds: Int = 4,
)

@Serializable
data class MinimaxPricingContract(
    val pricesFen: Map<String, Map<String, List<Int>>> = emptyMap(),
    val freeImages: Map<String, Int> = emptyMap(),
    val defaultFreeImages: Int = 5,
)

@Serializable
data class CreationContract(
    val version: Int = 1,
    val imageRatioOptions: List<String> = emptyList(),
    val videoRatioOptions: List<String> = emptyList(),
    val imageModelOptions: List<ImageModelOption> = emptyList(),
    /** Empty for contracts of older servers: every image model takes references. */
    val image2imageModels: List<String> = emptyList(),
    val imageModelReferenceLimits: Map<String, Int> = emptyMap(),
    /** Names of models an administrator added at runtime. */
    val modelLabels: Map<String, String> = emptyMap(),
    val imageUpscaleResolutions: List<String> = emptyList(),
    val customSizeLimits: Map<String, CustomSizeLimit> = emptyMap(),
    val videoModelSpecs: Map<String, VideoModelSpec> = emptyMap(),
    val videoTaskModels: Map<String, List<String>> = emptyMap(),
    val multimodalReferenceLimits: Map<String, MultimodalReferenceLimit> = emptyMap(),
    val multiframeImageRange: List<Int> = emptyList(),
    val multiframeSegmentDurationRange: List<Double> = emptyList(),
    val multiframeMinTotalDuration: Double = 2.0,
    val multiframeDefaultSegmentDuration: Double = 3.0,
    val generateNumRange: List<Int> = emptyList(),
    val image2imageInputRange: List<Int> = emptyList(),
    val defaultTaskModels: Map<String, String> = emptyMap(),
    val modelProviders: Map<String, String> = emptyMap(),
    val videoModelRatios: Map<String, List<String>> = emptyMap(),
    val imageModelRatios: Map<String, List<String>> = emptyMap(),
    val ratioRequiredModels: List<String> = emptyList(),
    val novel: NovelContract = NovelContract(),
    val arkPricing: ArkPricingContract = ArkPricingContract(),
    val minimaxPricing: MinimaxPricingContract = MinimaxPricingContract(),
)

@Serializable
data class HealthStatus(
    val status: String = "",
    val service: String = "",
)

@Serializable
data class ModelAvailabilityResponse(
    val enabled: Map<String, Boolean> = emptyMap(),
    val updatedAt: Double? = null,
    val defaultVideoModel: String = "",
    /** Models under maintenance and what to tell the user. They also read as not enabled. */
    val locked: Map<String, String> = emptyMap(),
)

@Serializable
data class GenerationPricingResponse(
    val videoModels: Map<String, Int> = emptyMap(),
    val videoResolutionMultipliers: Map<String, Int> = emptyMap(),
    val imageModels: Map<String, Map<String, Int>> = emptyMap(),
    val imageUpscale: Map<String, Int> = emptyMap(),
    val novelVideoModels: Map<String, Map<String, Int>> = emptyMap(),
    val videoUpscale: Map<String, Map<String, Int>> = emptyMap(),
    val multiframePer5Seconds: Int = 15,
    val arkCreditsPerYuan: Double = 21.0,
    val arkMinimumCredits: Int = 10,
    val minimaxCreditsPerYuan: Double = 21.0,
    val minimaxMinimumCredits: Int = 10,
    val localVideoPerVideo: Int = 10,
    val creditYuanHint: Double = 0.076,
    val updatedAt: Double? = null,
)

enum class ContractSource(val label: String) {
    REMOTE("云端实时同步"),
    CACHED("本地缓存"),
    BUNDLED("内置兜底契约"),
}

data class CreationContractState(
    val contract: CreationContract,
    val source: ContractSource,
    val availability: ModelAvailabilityResponse? = null,
    val pricing: GenerationPricingResponse? = null,
    val syncedAtEpochMs: Long? = null,
    val lastSyncError: String? = null,
)

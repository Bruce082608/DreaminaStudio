package xyz.dreaminastudio.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentRunScene
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationDraft
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.GenerationPricingResponse
import xyz.dreaminastudio.core.model.ModelAvailabilityResponse
import java.io.File

class CreationEngineTest {

    private lateinit var contract: CreationContract
    private lateinit var pricing: GenerationPricingResponse

    private fun loadBundledContractFile(): File {
        val candidates = listOf(
            File("src/main/assets/creation_contract_fallback.json"),
            File("core/network/src/main/assets/creation_contract_fallback.json"),
        )
        return candidates.firstOrNull { it.isFile }
            ?: error("Could not locate creation_contract_fallback.json from ${File(".").absolutePath}")
    }

    @Before
    fun setUp() {
        val rawJson = loadBundledContractFile().readText(Charsets.UTF_8)
        contract = DreaminaJson.instance.decodeFromString(CreationContract.serializer(), rawJson)
        pricing = GenerationPricingResponse(
            videoModels = mapOf(
                "seedance2.5" to 130,
                "seedance2.0" to 15,
                "seedance2.0fast" to 10,
                "seedance2.0_vip" to 70,
                "seedance2.0fast_vip" to 45,
                "seedance2.0mini" to 30,
            ),
            videoResolutionMultipliers = mapOf(
                "480p" to 1,
                "720p" to 1,
                "1080p" to 2,
                "4k" to 4,
            ),
            imageModels = mapOf(
                "4.6" to mapOf("2k" to 3, "4k" to 6),
                "4.7" to mapOf("2k" to 3, "4k" to 6),
                "5.0" to mapOf("2k" to 4, "4k" to 8),
                "5.0Pro" to mapOf("1.5k" to 6, "2k" to 8, "4k" to 16),
                "5.5" to mapOf("1.5k" to 4, "2k" to 6),
            ),
            imageUpscale = mapOf("2k" to 2, "4k" to 6, "8k" to 12),
            novelVideoModels = mapOf(
                "novel_seedance2.5" to mapOf("480p" to 80, "720p" to 130, "1080p" to 420, "4k" to 645),
                "novel_seedance2.5_flash" to mapOf("480p" to 60, "720p" to 125),
                "novel_seedance2.5_draft" to mapOf("480p" to 60),
                "novel_seedance2.5_final" to mapOf("1080p" to 420),
                "novel_seedance2.0_vip" to mapOf("480p" to 40, "720p" to 70, "1080p" to 165, "4k" to 400),
                "novel_wan3.0" to mapOf("480p" to 45, "720p" to 90, "1080p" to 215),
            ),
            videoUpscale = mapOf(
                "fast" to mapOf("720p" to 2, "1080p" to 2, "2k" to 4, "4k" to 8),
                "standard" to mapOf("720p" to 4, "1080p" to 4, "2k" to 8),
                "cinema" to mapOf("720p" to 8, "1080p" to 8, "2k" to 16, "4k" to 32),
            ),
            multiframePer5Seconds = 15,
            arkCreditsPerYuan = 21.0,
            arkMinimumCredits = 10,
            minimaxCreditsPerYuan = 21.0,
            minimaxMinimumCredits = 10,
            localVideoPerVideo = 10,
            creditYuanHint = 0.076,
        )
    }

    // ------------------------------------------------------------------
    // All 8 task validations
    // ------------------------------------------------------------------

    @Test
    fun `validates text2video drafts`() {
        val valid = CreationDraft(
            taskType = "text2video",
            prompt = "A neon rainy alley",
            model = "seedance2.0fast",
            ratio = "16:9",
            resolution = "720p",
            duration = 5,
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, valid))

        val missingPrompt = valid.copy(prompt = "   ")
        assertTrue(CreationEngine.validateGenerationDraft(contract, missingPrompt).isNotEmpty())

        val badDuration = valid.copy(duration = 20)
        assertTrue(CreationEngine.validateGenerationDraft(contract, badDuration).isNotEmpty())

        val missingRequiredRatio = valid.copy(model = "novel_happyhorse1.1", ratio = "", duration = 5)
        assertTrue(CreationEngine.validateGenerationDraft(contract, missingRequiredRatio).isNotEmpty())
    }

    @Test
    fun `validates image2video drafts`() {
        val valid = CreationDraft(
            taskType = "image2video",
            prompt = "Camera pans slowly",
            model = "seedance2.0_vip",
            ratio = "",
            resolution = "1080p",
            duration = 5,
            imageCount = 1,
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, valid))

        assertTrue(
            CreationEngine.validateGenerationDraft(contract, valid.copy(imageCount = 0)).isNotEmpty(),
        )
        assertTrue(
            CreationEngine.validateGenerationDraft(contract, valid.copy(imageCount = 2)).isNotEmpty(),
        )
    }

    @Test
    fun `validates multimodal2video drafts including ark and minimax video duration limits`() {
        val valid = CreationDraft(
            taskType = "multimodal2video",
            prompt = "",
            model = "seedance2.5",
            ratio = "16:9",
            resolution = "720p",
            duration = 6,
            audioCount = 1,
        )
        // seedance2.5 has requiresVisual = false, so audio-only is allowed
        assertEquals("", CreationEngine.validateGenerationDraft(contract, valid))

        // default model requires visual
        val defaultAudioOnly = valid.copy(model = "seedance2.0_vip")
        assertTrue(CreationEngine.validateGenerationDraft(contract, defaultAudioOnly).isNotEmpty())

        // Ark reference video duration validation
        val arkValid = CreationDraft(
            taskType = "multimodal2video",
            model = "ark_seedance2.0",
            ratio = "16:9",
            resolution = "720p",
            duration = 5,
            imageCount = 1,
            videoCount = 2,
            referenceVideoDurations = listOf(5.0, 8.0),
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, arkValid))

        val arkTooLong = arkValid.copy(referenceVideoDurations = listOf(8.0, 8.0))
        assertTrue(CreationEngine.validateGenerationDraft(contract, arkTooLong).contains("15 秒"))

        val minimaxTooShort = arkValid.copy(
            model = "minimax_h3",
            resolution = "768p",
            referenceVideoDurations = listOf(1.5, 4.0),
        )
        assertTrue(CreationEngine.validateGenerationDraft(contract, minimaxTooShort).contains("2-15 秒"))
    }

    @Test
    fun `validates frames2video drafts`() {
        val valid = CreationDraft(
            taskType = "frames2video",
            prompt = "",
            model = "seedance2.0_vip",
            ratio = "",
            resolution = "720p",
            duration = 5,
            imageCount = 2,
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, valid))
        assertTrue(
            CreationEngine.validateGenerationDraft(contract, valid.copy(imageCount = 1)).contains("首帧与尾帧"),
        )
    }

    @Test
    fun `validates multiframe2video drafts for 2 images and 3+ images`() {
        val twoImages = CreationDraft(
            taskType = "multiframe2video",
            prompt = "Smooth morph",
            model = "",
            ratio = "",
            resolution = "720p",
            imageCount = 2,
            transitionDurations = listOf(3.0),
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, twoImages))

        assertTrue(
            CreationEngine.validateGenerationDraft(contract, twoImages.copy(prompt = "")).contains("提示词"),
        )
        assertTrue(
            CreationEngine.validateGenerationDraft(
                contract,
                twoImages.copy(transitionDurations = listOf(1.5)),
            ).contains("不少于 2 秒"),
        )

        val threeImages = CreationDraft(
            taskType = "multiframe2video",
            model = "",
            ratio = "",
            resolution = "1080p",
            imageCount = 3,
            transitionPrompts = listOf("Cut 1", "Cut 2"),
            transitionDurations = listOf(3.0, 4.0),
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, threeImages))

        assertTrue(
            CreationEngine.validateGenerationDraft(
                contract,
                threeImages.copy(transitionPrompts = listOf("Cut 1", "   ")),
            ).contains("2 条转场提示词"),
        )
    }

    @Test
    fun `validates text2image drafts including custom size limits and novel model restrictions`() {
        val valid = CreationDraft(
            taskType = "text2image",
            prompt = "Cyberpunk cat",
            model = "5.0",
            ratio = "16:9",
            resolution = "2k",
            generateNum = 4,
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, valid))

        val validCustom = valid.copy(ratio = "", width = 1024, height = 1024)
        assertEquals("", CreationEngine.validateGenerationDraft(contract, validCustom))

        val tooManyPixels = valid.copy(ratio = "", width = 3072, height = 3072)
        assertTrue(CreationEngine.validateGenerationDraft(contract, tooManyPixels).contains("总像素"))

        val novelCustomSize = valid.copy(model = "5.5", ratio = "", width = 1024, height = 1024)
        assertTrue(CreationEngine.validateGenerationDraft(contract, novelCustomSize).contains("不支持自定义宽高"))

        val novelGenNumTooHigh = valid.copy(model = "5.5", ratio = "16:9", resolution = "2k", generateNum = 5)
        assertTrue(CreationEngine.validateGenerationDraft(contract, novelGenNumTooHigh).contains("1-4"))
    }

    @Test
    fun `validates image2image and image_upscale drafts`() {
        val img2img = CreationDraft(
            taskType = "image2image",
            prompt = "Oil painting style",
            model = "5.0",
            ratio = "1:1",
            resolution = "2k",
            generateNum = 2,
            imageCount = 3,
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, img2img))
        assertTrue(CreationEngine.validateGenerationDraft(contract, img2img.copy(imageCount = 0)).isNotEmpty())

        val upscale = CreationDraft(
            taskType = "image_upscale",
            prompt = "",
            model = "",
            ratio = "",
            resolution = "4k",
            imageCount = 1,
        )
        assertEquals("", CreationEngine.validateGenerationDraft(contract, upscale))
        assertTrue(
            CreationEngine.validateGenerationDraft(contract, upscale.copy(resolution = "1080p")).isNotEmpty(),
        )
    }

    // ------------------------------------------------------------------
    // Exact integer pricing formulas
    // ------------------------------------------------------------------

    @Test
    fun `ark integer token pricing matches backend billing bit-for-bit`() {
        // 5s, 720p (1280x720), 16:9, unit=46, 21.0 credits/yuan => ceil(10681835520000 / 102400000000) = 105
        val noInputCost = CreationEngine.calculateArkCreditCost(
            contract = contract,
            model = "ark_seedance2.0",
            resolution = "720p",
            ratio = "16:9",
            duration = 5,
            inputVideoSeconds = 0.0,
            pricing = pricing,
        )
        assertEquals(105, noInputCost)

        // With 2.5s input video => billed = 5 + max(3, 4) = 9s, unit=28 => ceil(11703582720000 / 102400000000) = 115
        val withInputCost = CreationEngine.calculateArkCreditCost(
            contract = contract,
            model = "ark_seedance2.0",
            resolution = "720p",
            ratio = "16:9",
            duration = 5,
            inputVideoSeconds = 2.5,
            pricing = pricing,
        )
        assertEquals(115, withInputCost)

        // Minimum credits floor
        val floored = CreationEngine.calculateArkCreditCost(
            contract = contract,
            model = "ark_seedance2.0_mini",
            resolution = "480p",
            ratio = "9:16",
            duration = 4,
            inputVideoSeconds = 0.0,
            pricing = pricing.copy(arkCreditsPerYuan = 1.0, arkMinimumCredits = 10),
        )
        assertEquals(10, floored)
    }

    @Test
    fun `minimax fen pricing matches backend billing bit-for-bit`() {
        // minimax_h3 768p: (50, 50, 20), freeImages=5
        // duration=6, inputVideo=2.2s (->3s), images=7 (2 billable): 300 + 150 + 40 = 490 fen => ceil(490*2100/10000) = 103
        val cost1 = CreationEngine.calculateMinimaxCreditCost(
            contract = contract,
            model = "minimax_h3",
            resolution = "768p",
            duration = 6,
            inputVideoSeconds = 2.2,
            imageCount = 7,
            pricing = pricing,
        )
        assertEquals(103, cost1)

        // minimax_h3_max 768p: (50, 97, 50), freeImages=2
        // duration=5, inputVideo=0, images=4 (2 billable): 250 + 100 = 350 fen => ceil(350*2100/10000) = 74
        val cost2 = CreationEngine.calculateMinimaxCreditCost(
            contract = contract,
            model = "minimax_h3_max",
            resolution = "768p",
            duration = 5,
            inputVideoSeconds = 0.0,
            imageCount = 4,
            pricing = pricing,
        )
        assertEquals(74, cost2)
    }

    @Test
    fun `novel linear seconds pricing matches backend billing`() {
        val draft = CreationDraft(
            taskType = "text2video",
            prompt = "Test",
            model = "novel_seedance2.5",
            ratio = "16:9",
            resolution = "1080p",
            duration = 7,
        )
        // 420 * 7 / 5 = 588
        assertEquals(588, CreationEngine.calculateTaskCreditCost(contract, draft, pricing))

        // Non-multiple of 5: pricePer5=13, 4s => ceil(52/5) = 11
        val customPricing = pricing.copy(
            novelVideoModels = mapOf("novel_seedance2.5_draft" to mapOf("480p" to 13)),
        )
        assertEquals(
            11,
            CreationEngine.calculateNovelVideoCreditCost("novel_seedance2.5_draft", "480p", 4.0, customPricing),
        )
    }

    @Test
    fun `standard 5s block pricing and multiframe pricing match backend billing`() {
        val standard6s = CreationDraft(
            taskType = "text2video",
            prompt = "Test",
            model = "seedance2.0fast",
            ratio = "16:9",
            resolution = "720p",
            duration = 6,
        )
        // ceil(6/5)=2 blocks * 10 * 1 = 20
        assertEquals(20, CreationEngine.calculateTaskCreditCost(contract, standard6s, pricing))

        val vip11s1080p = standard6s.copy(model = "seedance2.0_vip", resolution = "1080p", duration = 11)
        // ceil(11/5)=3 blocks * 70 * 2 = 420
        assertEquals(420, CreationEngine.calculateTaskCreditCost(contract, vip11s1080p, pricing))

        val multiframeExact5s = CreationDraft(
            taskType = "multiframe2video",
            resolution = "1080p",
            imageCount = 3,
            transitionPrompts = listOf("a", "b"),
            transitionDurations = listOf(2.5, 2.5),
        )
        // total=5.0s -> 1 block * 15 * 2 = 30
        assertEquals(30, CreationEngine.calculateTaskCreditCost(contract, multiframeExact5s, pricing))

        val multiframe55s = multiframeExact5s.copy(transitionDurations = listOf(2.5, 3.0))
        // total=5.5s -> 2 blocks * 15 * 2 = 60
        assertEquals(60, CreationEngine.calculateTaskCreditCost(contract, multiframe55s, pricing))
    }

    // ------------------------------------------------------------------
    // Follow-up eligibility & pricing
    // ------------------------------------------------------------------

    @Test
    fun `canFinalizeRun and canUpscaleRun respect model, expiry, resolution, and availability`() {
        val nowSeconds = 1_700_000_000.0
        val draftRun = AgentRun(
            id = "run-draft",
            status = "completed",
            jimengModel = "novel_seedance2.5_draft",
            resolution = "480p",
            duration = 6,
            mediaType = "video",
            createdAt = nowSeconds - 3600.0,
        )
        val availabilityEnabled = ModelAvailabilityResponse(
            enabled = mapOf(
                "novel_seedance2.5_final" to true,
                "novel_video_upscale" to true,
            ),
        )
        val availabilityDisabled = ModelAvailabilityResponse(
            enabled = mapOf(
                "novel_seedance2.5_final" to false,
                "novel_video_upscale" to false,
            ),
        )

        assertTrue(CreationEngine.canFinalizeRun(contract, draftRun, availabilityEnabled, nowSeconds))
        assertFalse(CreationEngine.canFinalizeRun(contract, draftRun, availabilityDisabled, nowSeconds))

        // Expired (> 7 days - 1 hour)
        val expiredRun = draftRun.copy(createdAt = nowSeconds - (7 * 24 * 3600.0))
        assertFalse(CreationEngine.canFinalizeRun(contract, expiredRun, availabilityEnabled, nowSeconds))

        // Upscale targets for 720p source
        val run720p = draftRun.copy(jimengModel = "seedance2.0", resolution = "720p")
        assertTrue(CreationEngine.canUpscaleRun(contract, run720p, availabilityEnabled))
        assertFalse(CreationEngine.canUpscaleRun(contract, run720p, availabilityDisabled))
        assertEquals(
            listOf("1080p", "2k", "4k"),
            CreationEngine.getRunUpscaleTargets(contract, run720p, mode = "fast", pricing = pricing),
        )
        assertEquals(
            listOf("1080p", "2k"),
            CreationEngine.getRunUpscaleTargets(contract, run720p, mode = "standard", pricing = pricing),
        )

        // 4k video cannot upscale further
        val run4k = run720p.copy(resolution = "4k")
        assertFalse(CreationEngine.canUpscaleRun(contract, run4k, availabilityEnabled))

        // Follow-up credit quotes
        // finalize 6s at 1080p (420/5s): ceil(420*6/5) = 504
        assertEquals(
            504,
            CreationEngine.calculateFollowUpCreditCost(contract, draftRun, kind = "finalize", pricing = pricing),
        )
        // upscale 6s to 2k cinema (16/s): 16 * 6 = 96
        assertEquals(
            96,
            CreationEngine.calculateFollowUpCreditCost(
                contract,
                run720p,
                kind = "upscale",
                resolution = "2k",
                mode = "cinema",
                pricing = pricing,
            ),
        )
    }

    @Test
    fun `extracts media urls and computes live progress accurately`() {
        val imageRun = AgentRun(
            id = "img-1",
            status = "completed",
            taskType = "text2image",
            mediaType = "image",
            finalVideoUrl = "/api/outputs/img-1/0.png",
            scenes = listOf(
                AgentRunScene(
                    id = "s1",
                    mediaType = "image",
                    mediaUrls = listOf("/api/outputs/img-1/0.png", "/api/outputs/img-1/1.png"),
                ),
            ),
        )
        assertEquals("/api/outputs/img-1/0.png", CreationEngine.resolvePrimaryPreviewUrl(imageRun))
        assertEquals(
            listOf("/api/outputs/img-1/0.png", "/api/outputs/img-1/1.png"),
            CreationEngine.resolveAllMediaUrls(imageRun),
        )
        assertFalse(CreationEngine.isInFlightRun(imageRun))

        val activeRun = AgentRun(
            id = "vid-1",
            status = "generating",
            stage = "generating",
            progress = 10,
            generationStartedAt = 1_000.0,
            expectedGenerationSeconds = 100,
        )
        assertTrue(CreationEngine.isInFlightRun(activeRun))
        val progressHalfway = CreationEngine.computeLiveProgress(activeRun, nowEpochMs = 1_050_000L)
        assertTrue(progressHalfway in 45f..70f)
        val progressAtExpected = CreationEngine.computeLiveProgress(activeRun, nowEpochMs = 1_100_000L)
        assertEquals(90f, progressAtExpected, 0.01f)
        val progressPastExpected = CreationEngine.computeLiveProgress(activeRun, nowEpochMs = 1_500_000L)
        assertTrue(progressPastExpected > 90f && progressPastExpected <= 99f)
        assertNull(CreationEngine.resolvePrimaryPreviewUrl(activeRun))
    }
}

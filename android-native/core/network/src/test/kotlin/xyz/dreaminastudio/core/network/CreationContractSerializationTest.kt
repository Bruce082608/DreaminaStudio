package xyz.dreaminastudio.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.CreationContract
import java.io.File

class CreationContractSerializationTest {

    private fun loadBundledContractFile(): File {
        val candidates = listOf(
            File("src/main/assets/creation_contract_fallback.json"),
            File("core/network/src/main/assets/creation_contract_fallback.json"),
        )
        return candidates.firstOrNull { it.isFile }
            ?: error("Could not locate creation_contract_fallback.json from ${File(".").absolutePath}")
    }

    @Test
    fun `parses bundled fallback creation contract completely`() {
        val rawJson = loadBundledContractFile().readText(Charsets.UTF_8)
        val contract = DreaminaJson.instance.decodeFromString(CreationContract.serializer(), rawJson)

        assertEquals(1, contract.version)
        assertEquals(8, contract.imageRatioOptions.size)
        assertEquals(6, contract.videoRatioOptions.size)

        // Image models
        assertEquals(5, contract.imageModelOptions.size)
        val pro = contract.imageModelOptions.firstOrNull { it.value == "5.0Pro" }
        assertNotNull(pro)
        assertEquals("Seedream 5.0 Pro", pro?.label)
        assertEquals(listOf("1.5k", "2k", "4k"), pro?.resolutions)
        assertEquals(listOf("2k", "4k", "8k"), contract.imageUpscaleResolutions)

        // Custom size limits
        assertEquals(4, contract.customSizeLimits.size)
        val limit4k = contract.customSizeLimits["4k"]
        assertNotNull(limit4k)
        assertEquals(1536, limit4k?.minSide)
        assertEquals(6240, limit4k?.maxSide)
        assertEquals(16_777_216L, limit4k?.maxPixels)

        // Video models & specs
        assertEquals(28, contract.videoModelSpecs.size)
        val seedance25 = contract.videoModelSpecs["seedance2.5"]
        assertNotNull(seedance25)
        assertEquals(listOf("480p", "720p", "1080p"), seedance25?.resolutions)
        assertEquals(4, seedance25?.minDurationSeconds)
        assertEquals(30, seedance25?.maxDurationSeconds)

        assertEquals(listOf("768p", "2k"), contract.videoModelSpecs["minimax_h3"]?.resolutions)
        assertEquals(listOf(3, 15), contract.videoModelSpecs["novel_happyhorse1.1"]?.duration)
        assertEquals(listOf(5, 5), contract.videoModelSpecs["local_wan2.2"]?.duration)

        // Task models & reference limits
        assertEquals(
            setOf("text2video", "image2video", "frames2video", "multimodal2video"),
            contract.videoTaskModels.keys,
        )
        val ref25 = contract.multimodalReferenceLimits["seedance2.5"]
        assertNotNull(ref25)
        assertEquals(30, ref25?.image)
        assertEquals(10, ref25?.video)
        assertEquals(10, ref25?.audio)
        assertEquals(50, ref25?.total)
        assertFalse(ref25?.requiresVisual ?: true)

        assertEquals("5.0", contract.defaultTaskModels["text2image"])
        assertEquals("novel", contract.modelProviders["5.5"])
        assertTrue(contract.ratioRequiredModels.contains("novel_happyhorse1.1"))
        assertEquals("novel_kling4.5_final", contract.novel.finalModelFor("novel_kling4.5_draft"))
        assertEquals(contract.imageModelOptions.map { it.value }, contract.image2imageModels)

        // Novel contract
        assertEquals(listOf(1, 4), contract.novel.generateNumRange)
        assertEquals("novel_seedance2.5_draft", contract.novel.draftModel)
        assertEquals("novel_seedance2.5_final", contract.novel.finalizeModel)
        assertEquals("novel_video_upscale", contract.novel.upscaleModel)
        assertEquals("1080p", contract.novel.finalizeResolution)
        assertEquals(listOf("720p", "1080p", "2k"), contract.novel.upscaleModeTargets["standard"])

        // Ark pricing
        assertEquals(24, contract.arkPricing.fps)
        assertEquals(4, contract.arkPricing.minInputVideoSeconds)
        assertEquals(
            listOf(51, 31),
            contract.arkPricing.tokenPricesYuanPerMillion["ark_seedance2.0"]?.get("1080p"),
        )
        assertEquals(
            listOf(1920, 1080),
            contract.arkPricing.outputPixels["1080p"]?.get("16:9"),
        )

        // MiniMax pricing
        assertEquals(5, contract.minimaxPricing.defaultFreeImages)
        assertEquals(2, contract.minimaxPricing.freeImages["minimax_h3_max"])
        assertEquals(
            listOf(80, 80, 20),
            contract.minimaxPricing.pricesFen["minimax_h3"]?.get("2k"),
        )
    }
}

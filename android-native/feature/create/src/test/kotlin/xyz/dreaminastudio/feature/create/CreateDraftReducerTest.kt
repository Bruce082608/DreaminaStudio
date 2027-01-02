package xyz.dreaminastudio.feature.create

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentTaskType
import xyz.dreaminastudio.core.model.ContractSource
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationContractState
import xyz.dreaminastudio.core.model.CreationDraft
import xyz.dreaminastudio.core.model.CustomSizeLimit
import xyz.dreaminastudio.core.model.GenerationPricingResponse
import xyz.dreaminastudio.core.model.ImageModelOption
import xyz.dreaminastudio.core.model.MediaKind
import xyz.dreaminastudio.core.model.ModelAvailabilityResponse
import xyz.dreaminastudio.core.model.MultimodalReferenceLimit
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.StudioShotDraft
import xyz.dreaminastudio.core.model.StudioShotReference
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import xyz.dreaminastudio.core.model.VideoModelSpec

class CreateDraftReducerTest {

    private fun sampleContract(): CreationContract = CreationContract(
        version = 1,
        imageRatioOptions = listOf("1:1", "16:9", "9:16", "3:4"),
        videoRatioOptions = listOf("16:9", "9:16", "1:1"),
        imageModelOptions = listOf(
            ImageModelOption("5.0", "Seedream 5.0", listOf("2k", "4k")),
            ImageModelOption("5.5", "Seedream 5.5", listOf("1.5k", "2k")),
        ),
        imageUpscaleResolutions = listOf("2k", "4k", "8k"),
        customSizeLimits = mapOf(
            "2k" to CustomSizeLimit(minSide = 768, maxSide = 3072, maxPixels = 4_194_304L),
            "4k" to CustomSizeLimit(minSide = 1536, maxSide = 6240, maxPixels = 16_777_216L),
        ),
        videoModelSpecs = mapOf(
            "seedance2.0fast" to VideoModelSpec(resolutions = listOf("720p"), duration = listOf(4, 15)),
            "seedance2.0_vip" to VideoModelSpec(resolutions = listOf("720p", "1080p", "4k"), duration = listOf(4, 15)),
            "local_wan2.2" to VideoModelSpec(resolutions = listOf("480p"), duration = listOf(5, 5)),
        ),
        videoTaskModels = mapOf(
            "text2video" to listOf("seedance2.0fast", "seedance2.0_vip", "local_wan2.2"),
            "image2video" to listOf("seedance2.0_vip", "local_wan2.2"),
            "frames2video" to listOf("seedance2.0_vip"),
            "multimodal2video" to listOf("seedance2.0_vip"),
        ),
        multimodalReferenceLimits = mapOf(
            "default" to MultimodalReferenceLimit(
                image = 9,
                video = 3,
                audio = 3,
                total = 12,
                requiresVisual = true,
                mediaDuration = listOf(2, 15),
            ),
        ),
        multiframeImageRange = listOf(2, 20),
        multiframeSegmentDurationRange = listOf(1.0, 8.0),
        multiframeMinTotalDuration = 2.0,
        multiframeDefaultSegmentDuration = 3.0,
        generateNumRange = listOf(1, 10),
        image2imageInputRange = listOf(1, 10),
        defaultTaskModels = mapOf(
            "text2image" to "5.0",
            "image2image" to "5.0",
            "image_upscale" to "",
            "text2video" to "seedance2.0fast",
            "image2video" to "seedance2.0_vip",
            "frames2video" to "seedance2.0_vip",
            "multimodal2video" to "seedance2.0_vip",
            "multiframe2video" to "",
        ),
        modelProviders = mapOf(
            "local_wan2.2" to "comfyui",
            "5.5" to "novel",
        ),
        imageModelRatios = mapOf(
            "5.5" to listOf("16:9", "1:1"),
        ),
    )

    private fun sampleContractState(
        availability: ModelAvailabilityResponse? = ModelAvailabilityResponse(
            enabled = mapOf(
                "seedance2.0fast" to true,
                "seedance2.0_vip" to true,
                "local_wan2.2" to true,
                "5.0" to true,
                "5.5" to true,
                "multiframe2video" to true,
                "image_upscale" to true,
            ),
        ),
    ): CreationContractState = CreationContractState(
        contract = sampleContract(),
        source = ContractSource.REMOTE,
        availability = availability,
        pricing = GenerationPricingResponse(
            videoModels = mapOf("seedance2.0fast" to 10, "seedance2.0_vip" to 15),
            videoResolutionMultipliers = mapOf("720p" to 1, "1080p" to 2, "4k" to 4),
            imageModels = mapOf("5.0" to mapOf("2k" to 4, "4k" to 8)),
            imageUpscale = mapOf("2k" to 3, "4k" to 6, "8k" to 12),
            multiframePer5Seconds = 15,
            creditYuanHint = 0.076,
        ),
    )

    private fun uploadedImg(key: String, id: String = "up_$key") = UploadedReferenceItem(
        localKey = key,
        id = id,
        name = "$key.png",
        mediaType = "image",
        uploadProgress = 1f,
        isUploading = false,
    )

    @Test
    fun `submission carries displayed credit maximum or zero if no quote is available`() {
        val ready = CreateDraftReducer.reconcile(
            CreateUiState(
                mediaKind = MediaKind.VIDEO,
                draft = CreationDraft(taskType = AgentTaskType.TEXT2VIDEO.raw, prompt = "海风吹过灯塔"),
                contractState = sampleContractState(),
            ),
        )
        assertEquals(10, ready.estimatedCredits)
        val original = CreateDraftReducer.buildPayload(ready)
        assertEquals(10, original.maxCreditCost)
        assertEquals(0, CreateDraftReducer.buildPayload(ready.copy(estimatedCredits = null)).maxCreditCost)
        val revised = CreateDraftReducer.reconcile(ready.copy(revisedQuote = original.copy(maxCreditCost = 17)))
        assertEquals(17, revised.estimatedCredits)
        assertEquals("≈ ¥1.29", revised.creditYuanText)
        assertEquals(original.copy(maxCreditCost = 17), CreateDraftReducer.buildPayload(revised))
        val edited = CreateDraftReducer.reconcile(revised.copy(draft = revised.draft.copy(prompt = "孤帆远影")))
        assertNull(edited.revisedQuote)
        assertEquals(10, CreateDraftReducer.buildPayload(edited).maxCreditCost)
    }

    @Test
    fun `text2video defaults reconcile cleanly and compute credits`() {
        val initial = CreateUiState(
            mediaKind = MediaKind.VIDEO,
            draft = CreationDraft(taskType = AgentTaskType.TEXT2VIDEO.raw, prompt = "海风吹过灯塔"),
            contractState = sampleContractState(),
        )
        val reconciled = CreateDraftReducer.reconcile(initial)
        assertEquals("seedance2.0fast", reconciled.draft.model)
        assertEquals("720p", reconciled.draft.resolution)
        assertEquals("16:9", reconciled.draft.ratio)
        assertEquals(5, reconciled.draft.duration)
        assertEquals("", reconciled.validationError)
        assertEquals(10, reconciled.estimatedCredits)
        assertEquals("≈ ¥0.76", reconciled.creditYuanText)
    }

    @Test
    fun `the site default replaces the built-in one when it arrives, but never a picked model`() {
        val site = ModelAvailabilityResponse(defaultVideoModel = "seedance2.0_vip")
        val contract = sampleContract()
        val both = contract.copy(
            videoTaskModels = contract.videoTaskModels + ("text2video" to listOf("seedance2.0fast", "seedance2.0_vip")),
        )
        val before = sampleContractState(availability = null).copy(contract = both)
        val opened = CreateDraftReducer.reconcile(
            CreateUiState(draft = CreationDraft(taskType = AgentTaskType.TEXT2VIDEO.raw), contractState = before),
        )
        assertEquals("seedance2.0fast", opened.draft.model)

        val synced = CreateDraftReducer.reconcile(opened.copy(contractState = before.copy(availability = site)))
        assertEquals("seedance2.0_vip", synced.draft.model)

        val picked = CreateDraftReducer.reconcile(
            opened.copy(draft = opened.draft.copy(model = "seedance2.0fast"), autoModel = ""),
        )
        val pickedSynced = CreateDraftReducer.reconcile(picked.copy(contractState = before.copy(availability = site)))
        assertEquals("seedance2.0fast", pickedSynced.draft.model)
    }

    @Test
    fun `comfyui model falls back for non-admin user`() {
        val state = CreateUiState(
            mediaKind = MediaKind.VIDEO,
            draft = CreationDraft(taskType = AgentTaskType.TEXT2VIDEO.raw, model = "local_wan2.2", prompt = "test"),
            contractState = sampleContractState(),
            isAdmin = false,
        )
        val reconciled = CreateDraftReducer.reconcile(state)
        assertEquals("seedance2.0fast", reconciled.draft.model)

        val adminReconciled = CreateDraftReducer.reconcile(state.copy(isAdmin = true))
        assertEquals("local_wan2.2", adminReconciled.draft.model)
    }

    @Test
    fun `frames2video orders slots by frameFirstKey and frameLastKey`() {
        val first = uploadedImg("first")
        val last = uploadedImg("last")
        val state = CreateUiState(
            mediaKind = MediaKind.VIDEO,
            draft = CreationDraft(taskType = AgentTaskType.FRAMES2VIDEO.raw),
            contractState = sampleContractState(),
            imageRefs = listOf(last, first),
            frameFirstKey = "first",
            frameLastKey = "last",
        )
        val reconciled = CreateDraftReducer.reconcile(state)
        assertEquals(listOf("first", "last"), reconciled.imageRefs.map { it.localKey })
        assertEquals("", reconciled.validationError)

        val swapped = CreateDraftReducer.reconcile(
            reconciled.copy(frameFirstKey = "last", frameLastKey = "first"),
        )
        assertEquals(listOf("last", "first"), swapped.imageRefs.map { it.localKey })
    }

    @Test
    fun `multiframe2video syncs segment prompts and durations for 3 images`() {
        val imgs = listOf(uploadedImg("a"), uploadedImg("b"), uploadedImg("c"))
        val state = CreateUiState(
            mediaKind = MediaKind.VIDEO,
            draft = CreationDraft(
                taskType = AgentTaskType.MULTIFRAME2VIDEO.raw,
                transitionPrompts = listOf("推镜", "拉远"),
                transitionDurations = listOf(4.0, 4.0),
            ),
            contractState = sampleContractState(),
            imageRefs = imgs,
        )
        val reconciled = CreateDraftReducer.reconcile(state)
        assertEquals(2, reconciled.draft.transitionPrompts.size)
        assertEquals(listOf(4.0, 4.0), reconciled.draft.transitionDurations)
        assertEquals("", reconciled.validationError)
        // 8s total -> ceil(8/5) = 2 blocks * 15 * 1 = 30
        assertEquals(30, reconciled.estimatedCredits)
    }

    @Test
    fun `custom size clears ratio and builds width height payload`() {
        val state = CreateUiState(
            mediaKind = MediaKind.IMAGE,
            draft = CreationDraft(
                taskType = AgentTaskType.TEXT2IMAGE.raw,
                prompt = "赛博城市夜景",
                model = "5.0",
                resolution = "2k",
                ratio = "16:9",
                width = 1920,
                height = 1080,
                generateNum = 2,
            ),
            contractState = sampleContractState(),
        )
        val reconciled = CreateDraftReducer.reconcile(state)
        assertEquals("", reconciled.draft.ratio)
        assertEquals(1920, reconciled.draft.width)
        assertEquals(1080, reconciled.draft.height)
        assertEquals("", reconciled.validationError)
        assertEquals(8, reconciled.estimatedCredits)

        val payload = CreateDraftReducer.buildPayload(reconciled)
        assertEquals("", payload.ratio)
        assertEquals(1920, payload.width)
        assertEquals(1080, payload.height)
        assertEquals(2, payload.generateNum)
    }

    @Test
    fun `novel image model clears custom size`() {
        val state = CreateUiState(
            mediaKind = MediaKind.IMAGE,
            draft = CreationDraft(
                taskType = AgentTaskType.TEXT2IMAGE.raw,
                prompt = "极简静物",
                model = "5.5",
                resolution = "2k",
                width = 1920,
                height = 1080,
            ),
            contractState = sampleContractState(),
        )
        val reconciled = CreateDraftReducer.reconcile(state)
        assertNull(reconciled.draft.width)
        assertNull(reconciled.draft.height)
        assertTrue(reconciled.draft.ratio.isNotEmpty())
    }

    @Test
    fun `applyRemix restores taskType parameters and references`() {
        val initial = CreateDraftReducer.reconcile(
            CreateUiState(contractState = sampleContractState()),
        )
        val run = AgentRun(
            id = "run_123",
            taskType = AgentTaskType.IMAGE2IMAGE.raw,
            mediaType = "image",
            idea = "水彩手绘质感",
            jimengModel = "5.0",
            ratio = "3:4",
            resolution = "4k",
            generateNum = 3,
            imageIds = listOf("img_id_1"),
            imageNames = listOf("ref1.png"),
            folderKey = "folder:project_a",
        )
        val remixed = CreateDraftReducer.applyRemix(initial, run)
        assertEquals(MediaKind.IMAGE, remixed.mediaKind)
        assertEquals(AgentTaskType.IMAGE2IMAGE.raw, remixed.draft.taskType)
        assertEquals("水彩手绘质感", remixed.draft.prompt)
        assertEquals("5.0", remixed.draft.model)
        assertEquals("3:4", remixed.draft.ratio)
        assertEquals("4k", remixed.draft.resolution)
        assertEquals(3, remixed.draft.generateNum)
        assertEquals("folder:project_a", remixed.draft.folderKey)
        assertEquals(1, remixed.imageRefs.size)
        assertEquals("img_id_1", remixed.imageRefs.first().id)
        assertEquals("", remixed.validationError)
        assertNotNull(remixed.estimatedCredits)
        assertFalse(remixed.isSubmitting)
    }

    @Test
    fun `multimodal payload includes imageRoles and unfiled folderKey normalizes to empty`() {
        val state = CreateDraftReducer.reconcile(
            CreateUiState(
                mediaKind = MediaKind.VIDEO,
                draft = CreationDraft(
                    taskType = AgentTaskType.MULTIMODAL2VIDEO.raw,
                    prompt = "@图1 穿过霓虹街道",
                    folderKey = "folder:unfiled",
                ),
                contractState = sampleContractState(),
                imageRefs = listOf(uploadedImg("m1")),
                unfiledKey = "folder:unfiled",
            ),
        )
        val payload = CreateDraftReducer.buildPayload(state)
        assertEquals(listOf("图1"), payload.imageRoles)
        assertEquals(listOf("up_m1"), payload.imageIds)
        assertEquals("", payload.folderKey)
    }

    @Test
    fun `offline history summary cannot replace a draft or discard a partial upload`() {
        val initial = CreateDraftReducer.reconcile(CreateUiState(
            contractState = sampleContractState(),
            draft = CreationDraft(taskType = AgentTaskType.FRAMES2VIDEO.raw, prompt = "保留当前创作"),
            imageRefs = listOf(uploadedImg("a"), uploadedImg("b").copy(id = null, isUploading = true)),
        ))
        val summary = AgentRun(
            id = "history",
            summaryOnly = true,
            taskType = AgentTaskType.MULTIMODAL2VIDEO.raw,
            idea = "@图1 挥手",
        )
        val blocked = CreateDraftReducer.applyRemix(initial, summary)
        assertEquals(initial.draft, blocked.draft)
        assertEquals(initial.imageRefs, blocked.imageRefs)
        assertTrue(blocked.isUploadingAny)

        val detail = summary.copy(summaryOnly = false, imageIds = listOf("actor"), imageRoles = listOf("图1"))
        val loaded = CreateDraftReducer.applyRemix(initial, detail)
        assertTrue(loaded.canSubmit)
        assertEquals(summary.idea, loaded.draft.prompt)
        assertEquals(listOf("actor"), CreateDraftReducer.buildPayload(loaded).imageIds)
    }

    @Test
    fun `remix preserves role to upload bindings instead of rebinding numeric names by position`() {
        val run = AgentRun(
            id = "run_with_roles",
            taskType = AgentTaskType.MULTIMODAL2VIDEO.raw,
            idea = "@图2 将书递给 @图1",
            imageNames = listOf("a.png", "b.png"),
            imageIds = listOf("a", "b"),
            imageRoles = listOf("图2", "图1"),
        )
        val remixed = CreateDraftReducer.applyRemix(CreateUiState(contractState = sampleContractState()), run)
        assertTrue(remixed.canSubmit)
        val payload = CreateDraftReducer.buildPayload(remixed)
        assertEquals(run.idea, payload.idea)
        assertEquals(run.imageIds, payload.imageIds)
        assertEquals(run.imageRoles, payload.imageRoles)
    }

    @Test
    fun `director shot opened for editing preserves custom roles from references and draft`() {
        val initial = CreateUiState(contractState = sampleContractState())
        val draft = StudioShotDraft(
            taskType = AgentTaskType.MULTIMODAL2VIDEO.raw,
            idea = "@主角 向 @配角 挥手",
            imageIds = listOf("a", "b"),
            imageRoles = listOf("主角", "配角"),
        )
        val shot = StudioPlanShot(
            draft = draft,
            references = listOf(
                StudioShotReference(id = "a", name = "actor.png", role = "主角"),
                StudioShotReference(id = "b", name = "other.png", role = "配角"),
            ),
        )
        for (source in listOf(shot, shot.copy(references = emptyList()), shot.copy(draft = null,
            taskType = draft.taskType, prompt = draft.idea))) {
            val restored = CreateDraftReducer.applyDirectorShot(initial, source)
            assertTrue(restored.canSubmit)
            val payload = CreateDraftReducer.buildPayload(restored)
            assertEquals(draft.imageIds, payload.imageIds)
            assertEquals(draft.imageRoles, payload.imageRoles)
        }
    }

    @Test
    fun `removing a failed first image cannot redirect the second mention to the third image`() {
        val draft = CreationDraft(taskType = AgentTaskType.MULTIMODAL2VIDEO.raw, prompt = "@图2 走进画面")
        val partial = CreateDraftReducer.reconcile(CreateUiState(
            contractState = sampleContractState(),
            draft = draft,
            imageRefs = listOf(uploadedImg("a").copy(id = null, error = "离线"), uploadedImg("b"), uploadedImg("c")),
        ))
        assertFalse(partial.canSubmit)
        val removed = CreateDraftReducer.reconcile(partial.copy(imageRefs = partial.imageRefs.drop(1)))
        assertTrue(removed.canSubmit)
        val payload = CreateDraftReducer.buildPayload(removed)
        assertEquals("up_b", payload.imageRoles.zip(payload.imageIds).toMap()["图2"])
    }

    @Test
    fun `explicit mentions and positional aliases cannot change targets during removal`() {
        val original = CreateDraftReducer.reconcile(CreateUiState(
            contractState = sampleContractState(),
            draft = CreationDraft(taskType = AgentTaskType.MULTIMODAL2VIDEO.raw),
            imageRefs = listOf(
                uploadedImg("a").copy(imageRole = "主角"),
                uploadedImg("b").copy(id = null, error = "离线"),
                uploadedImg("c").copy(imageRole = "图20"),
            ),
            videoRefs = listOf(uploadedImg("v").copy(mediaType = "video")),
            audioRefs = listOf(uploadedImg("s").copy(mediaType = "audio")),
        ))
        fun remove(prompt: String, key: String): CreateUiState {
            val state = original.copy(draft = original.draft.copy(prompt = prompt))
            return CreateDraftReducer.editReferences(state, state.copy(
                imageRefs = state.imageRefs.filterNot { it.localKey == key },
                videoRefs = state.videoRefs.filterNot { it.localKey == key },
                audioRefs = state.audioRefs.filterNot { it.localKey == key },
            ))
        }
        for ((key, tag) in listOf("b" to "图2", "a" to "主角", "c" to "图20", "v" to "视频1",
            "s" to "音频1", "a" to "图片2", "a" to "image_file_2")) {
            val text = "@${tag}走进画面"
            val blocked = remove(text, key)
            assertEquals(original.imageRefs, blocked.imageRefs)
            assertEquals(original.videoRefs, blocked.videoRefs)
            assertEquals(original.audioRefs, blocked.audioRefs)
            assertEquals(text, blocked.draft.prompt)
            assertTrue(blocked.submitError.orEmpty().contains("@$tag"))
        }
        val accepted = CreateDraftReducer.reconcile(remove("@图20 跟随 @主角，运镜参考 @视频1", "b"))
        assertTrue(accepted.canSubmit)
        val payload = CreateDraftReducer.buildPayload(accepted)
        assertEquals(listOf("主角", "图20"), payload.imageRoles)
        assertEquals(listOf("up_a", "up_c"), payload.imageIds)
        assertEquals(listOf("up_v"), payload.videoIds)
        assertEquals(listOf("up_s"), payload.audioIds)
        assertTrue(remove("@图20 @视频2 @音频2", "v").videoRefs.isEmpty())
    }

    @Test
    fun `role bindings survive reordering a partial upload and retrying it`() {
        val partial = CreateDraftReducer.reconcile(CreateUiState(
            contractState = sampleContractState(),
            draft = CreationDraft(taskType = AgentTaskType.MULTIMODAL2VIDEO.raw, prompt = "@图2走向 @同伴"),
            imageRefs = listOf(uploadedImg("a").copy(imageRole = "同伴"), uploadedImg("b").copy(id = null, isUploading = true)),
        ))
        val moved = CreateDraftReducer.editReferences(partial, partial.copy(imageRefs = partial.imageRefs.reversed()))
        assertFalse(moved.canSubmit)
        val retried = CreateDraftReducer.reconcile(moved.copy(imageRefs = moved.imageRefs.map {
            if (it.localKey == "b") it.copy(id = "up_b", isUploading = false) else it
        }))
        assertTrue(retried.canSubmit)
        val payload = CreateDraftReducer.buildPayload(retried)
        assertEquals(listOf("图2", "同伴"), payload.imageRoles)
        assertEquals(listOf("up_b", "up_a"), payload.imageIds)
        assertEquals(partial.draft.prompt, payload.idea)
        val noPrompt = retried.copy(draft = retried.draft.copy(prompt = ""))
        val cleared = CreateDraftReducer.editReferences(noPrompt, noPrompt.copy(imageRefs = emptyList()))
        assertTrue(cleared.imageRefs.isEmpty())
    }

    @Test
    fun `applyDirectorShot maps shot fields and filters ready references`() {
        val initial = CreateDraftReducer.reconcile(
            CreateUiState(contractState = sampleContractState()),
        )
        val shot = StudioPlanShot(
            index = 1,
            title = "雨夜霓虹追逐",
            taskType = AgentTaskType.MULTIMODAL2VIDEO.raw,
            mediaType = "video",
            prompt = "@图1 在雨夜街头奔跑",
            model = "seedance2.0_vip",
            resolution = "1080p",
            duration = 8,
            ratio = "9:16",
            generateNum = 1,
            references = listOf(
                StudioShotReference(
                    id = "ref_img_ready",
                    mediaType = "image",
                    name = "主角定妆.png",
                    pending = false,
                ),
                StudioShotReference(
                    id = "ref_img_pending",
                    mediaType = "image",
                    name = "待生成尾帧.png",
                    pending = true,
                ),
                StudioShotReference(
                    id = "",
                    mediaType = "image",
                    name = "空白引用",
                    pending = false,
                ),
                StudioShotReference(
                    id = "ref_vid_ready",
                    mediaType = "video",
                    name = "运镜参考.mp4",
                    pending = false,
                ),
                StudioShotReference(
                    id = "ref_aud_ready",
                    mediaType = "audio",
                    name = "雨声环境音.mp3",
                    pending = false,
                ),
            ),
            draft = StudioShotDraft(
                taskType = AgentTaskType.MULTIMODAL2VIDEO.raw,
                idea = "@图1 在雨夜街头奔跑，霓虹反光",
                duration = 8,
                ratio = "9:16",
                jimengModel = "seedance2.0_vip",
                resolution = "1080p",
                folderKey = "folder:director_proj",
            ),
        )

        val mapped = CreateDraftReducer.applyDirectorShot(initial, shot)
        assertEquals(MediaKind.VIDEO, mapped.mediaKind)
        assertEquals(AgentTaskType.MULTIMODAL2VIDEO.raw, mapped.draft.taskType)
        assertEquals("@图1 在雨夜街头奔跑，霓虹反光", mapped.draft.prompt)
        assertEquals("seedance2.0_vip", mapped.draft.model)
        assertEquals("9:16", mapped.draft.ratio)
        assertEquals("1080p", mapped.draft.resolution)
        assertEquals(8, mapped.draft.duration)
        assertEquals("folder:director_proj", mapped.draft.folderKey)
        assertEquals(1, mapped.imageRefs.size)
        assertEquals("ref_img_ready", mapped.imageRefs.first().id)
        assertEquals("主角定妆.png", mapped.imageRefs.first().name)
        assertEquals("image", mapped.imageRefs.first().mediaType)
        assertEquals(1f, mapped.imageRefs.first().uploadProgress)
        assertFalse(mapped.imageRefs.first().isUploading)
        assertEquals(1, mapped.videoRefs.size)
        assertEquals("ref_vid_ready", mapped.videoRefs.first().id)
        assertEquals(1, mapped.audioRefs.size)
        assertEquals("ref_aud_ready", mapped.audioRefs.first().id)
        assertEquals("", mapped.validationError)
        assertEquals("已载入分镜「雨夜霓虹追逐」到创作台", mapped.bannerMessage)
    }

    @Test
    fun `applyDirectorShot handles image shot without draft`() {
        val initial = CreateDraftReducer.reconcile(
            CreateUiState(contractState = sampleContractState()),
        )
        val shot = StudioPlanShot(
            index = 0,
            title = "角色设定图",
            taskType = AgentTaskType.TEXT2IMAGE.raw,
            mediaType = "image",
            prompt = "赛博侦探全身像，电影布光",
            model = "5.0",
            resolution = "4k",
            ratio = "3:4",
            generateNum = 4,
            draft = null,
        )

        val mapped = CreateDraftReducer.applyDirectorShot(initial, shot)
        assertEquals(MediaKind.IMAGE, mapped.mediaKind)
        assertEquals(AgentTaskType.TEXT2IMAGE.raw, mapped.draft.taskType)
        assertEquals("赛博侦探全身像，电影布光", mapped.draft.prompt)
        assertEquals("5.0", mapped.draft.model)
        assertEquals("3:4", mapped.draft.ratio)
        assertEquals("4k", mapped.draft.resolution)
        assertEquals(4, mapped.draft.generateNum)
        assertNull(mapped.draft.duration)
        assertTrue(mapped.imageRefs.isEmpty())
        assertEquals("", mapped.validationError)
    }
}

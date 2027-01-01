package xyz.dreaminastudio.feature.tasks

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.AgentQueueInfo
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentRunScene
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.HistoryGroup
import xyz.dreaminastudio.core.model.ImageModelOption
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.SessionState

class TasksFilterEngineTest {
    @Test
    fun `token rotation keeps paginated history but offline recovery reloads it`() {
        val user = PublicUser("alice", "Alice", "alice@example.test")
        val session = SessionState.Authenticated("first", user)
        assertTrue(TasksFilterEngine.needsHistoryReload(null, session))
        assertFalse(TasksFilterEngine.needsHistoryReload(session, session.copy(token = "second")))
        assertFalse(TasksFilterEngine.needsHistoryReload(session, session.copy(user = user.copy(creditBalance = 99))))
        assertTrue(TasksFilterEngine.needsHistoryReload(session.copy(offlineDegraded = true), session))
        assertTrue(TasksFilterEngine.needsHistoryReload(session, session.copy(user = user.copy(id = "bob"))))
        assertFalse(TasksFilterEngine.needsHistoryReload(session, null))
    }


    @Test
    fun `follow ups cap each charge at the visible quote`() {
        val state = FollowUpSheetState(
            run = AgentRun(id = "source"),
            kind = FollowUpKind.UPSCALE,
            selectedResolution = "1080p",
            selectedMode = "fast",
        )
        assertEquals(0, state.payload().maxCreditCost)
        val quoted = state.copy(quoteCredits = 21)
        assertEquals(state.payload().copy(maxCreditCost = 21), quoted.payload())
        assertEquals(21, quoted.copy(kind = FollowUpKind.FINALIZE).payload().maxCreditCost)
    }

    private val contract = CreationContract(
        imageModelOptions = listOf(
            ImageModelOption(value = "5.0", label = "Seedream 5.0", resolutions = listOf("2k", "4k")),
        ),
    )

    @Test
    fun `splitAndFilterRuns separates inFlight and deduplicates preferring detailed run`() {
        val inFlight = AgentRun(
            id = "run-live",
            status = "generating",
            idea = "赛博雨夜",
            createdAt = 300.0,
        )
        val completedDetailed = AgentRun(
            id = "run-1",
            status = "completed",
            creationMode = "single",
            taskType = "text2video",
            jimengModel = "seedance2.0",
            idea = "山巅日出云海",
            createdAt = 200.0,
            summaryOnly = false,
            finalVideoUrl = "/api/outputs/run-1/out.mp4",
        )
        val completedSummaryDuplicate = completedDetailed.copy(
            summaryOnly = true,
            finalVideoUrl = null,
            previewUrl = "/api/thumbs/run-1.jpg",
        )
        val directorRun = AgentRun(
            id = "run-2",
            status = "completed",
            creationMode = "director",
            taskType = "text2video",
            idea = "科幻短片分镜",
            createdAt = 250.0,
        )
        val failedRun = AgentRun(
            id = "run-3",
            status = "failed",
            creationMode = "single",
            taskType = "text2image",
            jimengModel = "5.0",
            idea = "失败测试",
            createdAt = 100.0,
        )

        val groups = listOf(
            HistoryGroup(
                id = "folder:default",
                runs = listOf(completedSummaryDuplicate, directorRun),
            ),
        )

        val (live, allGallery) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(inFlight, completedDetailed, failedRun),
            historyGroups = groups,
            category = "all",
            query = "",
            contract = contract,
        )

        assertEquals(listOf("run-live"), live.map { it.id })
        assertEquals(listOf("run-2", "run-1", "run-3"), allGallery.map { it.id })
        assertFalse(allGallery.first { it.id == "run-1" }.summaryOnly)
        val merged = allGallery.first { it.id == "run-1" }
        assertEquals(completedDetailed.finalVideoUrl, merged.finalVideoUrl)
        assertEquals("https://dreamer3.com/api/thumbs/run-1.jpg", TasksFormatters.resolvePreviewUrl(merged, ServerConfig()))
        assertEquals(null, TasksFormatters.resolvePreviewUrl(completedDetailed, ServerConfig()))

        val (_, directorOnly) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(inFlight, completedDetailed, failedRun),
            historyGroups = groups,
            category = "director",
            query = "",
            contract = contract,
        )
        assertEquals(listOf("run-2"), directorOnly.map { it.id })

        val (_, failedOnly) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(inFlight, completedDetailed, failedRun),
            historyGroups = groups,
            category = "failed",
            query = "",
            contract = contract,
        )
        assertEquals(listOf("run-3"), failedOnly.map { it.id })

        val (_, searchMatch) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(inFlight, completedDetailed, failedRun),
            historyGroups = groups,
            category = "all",
            query = "seedream",
            contract = contract,
        )
        assertEquals(listOf("run-3"), searchMatch.map { it.id })
    }

    @Test
    fun `formatters parse aspect ratio, queue text, and viewer media items`() {
        val portrait = AgentRun(id = "r1", ratio = "9:16", mediaType = "image", taskType = "text2image")
        assertEquals(9f / 16f, TasksFormatters.parseCardAspectRatio(portrait), 0.01f)

        val customDims = AgentRun(id = "r2", width = 1920, height = 1080)
        assertEquals(16f / 9f, TasksFormatters.parseCardAspectRatio(customDims), 0.01f)

        val queued = AgentRun(
            id = "r3",
            officialQueue = AgentQueueInfo(position = 3, tasksAhead = 2),
        )
        assertEquals("排队第 3 位", TasksFormatters.queuePositionText(queued))

        val multiImage = AgentRun(
            id = "r4",
            mediaType = "image",
            taskType = "text2image",
            scenes = listOf(
                AgentRunScene(
                    id = "s1",
                    mediaType = "image",
                    mediaUrls = listOf("/api/outputs/a.png", "/api/outputs/b.png"),
                ),
            ),
        )
        val items = TasksFormatters.resolveViewerItems(
            multiImage,
            ServerConfig(serverUrl = "https://dreamer3.com", apiPrefix = "/api"),
        )
        assertEquals(2, items.size)
        assertTrue(items.none { it.isVideo })
        assertEquals("https://dreamer3.com/api/outputs/a.png", items[0].url)
        assertEquals("image/png", items[0].mimeType)
    }

    @Test
    fun `collapseRunsForDisplay keeps only latest failed run in autoRetryRootId chain`() {
        val root = AgentRun(
            id = "run-root",
            status = "failed",
            idea = "赛博街景",
            createdAt = 100.0,
            autoRetryRootId = null,
        )
        val retry1 = AgentRun(
            id = "run-r1",
            status = "failed",
            idea = "赛博街景",
            createdAt = 200.0,
            autoRetryRootId = "run-root",
        )
        val retry2 = AgentRun(
            id = "run-r2",
            status = "failed",
            idea = "赛博街景",
            createdAt = 300.0,
            autoRetryRootId = "run-root",
        )

        val (_, gallery) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(root, retry1, retry2),
            historyGroups = emptyList(),
            category = "all",
            query = "",
            contract = contract,
        )
        assertEquals(listOf("run-r2"), gallery.map { it.id })
    }

    @Test
    fun `collapseRunsForDisplay prefers completed run over failed attempts in same retry chain`() {
        val failedRoot = AgentRun(
            id = "run-root",
            status = "failed",
            idea = "云端日出",
            createdAt = 100.0,
        )
        val failedRetry = AgentRun(
            id = "run-r1",
            status = "failed",
            idea = "云端日出",
            createdAt = 200.0,
            autoRetryRootId = "run-root",
        )
        val succeededRetry = AgentRun(
            id = "run-r2",
            status = "completed",
            idea = "云端日出",
            createdAt = 300.0,
            autoRetryRootId = "run-root",
            finalVideoUrl = "/api/outputs/run-r2/out.mp4",
        )

        val (_, allGallery) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(failedRoot, failedRetry, succeededRetry),
            historyGroups = emptyList(),
            category = "all",
            query = "",
            contract = contract,
        )
        assertEquals(listOf("run-r2"), allGallery.map { it.id })

        val (_, failedGallery) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(failedRoot, failedRetry, succeededRetry),
            historyGroups = emptyList(),
            category = "failed",
            query = "",
            contract = contract,
        )
        assertTrue(failedGallery.isEmpty())
    }

    @Test
    fun `collapseRunsForDisplay suppresses failed attempts while retry chain is inFlight`() {
        val failedRoot = AgentRun(
            id = "run-root",
            status = "failed",
            idea = "星海穿梭",
            createdAt = 100.0,
        )
        val activeRetry = AgentRun(
            id = "run-r1",
            status = "generating",
            idea = "星海穿梭",
            createdAt = 200.0,
            autoRetryRootId = "run-root",
        )

        val (live, gallery) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(failedRoot, activeRetry),
            historyGroups = emptyList(),
            category = "all",
            query = "",
            contract = contract,
        )
        assertEquals(listOf("run-r1"), live.map { it.id })
        assertTrue(gallery.isEmpty())
    }

    @Test
    fun `collapseRunsForDisplay collapses AI director plan shot retries to latest attempt`() {
        val attempt0 = AgentRun(
            id = "plan-0",
            status = "failed",
            creationMode = "director",
            idempotencyKey = "studio-plan:act1:0",
            idea = "分镜一",
            createdAt = 100.0,
        )
        val attempt1 = AgentRun(
            id = "plan-1",
            status = "failed",
            creationMode = "director",
            idempotencyKey = "studio-plan:act1:0:r1",
            idea = "分镜一",
            createdAt = 200.0,
        )
        val attempt2 = AgentRun(
            id = "plan-2",
            status = "failed",
            creationMode = "director",
            idempotencyKey = "studio-plan:act1:0:r2",
            idea = "分镜一",
            createdAt = 300.0,
        )

        val (_, gallery) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = emptyList(),
            historyGroups = listOf(
                HistoryGroup(id = "conversation:c1", runs = listOf(attempt0, attempt1, attempt2)),
            ),
            category = "all",
            query = "",
            contract = contract,
        )
        assertEquals(listOf("plan-2"), gallery.map { it.id })
    }

    @Test
    fun `collapseRunsForDisplay deduplicates failed runs by task signature while preserving all completed runs`() {
        val failedOld = AgentRun(
            id = "f-old",
            status = "failed",
            creationMode = "single",
            taskType = "text2video",
            jimengModel = "seedance2.0fast",
            resolution = "720p",
            ratio = "16:9",
            duration = 5,
            idea = "画风：虚拟现实写实风格",
            createdAt = 100.0,
        )
        val failedNew = failedOld.copy(id = "f-new", createdAt = 250.0)
        val completed1 = failedOld.copy(id = "c-1", status = "completed", createdAt = 150.0)
        val completed2 = failedOld.copy(id = "c-2", status = "completed", createdAt = 300.0)

        val (_, gallery) = TasksFilterEngine.splitAndFilterRuns(
            liveRuns = listOf(failedOld, failedNew, completed1, completed2),
            historyGroups = emptyList(),
            category = "all",
            query = "",
            contract = contract,
        )
        assertEquals(listOf("c-2", "f-new", "c-1"), gallery.map { it.id })
    }
}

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

class TasksFilterEngineTest {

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
            ServerConfig(serverUrl = "https://dreaminastudio.xyz", apiPrefix = "/api"),
        )
        assertEquals(2, items.size)
        assertTrue(items.none { it.isVideo })
        assertEquals("https://dreaminastudio.xyz/api/outputs/a.png", items[0].url)
        assertEquals("image/png", items[0].mimeType)
    }
}

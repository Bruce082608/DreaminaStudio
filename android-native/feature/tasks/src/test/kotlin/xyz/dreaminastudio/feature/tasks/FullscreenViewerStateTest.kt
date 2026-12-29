package xyz.dreaminastudio.feature.tasks

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import xyz.dreaminastudio.core.model.AgentRun

class FullscreenViewerStateTest {
    @Test
    fun onlyMatchingDetailCanEnableRemixAfterOfflineHistoryPreview() {
        val summary = AgentRun(id = "history", summaryOnly = true, previewUrl = "/local-preview")
        val loading = FullscreenViewerState(summary, initialIndex = 2, isLoadingDetail = true)
        assertNull(loading.remixSource)
        val offline = loading.withDetail(null)
        assertFalse(offline.isLoadingDetail)
        assertNull(offline.remixSource)
        assertNull(offline.withDetail(summary).remixSource)
        assertNull(offline.withDetail(AgentRun(id = "other")).remixSource)
        val detail = summary.copy(summaryOnly = false, imageIds = listOf("actor"), imageRoles = listOf("主角"), updatedAt = 2.0)
        val ready = offline.withDetail(detail)
        assertEquals(2, ready.initialIndex)
        assertEquals(detail, ready.remixSource)
        assertEquals(detail, ready.withDetail(null).remixSource)
        assertEquals(detail, ready.withDetail(detail.copy(updatedAt = 1.0, imageIds = emptyList())).remixSource)
    }
}

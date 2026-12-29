package xyz.dreaminastudio.feature.tasks

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentRunAutoRetry

class FullscreenViewerStateTest {
    @Test
    fun retryLimitFollowsTheCurrentDebitEvenIfTheOriginalEstimateIsHigher() {
        val root = AgentRun(id = "source", userId = "alice", status = "failed", createdAt = 1.0,
            creditCost = 70, estimatedCreditCost = 150, autoRetry = AgentRunAutoRetry(canStart = true, revision = 0))
        val initial = FullscreenViewerState(root)
        assertNull(initial.retryCreditLimit)
        val current = initial.withDetail(root)
        assertEquals(70, current.retryCreditLimit)
        val child = root.copy(id = "new", autoRetryRootId = root.id, creditCost = 10, createdAt = 2.0)
        val next = current.withDetail(child)
        assertEquals(10, next.retryCreditLimit)
        assertEquals(0, next.withDetail(child.copy(creditCost = 0)).retryCreditLimit)
        assertFalse(next.withDetail(child.copy(creditCost = -1)).canEnableRetry)
        assertNull(next.withDetail(null).retryCreditLimit)
    }

    @Test
    fun retryRequiresCurrentDetailWithDisplayedRevisionAndCannotReplayDuringRefresh() {
        val run = AgentRun(id = "source", userId = "alice", status = "failed", updatedAt = 2.0,
            autoRetry = AgentRunAutoRetry(canStart = true, revision = 7))
        val offline = FullscreenViewerState(run).withDetail(null)
        assertFalse(offline.canEnableRetry)
        val ready = offline.withDetail(run)
        assertTrue(ready.canEnableRetry)
        assertFalse(ready.canStopRetry)
        assertFalse(ready.copy(retryRequest = Any()).canEnableRetry)
        assertFalse(ready.copy(isLoadingDetail = true).canEnableRetry)
        assertFalse(ready.withDetail(run.copy(autoRetry = AgentRunAutoRetry(canStart = true))).canEnableRetry)
        assertFalse(ready.withDetail(run.copy(userId = "bob")).canEnableRetry)
        val stale = ready.withDetail(run.copy(autoRetry = AgentRunAutoRetry(canStart = true, revision = 6)))
        assertFalse(stale.canEnableRetry)
        assertEquals(run, stale.run)
        val started = ready.withDetail(run.copy(autoRetry = AgentRunAutoRetry(enabled = true, canStart = true, revision = 8)))
        assertFalse(started.canEnableRetry)
        assertTrue(started.canStopRetry)
        assertTrue(started.withLiveRun(run.copy(autoRetry = null)).canStopRetry)
        assertFalse(started.copy(retryRequest = Any()).canStopRetry)
        assertFalse(started.withLiveRun(run.copy(status = "completed", updatedAt = 3.0, autoRetry = null)).canStopRetry)
    }

    @Test
    fun retryDetailFollowsOnlyTheSameOwnersNewerAttempt() {
        val failed = AgentRun(id = "source", userId = "alice", status = "failed", createdAt = 1.0, updatedAt = 2.0)
        val viewer = FullscreenViewerState(failed, isLoadingDetail = true)
        val current = failed.copy(id = "child", autoRetryRootId = failed.id, createdAt = 3.0, updatedAt = 4.0,
            autoRetry = AgentRunAutoRetry(enabled = true, canStart = true, revision = 0))
        assertEquals(failed, viewer.withDetail(current.copy(userId = "bob")).run)
        assertEquals(failed, viewer.withDetail(current.copy(autoRetryRootId = "different")).run)
        assertEquals(failed, viewer.withDetail(current.copy(createdAt = 0.5)).run)
        assertEquals(current, viewer.withDetail(current).run)
        assertEquals(current, viewer.withDetail(current).withDetail(failed).run)
        val active = current.copy(status = "generating", autoRetry = AgentRunAutoRetry(enabled = true, attempts = 1))
        val progress = active.copy(progress = 70, updatedAt = 7.0, autoRetry = null)
        val updated = viewer.withDetail(active).withLiveRun(progress)
        assertEquals(70, updated.run.progress)
        assertTrue(updated.canStopRetry)
        val remoteStop = progress.copy(autoRetry = AgentRunAutoRetry(enabled = false, stopped = true, attempts = 1))
        assertFalse(updated.withLiveRun(remoteStop).canStopRetry)
        assertEquals(active, viewer.withDetail(active).withLiveRun(progress.copy(userId = "bob")).run)
    }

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

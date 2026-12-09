package xyz.dreaminastudio.core.updater

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.AndroidReleaseCheckResponse
import xyz.dreaminastudio.core.model.AndroidReleaseInfo

class AppUpdatePolicyTest {

    private fun sampleRelease(versionCode: Int = 12, versionName: String = "1.2.0"): AndroidReleaseInfo =
        AndroidReleaseInfo(
            versionCode = versionCode,
            versionName = versionName,
            downloadUrl = "/api/app-releases/dreamina-v1.2.0.apk",
            fileName = "dreamina-v1.2.0.apk",
            fileSize = 24L * 1024L * 1024L,
        )

    @Test
    fun shouldPromptUpdate_returnsTrueForNewVersionNotSkippedOrSnoozed() {
        val response = AndroidReleaseCheckResponse(
            available = true,
            latest = sampleRelease(versionCode = 12),
            hasUpdate = true,
            mustUpdate = false,
        )

        assertTrue(
            shouldPromptUpdate(
                response = response,
                skippedVersionCode = 11,
                snoozedVersionCode = 10,
            ),
        )
    }

    @Test
    fun shouldPromptUpdate_returnsFalseWhenVersionWasSkippedOrSnoozed() {
        val response = AndroidReleaseCheckResponse(
            available = true,
            latest = sampleRelease(versionCode = 12),
            hasUpdate = true,
            mustUpdate = false,
        )

        assertFalse(
            shouldPromptUpdate(
                response = response,
                skippedVersionCode = 12,
                snoozedVersionCode = 0,
            ),
        )
        assertFalse(
            shouldPromptUpdate(
                response = response,
                skippedVersionCode = 0,
                snoozedVersionCode = 12,
            ),
        )
    }

    @Test
    fun shouldPromptUpdate_mustUpdateOverridesSkippedAndSnoozedVersions() {
        val response = AndroidReleaseCheckResponse(
            available = true,
            latest = sampleRelease(versionCode = 12),
            hasUpdate = true,
            mustUpdate = true,
        )

        assertTrue(
            shouldPromptUpdate(
                response = response,
                skippedVersionCode = 12,
                snoozedVersionCode = 12,
            ),
        )
    }

    @Test
    fun shouldPromptUpdate_returnsFalseWhenNoUpdateOrMissingLatest() {
        val upToDateResponse = AndroidReleaseCheckResponse(
            available = true,
            latest = sampleRelease(versionCode = 12),
            hasUpdate = false,
            mustUpdate = true,
        )
        val missingLatestResponse = AndroidReleaseCheckResponse(
            available = false,
            latest = null,
            hasUpdate = true,
            mustUpdate = false,
        )

        assertFalse(shouldPromptUpdate(upToDateResponse, skippedVersionCode = 0, snoozedVersionCode = 0))
        assertFalse(shouldPromptUpdate(missingLatestResponse, skippedVersionCode = 0, snoozedVersionCode = 0))
    }

    @Test
    fun shouldAutoCheckOnResume_respectsThreeMinuteCooldown() {
        assertTrue(shouldAutoCheckOnResume(lastCheckAtMs = 0L, nowMs = 5_000L))
        assertFalse(
            shouldAutoCheckOnResume(
                lastCheckAtMs = 100_000L,
                nowMs = 100_000L + DEFAULT_RESUME_CHECK_COOLDOWN_MS - 1L,
            ),
        )
        assertTrue(
            shouldAutoCheckOnResume(
                lastCheckAtMs = 100_000L,
                nowMs = 100_000L + DEFAULT_RESUME_CHECK_COOLDOWN_MS,
            ),
        )
        assertFalse(shouldAutoCheckOnResume(lastCheckAtMs = 200_000L, nowMs = 150_000L))
    }

    @Test
    fun formatUpdateSize_formatsBytesKilobytesMegabytesAndGigabytes() {
        assertEquals("0 B", formatUpdateSize(0L))
        assertEquals("512 B", formatUpdateSize(512L))
        assertEquals("48 KB", formatUpdateSize(48L * 1024L))
        assertEquals("24.5 MB", formatUpdateSize((24.5 * 1024.0 * 1024.0).toLong()))
        assertEquals("1.25 GB", formatUpdateSize((1.25 * 1024.0 * 1024.0 * 1024.0).toLong()))
    }
}

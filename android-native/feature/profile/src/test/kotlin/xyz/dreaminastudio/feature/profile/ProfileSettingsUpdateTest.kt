package xyz.dreaminastudio.feature.profile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import xyz.dreaminastudio.core.model.AccountSettings
import xyz.dreaminastudio.core.model.AccountSettingsUpdate
import xyz.dreaminastudio.core.model.CreationDefaults
import xyz.dreaminastudio.core.model.NotificationPreferences
import xyz.dreaminastudio.core.model.NotificationPreferencesUpdate

class ProfileSettingsUpdateTest {
    private val initial = AccountSettings(
        creationDefaults = CreationDefaults(duration = 12, model = "video-v1", folderKey = "folder:film"),
    )

    @Test
    fun missingSettingsCannotReplaceStoredValuesWithLocalDefaults() {
        val edit = profileSettingsUpdate(null, true, CreationDefaults(duration = 8), NotificationPreferences(), "100")
        assertNull(edit)
    }

    @Test
    fun automaticDurationClampDoesNotBecomeACreationEdit() {
        val clamped = initial.creationDefaults.copy(duration = 5)
        val alertsOff = initial.notifications.copy(lowBalance = false)
        assertNull(profileSettingsUpdate(initial, false, clamped, initial.notifications, "100"))
        assertEquals(
            AccountSettingsUpdate(notifications = NotificationPreferencesUpdate(true, true, false)),
            profileSettingsUpdate(initial, false, clamped, alertsOff, ""),
        )
        assertEquals(
            AccountSettingsUpdate(notifications = NotificationPreferencesUpdate(lowBalance = false)),
            profileSettingsUpdate(initial.copy(supportsNotificationPatch = true), false, clamped, alertsOff, ""),
        )
        assertEquals(
            AccountSettingsUpdate(creationDefaults = clamped),
            profileSettingsUpdate(initial, true, clamped, initial.notifications, "100"),
        )
    }
}

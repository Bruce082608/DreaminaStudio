package xyz.dreaminastudio.core.network

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import xyz.dreaminastudio.core.model.AccountSettings
import xyz.dreaminastudio.core.model.AccountSettingsUpdate

class ProfileSettingsTest {
    private fun submit(modern: Boolean = false, edit: (AccountSettings) -> AccountSettingsUpdate) = runBlocking {
        MockWebServer().use { server ->
            val json = DreaminaJson.instance
            val api = Retrofit.Builder().baseUrl(server.url("/api/"))
                .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
                .build().create(DreaminaApi::class.java)
            val capability = if (modern) "\"supportsNotificationPatch\": true," else ""
            server.enqueue(MockResponse().setBody("""
                {
                  $capability
                  "notifications": {"taskCompleted":true,"taskFailed":false,"lowBalance":true},
                  "directorDefaults": {"duration": 5, "style": "studio"},
                  "creationDefaults": {"folderKey": "folder:film", "model": "video-v1"},
                  "lowBalanceThreshold": 100
                }
            """.trimIndent()))
            val initial = api.getAccountSettings()
            assertEquals(modern, initial.supportsNotificationPatch)
            assertEquals(5, initial.directorDefaults.duration)
            server.takeRequest()
            // The desktop changed director presets while the phone's sheet was open.
            server.enqueue(MockResponse().setBody("""{$capability"directorDefaults":{"duration":12,"style":"outdoors"}}"""))
            val saved = api.updateAccountSettings(edit(initial))
            assertEquals(modern, saved.supportsNotificationPatch)
            assertEquals(12, saved.directorDefaults.duration)
            val request = server.takeRequest()
            assertEquals("PATCH", request.method)
            assertEquals("/api/auth/me/settings", request.path)
            json.parseToJsonElement(request.body.readUtf8()).jsonObject
        }
    }

    @Test
    fun notificationToggleDoesNotOverwriteDesktopPresetsOrThreshold() {
        val body = submit {
            it.profileUpdate(it.creationDefaults, it.notifications.copy(taskCompleted = false), it.lowBalanceThreshold)
        }
        assertEquals(setOf("notifications"), body.keys)
        assertEquals(setOf("taskCompleted", "taskFailed", "lowBalance"), body.getValue("notifications").jsonObject.keys)
        assertEquals("false", body.getValue("notifications").jsonObject.getValue("taskFailed").jsonPrimitive.content)
        assertEquals("false", body.getValue("notifications").jsonObject.getValue("taskCompleted").jsonPrimitive.content)
    }

    @Test
    fun supportedPartialPatchDoesNotUndoAnUnrelatedDesktopNotificationChange() {
        val body = submit(modern = true) {
            it.profileUpdate(notifications = it.notifications.copy(taskCompleted = false, taskFailed = true))
        }
        val changes = body.getValue("notifications").jsonObject
        assertEquals(setOf("taskCompleted", "taskFailed"), changes.keys)
        assertEquals("false", changes.getValue("taskCompleted").jsonPrimitive.content)
        assertEquals("true", changes.getValue("taskFailed").jsonPrimitive.content)
    }

    @Test
    fun editingEveryGroupDoesNotEchoResponseCapabilities() {
        val body = submit(modern = true) {
            it.profileUpdate(
                creationDefaults = it.creationDefaults.copy(duration = 8),
                notifications = it.notifications.copy(lowBalance = false),
                lowBalanceThreshold = 0,
            )
        }
        assertEquals(setOf("creationDefaults", "notifications", "lowBalanceThreshold"), body.keys)
        assertEquals(setOf("lowBalance"), body.getValue("notifications").jsonObject.keys)
    }

    @Test
    fun thresholdOnlyCanBeSetToZero() {
        val body = submit { it.profileUpdate(lowBalanceThreshold = 0) }
        assertEquals(setOf("lowBalanceThreshold"), body.keys)
        assertEquals("0", body.getValue("lowBalanceThreshold").jsonPrimitive.content)
    }

    @Test
    fun editingDurationKeepsHiddenFolderAndModelAndLeavesNotificationsAlone() {
        val body = submit { it.profileUpdate(creationDefaults = it.creationDefaults.copy(duration = 10)) }
        assertEquals(setOf("creationDefaults"), body.keys)
        val creation = body.getValue("creationDefaults").jsonObject
        assertEquals("10", creation.getValue("duration").jsonPrimitive.content)
        assertEquals("folder:film", creation.getValue("folderKey").jsonPrimitive.content)
        assertEquals("video-v1", creation.getValue("model").jsonPrimitive.content)
    }
}

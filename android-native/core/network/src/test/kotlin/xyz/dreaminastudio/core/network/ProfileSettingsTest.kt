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
    private fun submit(edit: (AccountSettings) -> AccountSettingsUpdate) = runBlocking {
        MockWebServer().use { server ->
            val json = DreaminaJson.instance
            val api = Retrofit.Builder().baseUrl(server.url("/api/"))
                .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
                .build().create(DreaminaApi::class.java)
            server.enqueue(MockResponse().setBody("""
                {
                  "directorDefaults": {"duration": 5, "style": "studio"},
                  "creationDefaults": {"folderKey": "folder:film", "model": "video-v1"},
                  "lowBalanceThreshold": 100
                }
            """.trimIndent()))
            val initial = api.getAccountSettings()
            assertEquals(5, initial.directorDefaults.duration)
            server.takeRequest()
            // The desktop changed director presets while the phone's sheet was open.
            server.enqueue(MockResponse().setBody("""{"directorDefaults":{"duration":12,"style":"outdoors"}}"""))
            val saved = api.updateAccountSettings(edit(initial))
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
        assertEquals("false", body.getValue("notifications").jsonObject.getValue("taskCompleted").jsonPrimitive.content)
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

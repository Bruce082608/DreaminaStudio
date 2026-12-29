package xyz.dreaminastudio.core.network

import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory

class UploadContractTest {
    private val tokens = object : TokenStore {
        override fun getToken() = "local-test"
        override fun saveToken(token: String) = Unit
        override fun clearToken() = Unit
    }

    private fun client(server: MockWebServer) = OkHttpClient.Builder()
        .addNetworkInterceptor(AuthInterceptor(tokens) { server.url("/api/").toString() })
        .build()

    @Test
    fun explicitHeaderAndRedirectCannotBypassApiPrefix() {
        MockWebServer().use { studio ->
            val client = client(studio)
            studio.enqueue(MockResponse().setResponseCode(302).setHeader("Location", "/art/cover.jpg"))
            studio.enqueue(MockResponse().setBody("image"))
            client.newCall(Request.Builder().url(studio.url("/api/image")).build()).execute().close()
            assertEquals("Bearer local-test", studio.takeRequest().getHeader("Authorization"))
            assertNull(studio.takeRequest().getHeader("Authorization"))
            studio.enqueue(MockResponse().setBody("image"))
            val request = Request.Builder().url(studio.url("/other-api/image"))
                .header("Authorization", "Bearer prefilled-test").build()
            client.newCall(request).execute().close()
            assertNull(studio.takeRequest().getHeader("Authorization"))
        }
    }

    @Test
    fun externalMediaDoesNotReceiveTheStudioToken() {
        MockWebServer().use { studio ->
            val client = client(studio)
            MockWebServer().use { external ->
                external.enqueue(MockResponse().setBody("thumbnail"))
                val request = Request.Builder().url(external.url("/api/poster.jpg")).build()
                client.newCall(request).execute().close()
                assertNull(external.takeRequest().getHeader("Authorization"))
            }
            for (path in listOf("/api-legacy/poster.jpg", "/poster.jpg")) {
                studio.enqueue(MockResponse().setBody("thumbnail"))
                client.newCall(Request.Builder().url(studio.url(path)).build()).execute().close()
                assertNull(studio.takeRequest().getHeader("Authorization"))
            }
        }
    }

    @Test
    fun authenticatedMultipartUploads() = runBlocking {
        MockWebServer().use { server ->
            val api = Retrofit.Builder().baseUrl(server.url("/api/")).client(client(server))
                .addConverterFactory(DreaminaJson.instance.asConverterFactory("application/json".toMediaType()))
                .build().create(DreaminaApi::class.java)
            for (kind in listOf("image", "video", "audio", "library")) {
                val library = kind == "library"
                val media = if (library) "image" else kind
                val bytes = ("test-$kind").repeat(10000).toByteArray()
                var sent = 0L
                val body = ProgressRequestBody.fromBytes(bytes, "$media/test") { count, _ -> sent = count }
                val part = MultipartBody.Part.createFormData("image", "素材.bin", body)
                server.enqueue(MockResponse().setBody("""{"id":"ref-1","name":"素材.bin","mediaType":"$media"}"""))
                if (library) {
                    val category = "scene".toRequestBody("text/plain".toMediaType())
                    assertEquals("ref-1", api.uploadLibraryAsset(part, category, "key").id)
                } else {
                    assertEquals(media, api.uploadReference(part, "key").mediaType)
                }
                val request = server.takeRequest()
                assertEquals(if (library) "/api/agent/assets" else "/api/agent/uploads", request.path)
                assertEquals("Bearer local-test", request.getHeader("Authorization"))
                assertEquals("key", request.getHeader("Idempotency-Key"))
                val payload = request.body.readUtf8()
                assertTrue(payload.contains("""name="image"; filename="素材.bin""""))
                assertTrue(payload.contains(bytes.decodeToString()))
                assertEquals(bytes.size.toLong(), sent)
            }
        }
    }
}

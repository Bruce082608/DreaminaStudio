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
import xyz.dreaminastudio.core.model.AgentCreatePayload
import xyz.dreaminastudio.core.model.FollowUpCreatePayload

class CreationSubmissionTest {
    @Test
    fun priceConflictDoesNotResubmitWithoutConfirmation() = runBlocking {
        MockWebServer().use { server ->
            val api = Retrofit.Builder().baseUrl(server.url("/api/"))
                .addConverterFactory(DreaminaJson.instance.asConverterFactory("application/json".toMediaType()))
                .build().create(DreaminaApi::class.java)
            val original = AgentCreatePayload(taskType = "text2video", idea = "海风", maxCreditCost = 10)
            val key = "same-attempt"
            server.enqueue(MockResponse().setResponseCode(409).setHeader("X-Required-Credits", "17")
                .setBody("""{"detail":"尚未扣分，请确认后重新提交。"}"""))
            val failed = runCatching { api.createAgentRun(original, key) }.exceptionOrNull()
            val revised = ApiErrorParser.parseThrowable(requireNotNull(failed)).requiredCredits
            assertEquals(17, revised)
            assertEquals(1, server.requestCount)
            server.enqueue(MockResponse().setBody("""{"id":"new-run"}"""))
            api.createAgentRun(original.copy(maxCreditCost = requireNotNull(revised)), key)
            server.enqueue(MockResponse().setBody("""{"id":"child"}"""))
            api.createFollowUp("new-run", FollowUpCreatePayload("finalize"), "child-key")
            for (limit in listOf(10, 17, 0)) {
                val request = server.takeRequest()
                val payload = DreaminaJson.instance.parseToJsonElement(request.body.readUtf8()).jsonObject
                assertEquals(limit.toString(), payload.getValue("maxCreditCost").jsonPrimitive.content)
                assertEquals(if (limit == 0) "child-key" else key, request.getHeader("Idempotency-Key"))
            }
        }
    }
}

package xyz.dreaminastudio.core.network

import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test
import xyz.dreaminastudio.core.model.ActionApprovalPayload
import xyz.dreaminastudio.core.model.AutopilotUpdatePayload
import xyz.dreaminastudio.core.model.ShotEditPayload
import xyz.dreaminastudio.core.model.TakeGeneratePayload
import xyz.dreaminastudio.core.model.TakeQuoteResponse
import xyz.dreaminastudio.core.model.TakeSelectPayload

class DirectorRevisionTest {
    private inline fun <reified T> checkRevision(body: String, key: String = "expectedUpdatedAt") {
        val json = DreaminaJson.instance
        val data = json.decodeFromString<T>(body)
        val encoded = json.parseToJsonElement(json.encodeToString(data)).jsonObject
        assertEquals(170.125, encoded[key]?.jsonPrimitive?.content?.toDoubleOrNull())
    }

    @Test
    fun quotesKeepTheRevisionProvidedByTheServer() {
        checkRevision<TakeQuoteResponse>("""{"credits":11,"updatedAt":170.125}""", "updatedAt")
    }

    @Test
    fun trialAndSelectionUseTheDisplayedRevision() {
        checkRevision<TakeGeneratePayload>(
            """{"kind":"video","expectedCredits":11,"nonce":"abcde12345","expectedUpdatedAt":170.125}""",
        )
        checkRevision<TakeSelectPayload>("""{"runId":"child","expectedUpdatedAt":170.125}""")
    }

    @Test
    fun enablingRetriesUsesTheDisplayedRevision() {
        checkRevision<AutopilotUpdatePayload>("""{"enabled":true,"expectedUpdatedAt":170.125}""")
    }

    @Test
    fun editingAndApprovingUseTheDisplayedRevision() {
        checkRevision<ShotEditPayload>("""{"prompt":"新场景","expectedUpdatedAt":170.125}""")
        checkRevision<ActionApprovalPayload>("""{"expectedCredits":10,"expectedUpdatedAt":170.125}""")
    }
}

package xyz.dreaminastudio.core.network

import xyz.dreaminastudio.core.model.InspirationAnalysisInput
import xyz.dreaminastudio.core.model.InspirationCandidate
import xyz.dreaminastudio.core.model.InspirationConfig
import xyz.dreaminastudio.core.model.InspirationReportRecord

class InspirationRepository(
    private val api: DreaminaApi,
) {
    suspend fun getConfig(): Result<InspirationConfig> = safeApiCall {
        api.getInspirationConfig()
    }

    suspend fun search(query: String = "新角色"): Result<List<InspirationCandidate>> = safeApiCall {
        api.searchInspiration(q = query.trim().ifEmpty { "新角色" })
    }

    suspend fun createReport(
        payload: InspirationAnalysisInput,
    ): Result<InspirationReportRecord> = safeApiCall {
        api.createInspirationReport(payload)
    }

    suspend fun listReports(): Result<List<InspirationReportRecord>> = safeApiCall {
        api.listInspirationReports()
    }

    suspend fun getReport(identifier: String): Result<InspirationReportRecord> = safeApiCall {
        api.getInspirationReport(identifier)
    }
}

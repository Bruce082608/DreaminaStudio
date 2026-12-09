package xyz.dreaminastudio.core.model

data class ServerConfig(
    val serverUrl: String = DEFAULT_SERVER_URL,
    val apiPrefix: String = DEFAULT_API_PREFIX,
) {
    val apiBaseUrl: String
        get() = serverUrl.trimEnd('/') + apiPrefix

    fun resolveUrl(rawPath: String): String {
        val trimmed = rawPath.trim()
        if (trimmed.isEmpty()) return ""
        if (trimmed.startsWith("http://", ignoreCase = true) ||
            trimmed.startsWith("https://", ignoreCase = true)
        ) {
            return trimmed
        }

        val queryIndex = trimmed.indexOf('?')
        val pathPart = if (queryIndex >= 0) trimmed.substring(0, queryIndex) else trimmed
        val querySuffix = if (queryIndex >= 0) trimmed.substring(queryIndex) else ""

        val cleanServerUrl = serverUrl.trim().trimEnd('/')
        val cleanPrefix = apiPrefix.trim().trimEnd('/').let {
            when {
                it.isEmpty() || it == "/" -> ""
                it.startsWith("/") -> it
                else -> "/$it"
            }
        }
        val leadingPath = if (pathPart.startsWith("/")) pathPart else "/$pathPart"

        val resolvedPath = when {
            leadingPath == "/api" -> cleanPrefix.ifEmpty { "/" }
            leadingPath.startsWith("/api/") -> cleanPrefix + leadingPath.substring(4)
            cleanPrefix.isNotEmpty() &&
                (leadingPath == cleanPrefix || leadingPath.startsWith("$cleanPrefix/")) -> leadingPath
            else -> cleanPrefix + leadingPath
        }
        return cleanServerUrl + resolvedPath + querySuffix
    }

    companion object {
        const val DEFAULT_SERVER_URL = "https://dreaminastudio.xyz"
        const val DEFAULT_API_PREFIX = "/api"
        const val EMULATOR_SERVER_URL = "http://10.0.2.2:8000"
    }
}

data class ServerPreset(
    val id: String,
    val label: String,
    val description: String,
    val serverUrl: String,
    val apiPrefix: String,
)

data class ServerProbeResult(
    val ok: Boolean,
    val serverUrl: String,
    val apiPrefix: String,
    val healthUrl: String,
    val statusCode: Int,
    val latencyMs: Long,
    val message: String,
)

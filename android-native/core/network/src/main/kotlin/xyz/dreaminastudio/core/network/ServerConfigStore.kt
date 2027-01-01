package xyz.dreaminastudio.core.network

import android.content.Context
import android.content.SharedPreferences
import java.io.IOException
import java.net.URI
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ServerPreset
import xyz.dreaminastudio.core.model.ServerProbeResult

data class NormalizedServerInput(
    val serverUrl: String,
    val apiPrefix: String,
    val explicitPrefix: Boolean,
)

object ServerUrlNormalizer {
    private val SCHEME_REGEX = Regex("^[a-zA-Z][a-zA-Z0-9+.-]*://.*")
    private val TRAILING_SLASHES_REGEX = Regex("/+$")

    fun normalizeInput(rawUrl: String?, rawApiPrefix: String? = null): NormalizedServerInput {
        var candidate = rawUrl?.trim().orEmpty()
        if (candidate.isEmpty()) {
            throw IllegalArgumentException("请输入服务器地址。")
        }
        if (!SCHEME_REGEX.matches(candidate)) {
            val looksLocal =
                candidate.startsWith("10.") ||
                    candidate.startsWith("127.") ||
                    candidate.startsWith("192.168.") ||
                    candidate.startsWith("172.") ||
                    candidate.startsWith("localhost", ignoreCase = true)
            candidate = (if (looksLocal) "http://" else "https://") + candidate
        }

        val uri = try {
            URI.create(candidate)
        } catch (ex: IllegalArgumentException) {
            throw IllegalArgumentException("服务器地址格式不正确，请输入完整的 http:// 或 https:// 地址。", ex)
        }

        val scheme = uri.scheme?.lowercase(Locale.US).orEmpty()
        if (scheme != "http" && scheme != "https") {
            throw IllegalArgumentException("仅支持 http:// 或 https:// 协议。")
        }
        val host = uri.host?.trim().orEmpty()
        if (host.isEmpty()) {
            throw IllegalArgumentException("服务器地址缺少有效域名或 IP。")
        }

        val base = StringBuilder()
            .append(scheme)
            .append("://")
            .append(host)
        if (uri.port != -1) {
            base.append(":").append(uri.port)
        }

        val path = uri.path.orEmpty().replace(TRAILING_SLASHES_REGEX, "")
        var explicitPrefix = rawApiPrefix != null
        val apiPrefix: String

        if (path.endsWith("/api")) {
            val basePath = path.substring(0, path.length - 4).replace(TRAILING_SLASHES_REGEX, "")
            base.append(basePath)
            apiPrefix = if (explicitPrefix) normalizeApiPrefix(rawApiPrefix) else "/api"
            explicitPrefix = true
        } else {
            base.append(path)
            apiPrefix = if (explicitPrefix) {
                normalizeApiPrefix(rawApiPrefix)
            } else {
                inferDefaultApiPrefix(uri)
            }
        }

        return NormalizedServerInput(
            serverUrl = normalizeBaseUrl(base.toString()),
            apiPrefix = apiPrefix,
            explicitPrefix = explicitPrefix,
        )
    }

    fun inferDefaultApiPrefix(uri: URI): String {
        val host = uri.host?.lowercase(Locale.US).orEmpty()
        val port = uri.port
        return if (port == 8000 || host == "10.0.2.2" || host == "127.0.0.1" || host == "localhost") {
            ""
        } else {
            "/api"
        }
    }

    fun normalizeBaseUrl(value: String): String {
        val base = value.trim().replace(TRAILING_SLASHES_REGEX, "")
        // The old official origin now returns a cross-host 308. OkHttp drops the
        // bearer header on that hop. Migrate before building any request.
        return when (base.lowercase(Locale.US)) {
            "https://dreaminastudio.xyz", "https://www.dreaminastudio.xyz",
            "https://www.dreamer3.com" -> ServerConfig.DEFAULT_SERVER_URL
            else -> base
        }
    }

    fun normalizeApiPrefix(value: String?): String {
        if (value == null) return ""
        val trimmed = value.trim().replace(TRAILING_SLASHES_REGEX, "")
        if (trimmed.isEmpty() || trimmed == "/") return ""
        return if (trimmed.startsWith("/")) trimmed else "/$trimmed"
    }

    fun resolveUpstreamUrl(pathOrUrl: String, config: ServerConfig): String {
        val trimmed = pathOrUrl.trim()
        if (trimmed.isEmpty()) return ""
        if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            return trimmed
        }
        val qIdx = trimmed.indexOf('?')
        val rawPath = if (qIdx >= 0) trimmed.substring(0, qIdx) else trimmed
        val rawQuery = if (qIdx >= 0) trimmed.substring(qIdx + 1) else null

        val upstreamPath = when {
            rawPath == "/api" -> config.apiPrefix.ifEmpty { "/" }
            rawPath.startsWith("/api/") -> config.apiPrefix + rawPath.substring(4)
            else -> config.apiPrefix + if (rawPath.startsWith("/")) rawPath else "/$rawPath"
        }
        return config.serverUrl + upstreamPath + if (rawQuery != null) "?$rawQuery" else ""
    }
}

interface ServerSettings {
    val currentConfig: ServerConfig
    fun saveConfig(rawUrl: String, rawApiPrefix: String? = null): ServerConfig
}

class ServerConfigStore(context: Context) : ServerSettings {

    private val prefs: SharedPreferences = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private val _config = MutableStateFlow(loadStoredConfig())
    val config: StateFlow<ServerConfig> = _config.asStateFlow()

    override val currentConfig: ServerConfig
        get() = _config.value

    private val probeClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(8, TimeUnit.SECONDS)
            .writeTimeout(8, TimeUnit.SECONDS)
            .followRedirects(true)
            .build()
    }

    @Synchronized
    private fun loadStoredConfig(): ServerConfig {
        val rawUrl = prefs.getString(KEY_SERVER_URL, ServerConfig.DEFAULT_SERVER_URL)
        val rawPrefix = prefs.getString(KEY_API_PREFIX, ServerConfig.DEFAULT_API_PREFIX)
        if (rawUrl.isNullOrBlank()) {
            return ServerConfig(ServerConfig.DEFAULT_SERVER_URL, ServerConfig.DEFAULT_API_PREFIX)
        }
        return ServerConfig(
            serverUrl = ServerUrlNormalizer.normalizeBaseUrl(rawUrl),
            apiPrefix = ServerUrlNormalizer.normalizeApiPrefix(rawPrefix),
        )
    }

    @Synchronized
    override fun saveConfig(rawUrl: String, rawApiPrefix: String?): ServerConfig {
        val normalized = ServerUrlNormalizer.normalizeInput(rawUrl, rawApiPrefix)
        prefs.edit()
            .putString(KEY_SERVER_URL, normalized.serverUrl)
            .putString(KEY_API_PREFIX, normalized.apiPrefix)
            .apply()
        val updated = ServerConfig(normalized.serverUrl, normalized.apiPrefix)
        _config.value = updated
        return updated
    }

    suspend fun probeServer(rawUrl: String): ServerProbeResult = withContext(Dispatchers.IO) {
        val normalized = try {
            ServerUrlNormalizer.normalizeInput(rawUrl, null)
        } catch (ex: IllegalArgumentException) {
            return@withContext ServerProbeResult(
                ok = false,
                serverUrl = rawUrl.trim(),
                apiPrefix = "",
                healthUrl = "",
                statusCode = 0,
                latencyMs = 0L,
                message = ex.message ?: "服务器地址格式不正确",
            )
        }

        val prefixesToTry = when {
            normalized.explicitPrefix -> listOf(normalized.apiPrefix)
            normalized.apiPrefix == "/api" -> listOf("/api", "")
            else -> listOf("", "/api")
        }

        var lastError = "无法连接到服务器"
        var lastCode = 0
        var lastUrl = "${normalized.serverUrl}${prefixesToTry.first()}/health"

        for (prefix in prefixesToTry) {
            val healthUrl = "${normalized.serverUrl}$prefix/health"
            lastUrl = healthUrl
            val start = System.currentTimeMillis()
            val request = Request.Builder()
                .url(healthUrl)
                .get()
                .header("Accept", "application/json")
                .build()
            try {
                probeClient.newCall(request).execute().use { response ->
                    val latency = (System.currentTimeMillis() - start).coerceAtLeast(1L)
                    lastCode = response.code
                    if (response.isSuccessful) {
                        val body = response.body?.string().orEmpty()
                        val contentType = response.header("Content-Type").orEmpty()
                        if (contentType.contains("application/json", ignoreCase = true) ||
                            body.contains("status") ||
                            body.contains("ok")
                        ) {
                            return@withContext ServerProbeResult(
                                ok = true,
                                serverUrl = normalized.serverUrl,
                                apiPrefix = prefix,
                                healthUrl = healthUrl,
                                statusCode = response.code,
                                latencyMs = latency,
                                message = "连接正常（$latency ms）",
                            )
                        }
                        lastError = "目标地址返回的不是 Dreamina 后端接口"
                    } else {
                        lastError = "服务返回 HTTP ${response.code}"
                    }
                }
            } catch (ex: IOException) {
                lastError = ex.message ?: ex.javaClass.simpleName
            }
        }

        ServerProbeResult(
            ok = false,
            serverUrl = normalized.serverUrl,
            apiPrefix = normalized.apiPrefix,
            healthUrl = lastUrl,
            statusCode = lastCode,
            latencyMs = 0L,
            message = "无法连接：$lastError",
        )
    }

    companion object {
        private const val PREFS_NAME = "dreamina_native_server_config"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_API_PREFIX = "api_prefix"

        val PRESETS: List<ServerPreset> = listOf(
            ServerPreset(
                id = "production",
                label = "线上服务器",
                description = "连接官方线上服务 dreamer3.com",
                serverUrl = ServerConfig.DEFAULT_SERVER_URL,
                apiPrefix = ServerConfig.DEFAULT_API_PREFIX,
            ),
            ServerPreset(
                id = "emulator",
                label = "本地开发后端（模拟器）",
                description = "Android 模拟器访问本机 uvicorn (10.0.2.2:8000)",
                serverUrl = ServerConfig.EMULATOR_SERVER_URL,
                apiPrefix = "",
            ),
        )
    }
}

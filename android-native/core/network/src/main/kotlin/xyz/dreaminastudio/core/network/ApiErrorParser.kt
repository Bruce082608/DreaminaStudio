package xyz.dreaminastudio.core.network

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import retrofit2.HttpException
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import javax.net.ssl.SSLException

data class ParsedApiError(
    val statusCode: Int,
    val message: String,
    val mfaRequired: Boolean = false,
    val mfaMethod: String? = null,
    val retryAfterSeconds: Int? = null,
    val requiredCredits: Int? = null,
)

class ApiException(
    val error: ParsedApiError,
    cause: Throwable? = null,
) : Exception(error.message, cause)

object ApiErrorParser {

    fun parseHttpException(exception: HttpException): ParsedApiError {
        val response = exception.response()
        val statusCode = exception.code()
        val rawBody = try {
            response?.errorBody()?.string()
        } catch (_: Exception) {
            null
        }
        val headerMap = mutableMapOf<String, String>()
        response?.headers()?.let { headers ->
            for (i in 0 until headers.size) {
                headerMap[headers.name(i)] = headers.value(i)
            }
        }
        return parse(statusCode = statusCode, errorBody = rawBody, headers = headerMap)
    }

    fun parseThrowable(throwable: Throwable): ParsedApiError {
        return when (throwable) {
            is ApiException -> throwable.error
            is HttpException -> parseHttpException(throwable)
            is kotlinx.serialization.SerializationException -> ParsedApiError(0, "无法读取服务器数据，请刷新重试")
            is UnknownHostException -> ParsedApiError(0, "无法解析服务器域名，请检查网络或服务器配置")
            is SocketTimeoutException -> ParsedApiError(0, "连接服务器超时，请稍后重试")
            is ConnectException -> ParsedApiError(0, "无法连接到服务器，请确认后端地址是否可达")
            is SSLException -> ParsedApiError(0, "HTTPS 安全连接失败，请检查证书或服务器地址")
            is IOException -> ParsedApiError(0, throwable.message?.takeIf { it.isNotBlank() } ?: "网络通信失败，请稍后重试")
            else -> ParsedApiError(0, throwable.message?.takeIf { it.isNotBlank() } ?: "发生未知错误，请重试")
        }
    }

    fun parse(
        statusCode: Int,
        errorBody: String?,
        headers: Map<String, String> = emptyMap(),
    ): ParsedApiError {
        val mfaHeader = findHeaderIgnoreCase(headers, "X-MFA-Required")
        val retryAfter = findHeaderIgnoreCase(headers, "Retry-After")?.trim()?.toIntOrNull()
        val mfaRequired = !mfaHeader.isNullOrBlank()

        val extracted = extractDetailMessage(errorBody)
        val friendly = translateKnownMessage(extracted) ?: defaultMessageForStatus(statusCode)

        return ParsedApiError(
            statusCode = statusCode,
            message = friendly,
            mfaRequired = mfaRequired,
            mfaMethod = mfaHeader?.trim()?.takeIf { it.isNotEmpty() },
            retryAfterSeconds = retryAfter,
            requiredCredits = if (statusCode == 409) {
                findHeaderIgnoreCase(headers, "X-Required-Credits")?.trim()?.toIntOrNull()?.takeIf { it > 0 }
            } else null,
        )
    }

    private fun findHeaderIgnoreCase(headers: Map<String, String>, target: String): String? {
        for ((key, value) in headers) {
            if (key.equals(target, ignoreCase = true)) {
                return value
            }
        }
        return null
    }

    private fun extractDetailMessage(errorBody: String?): String? {
        val trimmed = errorBody?.trim().orEmpty()
        if (trimmed.isEmpty()) return null
        val element = try {
            DreaminaJson.instance.parseToJsonElement(trimmed)
        } catch (_: Exception) {
            return trimmed.take(240).takeIf { !it.startsWith("<") }
        }

        if (element is JsonObject) {
            val detail = element["detail"]
            if (detail != null) {
                parseDetailElement(detail)?.let { return it }
            }
            for (fallbackKey in listOf("message", "error", "msg")) {
                val value = element[fallbackKey]
                if (value is JsonPrimitive && value.isString) {
                    value.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }?.let { return it }
                }
            }
        }
        return parseDetailElement(element)
    }

    private fun parseDetailElement(element: JsonElement): String? {
        return when (element) {
            is JsonPrimitive -> element.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }
            is JsonArray -> {
                val messages = element.mapNotNull { item ->
                    when (item) {
                        is JsonPrimitive -> item.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }
                        is JsonObject -> {
                            val msg = item["msg"]?.jsonPrimitive?.contentOrNull?.trim()
                            val loc = (item["loc"] as? JsonArray)
                                ?.lastOrNull()
                                ?.let { (it as? JsonPrimitive)?.contentOrNull }
                                ?.trim()
                            when {
                                !msg.isNullOrEmpty() && !loc.isNullOrEmpty() && loc != "body" -> "$loc: $msg"
                                !msg.isNullOrEmpty() -> msg
                                else -> parseDetailElement(item["message"] ?: item)
                            }
                        }
                        else -> null
                    }
                }
                messages.firstOrNull()
            }
            is JsonObject -> {
                for (key in listOf("message", "detail", "msg", "error", "reason")) {
                    val child = element[key]
                    if (child != null) {
                        val parsed = parseDetailElement(child)
                        if (!parsed.isNullOrBlank()) return parsed
                    }
                }
                null
            }
        }
    }

    private fun translateKnownMessage(raw: String?): String? {
        val msg = raw?.trim()?.takeIf { it.isNotEmpty() } ?: return null
        return when {
            msg.equals("Invalid email or password", ignoreCase = true) -> "邮箱或密码不正确"
            msg.equals("User has been disabled", ignoreCase = true) -> "该账号已被停用，请联系管理员"
            msg.equals("Name must be at least 2 characters", ignoreCase = true) -> "昵称至少需要 2 个字符"
            msg.equals("Password must be at least 8 characters", ignoreCase = true) -> "密码至少需要 8 位字符"
            msg.equals("Not authenticated", ignoreCase = true) -> "请先登录后再操作"
            else -> msg
        }
    }

    private fun defaultMessageForStatus(statusCode: Int): String {
        return when (statusCode) {
            400 -> "请求参数有误，请检查输入"
            401 -> "登录状态已过期或凭据无效，请重新登录"
            403 -> "当前账号没有执行此操作的权限"
            404 -> "请求的接口不存在，请检查服务器配置"
            409 -> "操作冲突，请刷新后重试"
            422 -> "输入内容格式不符合要求"
            429 -> "操作过于频繁，请稍后再试"
            in 500..599 -> "服务器暂时出现异常（HTTP $statusCode）"
            else -> "请求失败（HTTP $statusCode）"
        }
    }
}

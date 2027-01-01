package xyz.dreaminastudio.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ApiErrorParserTest {
    @Test
    fun `accepts a positive revised quote only on a price conflict`() {
        fun parse(code: Int, value: String) =
            ApiErrorParser.parse(code, null, mapOf("x-required-credits" to value)).requiredCredits
        assertEquals(17, parse(409, "17"))
        assertNull(parse(503, "17"))
        for (bad in listOf("0", "-1", "1.2", "2147483648")) assertNull(parse(409, bad))
    }

    @Test
    fun `does not expose raw serialization failures to the interface`() {
        val error = kotlinx.serialization.SerializationException("Unexpected JSON token at offset 0")
        assertEquals("无法读取服务器数据，请刷新重试", ApiErrorParser.parseThrowable(error).message)
    }

    @Test
    fun `parses string detail and translates known english login error`() {
        val parsed = ApiErrorParser.parse(
            statusCode = 401,
            errorBody = """{"detail":"Invalid email or password"}""",
        )
        assertEquals(401, parsed.statusCode)
        assertEquals("邮箱或密码不正确", parsed.message)
        assertFalse(parsed.mfaRequired)
    }

    @Test
    fun `preserves chinese string detail`() {
        val parsed = ApiErrorParser.parse(
            statusCode = 400,
            errorBody = """{"detail":"验证码无效或已过期"}""",
        )
        assertEquals(400, parsed.statusCode)
        assertEquals("验证码无效或已过期", parsed.message)
    }

    @Test
    fun `parses fastapi validation array detail`() {
        val body = """
            {
              "detail": [
                {
                  "loc": ["body", "email"],
                  "msg": "value is not a valid email address",
                  "type": "value_error.email"
                }
              ]
            }
        """.trimIndent()
        val parsed = ApiErrorParser.parse(statusCode = 422, errorBody = body)
        assertEquals(422, parsed.statusCode)
        assertEquals("email: value is not a valid email address", parsed.message)
    }

    @Test
    fun `parses object detail and fallback message keys`() {
        val nested = ApiErrorParser.parse(
            statusCode = 400,
            errorBody = """{"detail":{"message":"积分余额不足，请先充值"}}""",
        )
        assertEquals("积分余额不足，请先充值", nested.message)

        val topLevel = ApiErrorParser.parse(
            statusCode = 503,
            errorBody = """{"error":"上游服务维护中"}""",
        )
        assertEquals("上游服务维护中", topLevel.message)
    }

    @Test
    fun `detects X-MFA-Required header case insensitively and Retry-After`() {
        val mfa = ApiErrorParser.parse(
            statusCode = 401,
            errorBody = """{"detail":"请输入两步验证码"}""",
            headers = mapOf("x-mfa-required" to "totp"),
        )
        assertTrue(mfa.mfaRequired)
        assertEquals("totp", mfa.mfaMethod)
        assertEquals("请输入两步验证码", mfa.message)
        assertNull(mfa.retryAfterSeconds)

        val rateLimited = ApiErrorParser.parse(
            statusCode = 429,
            errorBody = """{"detail":"请稍后再获取验证码"}""",
            headers = mapOf("Retry-After" to "45"),
        )
        assertEquals(429, rateLimited.statusCode)
        assertEquals(45, rateLimited.retryAfterSeconds)
        assertFalse(rateLimited.mfaRequired)
    }
}

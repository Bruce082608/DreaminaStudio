package xyz.dreaminastudio.core.model

import org.junit.Assert.assertEquals
import org.junit.Test

class ServerUrlResolveTest {

    private val prodConfig = ServerConfig(
        serverUrl = "https://dreaminastudio.xyz",
        apiPrefix = "/api",
    )

    private val emulatorConfig = ServerConfig(
        serverUrl = "http://10.0.2.2:8000",
        apiPrefix = "",
    )

    @Test
    fun `returns blank for empty or whitespace paths`() {
        assertEquals("", prodConfig.resolveUrl(""))
        assertEquals("", prodConfig.resolveUrl("   "))
        assertEquals("", emulatorConfig.resolveUrl(""))
    }

    @Test
    fun `returns absolute http and https urls unchanged`() {
        val httpsUrl = "https://cdn.example.com/videos/clip.mp4?token=abc"
        val httpUrl = "http://192.168.1.20:9000/outputs/a.png"
        assertEquals(httpsUrl, prodConfig.resolveUrl(httpsUrl))
        assertEquals(httpUrl, prodConfig.resolveUrl(httpUrl))
        assertEquals(httpsUrl, emulatorConfig.resolveUrl(httpsUrl))
    }

    @Test
    fun `resolves paths under production api prefix without doubling`() {
        assertEquals(
            "https://dreaminastudio.xyz/api/outputs/run-1/clip.mp4?expires=100&signature=xyz",
            prodConfig.resolveUrl("/api/outputs/run-1/clip.mp4?expires=100&signature=xyz"),
        )
        assertEquals(
            "https://dreaminastudio.xyz/api/outputs/run-1/clip.mp4",
            prodConfig.resolveUrl("/outputs/run-1/clip.mp4"),
        )
        assertEquals(
            "https://dreaminastudio.xyz/api/agent/uploads/ref-123/thumb",
            prodConfig.resolveUrl("agent/uploads/ref-123/thumb"),
        )
        assertEquals(
            "https://dreaminastudio.xyz/api",
            prodConfig.resolveUrl("/api"),
        )
    }

    @Test
    fun `resolves paths under emulator empty prefix stripping leading api segment`() {
        assertEquals(
            "http://10.0.2.2:8000/outputs/run-1/clip.mp4?expires=100&signature=xyz",
            emulatorConfig.resolveUrl("/api/outputs/run-1/clip.mp4?expires=100&signature=xyz"),
        )
        assertEquals(
            "http://10.0.2.2:8000/outputs/run-1/clip.mp4",
            emulatorConfig.resolveUrl("/outputs/run-1/clip.mp4"),
        )
        assertEquals(
            "http://10.0.2.2:8000/agent/uploads/ref-123/thumb",
            emulatorConfig.resolveUrl("agent/uploads/ref-123/thumb"),
        )
        assertEquals(
            "http://10.0.2.2:8000/",
            emulatorConfig.resolveUrl("/api"),
        )
    }

    @Test
    fun `handles trailing slashes and custom prefixes cleanly`() {
        val customConfig = ServerConfig(
            serverUrl = "https://studio.example.com/",
            apiPrefix = "/v2/",
        )
        assertEquals(
            "https://studio.example.com/v2/outputs/a.mp4",
            customConfig.resolveUrl("/v2/outputs/a.mp4"),
        )
        assertEquals(
            "https://studio.example.com/v2/outputs/a.mp4",
            customConfig.resolveUrl("/outputs/a.mp4"),
        )
        assertEquals(
            "https://studio.example.com/v2/outputs/a.mp4",
            customConfig.resolveUrl("/api/outputs/a.mp4"),
        )
    }
}

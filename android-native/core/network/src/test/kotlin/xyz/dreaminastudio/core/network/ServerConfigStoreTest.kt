package xyz.dreaminastudio.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.ServerConfig

class ServerConfigStoreTest {

    @Test
    fun migrateOnlyOfficialOriginsBeforeAuth() {
        assertEquals("https://dreamer3.com", ServerConfig.DEFAULT_SERVER_URL)
        assertEquals(ServerConfig.DEFAULT_SERVER_URL, ServerUrlNormalizer.normalizeBaseUrl("https://dreaminastudio.xyz/"))
        val old = ServerUrlNormalizer.normalizeInput("https://dreaminastudio.xyz/api/")
        assertEquals(ServerConfig.DEFAULT_SERVER_URL, old.serverUrl)
        assertEquals("/api", old.apiPrefix)
        for (url in listOf("https://dreaminastudio.xyz.example", "https://dreaminastudio.xyz:8443", "https://studio.test")) {
            assertEquals(url, ServerUrlNormalizer.normalizeBaseUrl(url))
        }
    }

    @Test
    fun `normalizes emulator host and infers empty api prefix`() {
        val normalized = ServerUrlNormalizer.normalizeInput("10.0.2.2:8000")
        assertEquals("http://10.0.2.2:8000", normalized.serverUrl)
        assertEquals("", normalized.apiPrefix)
        assertFalse(normalized.explicitPrefix)
    }

    @Test
    fun `normalizes trailing slashes on emulator url`() {
        val normalized = ServerUrlNormalizer.normalizeInput("http://10.0.2.2:8000///")
        assertEquals("http://10.0.2.2:8000", normalized.serverUrl)
        assertEquals("", normalized.apiPrefix)
    }

    @Test
    fun `normalizes production domain and infers api prefix`() {
        val normalized = ServerUrlNormalizer.normalizeInput("dreamer3.com")
        assertEquals("https://dreamer3.com", normalized.serverUrl)
        assertEquals("/api", normalized.apiPrefix)
        assertFalse(normalized.explicitPrefix)
    }

    @Test
    fun `extracts explicit api suffix from url path`() {
        val normalized = ServerUrlNormalizer.normalizeInput("https://dreamer3.com/api/")
        assertEquals("https://dreamer3.com", normalized.serverUrl)
        assertEquals("/api", normalized.apiPrefix)
        assertTrue(normalized.explicitPrefix)
    }

    @Test
    fun `extracts explicit api suffix from subpath`() {
        val normalized = ServerUrlNormalizer.normalizeInput("studio.example.com:8443/sub/api")
        assertEquals("https://studio.example.com:8443/sub", normalized.serverUrl)
        assertEquals("/api", normalized.apiPrefix)
        assertTrue(normalized.explicitPrefix)
    }

    @Test
    fun `infers empty prefix for localhost and port 8000`() {
        val localhost = ServerUrlNormalizer.normalizeInput("localhost:9000")
        assertEquals("http://localhost:9000", localhost.serverUrl)
        assertEquals("", localhost.apiPrefix)

        val lan8000 = ServerUrlNormalizer.normalizeInput("192.168.1.50:8000")
        assertEquals("http://192.168.1.50:8000", lan8000.serverUrl)
        assertEquals("", lan8000.apiPrefix)
    }

    @Test
    fun `explicit prefix parameter overrides inferred prefix`() {
        val normalized = ServerUrlNormalizer.normalizeInput("https://dreamer3.com", "")
        assertEquals("https://dreamer3.com", normalized.serverUrl)
        assertEquals("", normalized.apiPrefix)
        assertTrue(normalized.explicitPrefix)
    }

    @Test
    fun `rejects blank and unsupported schemes`() {
        assertThrows(IllegalArgumentException::class.java) {
            ServerUrlNormalizer.normalizeInput("   ")
        }
        assertThrows(IllegalArgumentException::class.java) {
            ServerUrlNormalizer.normalizeInput("ftp://dreamer3.com")
        }
    }

    @Test
    fun `resolves upstream relative download paths according to prefix`() {
        val prodConfig = ServerConfig("https://dreamer3.com", "/api")
        assertEquals(
            "https://dreamer3.com/api/app/android/download/app.apk",
            ServerUrlNormalizer.resolveUpstreamUrl("/api/app/android/download/app.apk", prodConfig),
        )

        val directConfig = ServerConfig("http://10.0.2.2:8000", "")
        assertEquals(
            "http://10.0.2.2:8000/app/android/download/app.apk",
            ServerUrlNormalizer.resolveUpstreamUrl("/api/app/android/download/app.apk", directConfig),
        )
        assertEquals(
            "https://cdn.example.com/app.apk",
            ServerUrlNormalizer.resolveUpstreamUrl("https://cdn.example.com/app.apk", directConfig),
        )
    }
}

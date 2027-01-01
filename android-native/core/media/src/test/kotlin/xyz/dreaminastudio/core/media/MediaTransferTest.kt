package xyz.dreaminastudio.core.media

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import xyz.dreaminastudio.core.network.SessionCallFactory

class MediaTransferTest {
    @get:Rule val directory = TemporaryFolder()
    private var currentLogin = Any()
    private var client = OkHttpClient()
    private val server = MockWebServer()
    private val progress = mutableListOf<MediaExportState>()

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    private fun read(response: MockResponse): String {
        server.enqueue(response)
        val output = ByteArrayOutputStream()
        runBlocking {
            flow<MediaExportState> {
                val calls = SessionCallFactory(client) { currentLogin }
                val session = MediaExportSession { currentLogin }
                streamUrlToOutput(calls, session, server.url("/media/clip.mp4").toString(), output)
            }.toList(progress)
        }
        return output.toString("UTF-8")
    }

    private fun reject(response: MockResponse) {
        progress.clear()
        assertThrows(IOException::class.java) { read(response) }
        assertFalse(progress.filterIsInstance<MediaExportState.InProgress>().any { it.percent == 100 })
    }

    @Test fun loginAndApiErrorsAreNeverSavedAsMedia() {
        for (mime in listOf("text/html; charset=UTF-8", "application/json", "application/problem+json")) {
            reject(MockResponse().setHeader("Content-Type", mime).setBody("error"))
        }
    }

    @Test fun partialOrUnverifiedRangeCannotBePublished() {
        for (range in listOf("bytes 0-3/24", "bytes 1-4/5", "bytes 0-3/*", "bytes 0-4/5")) {
            reject(MockResponse().setResponseCode(206).setHeader("Content-Range", range).setBody("clip"))
        }
        reject(MockResponse().setResponseCode(206).setBody("clip"))
    }

    @Test fun successfulStatusCannotOverrideIncompleteOrConflictingRange() {
        for (range in listOf("bytes 0-3/480", "bytes 1-4/5", "invalid")) {
            reject(MockResponse().setHeader("Content-Range", range).setBody("clip"))
        }
        reject(MockResponse().setHeader("Content-Range", "bytes 0-3/480")
            .addHeader("Content-Range", "bytes 0-3/4").setBody("clip"))
        reject(MockResponse().setHeader("Content-Type", "multipart/byteranges; boundary=abc").setBody("clip"))
        assertEquals("clip", read(MockResponse().setHeader("Content-Range", "bytes 0-3/4").setBody("clip")))
    }

    @Test fun validCompleteRangeAndStreamingBodyReachCompletion() {
        assertEquals("clip", read(MockResponse().setResponseCode(206).setHeader("Content-Range", "bytes 0-3/4").setBody("clip")))
        assertEquals("movie", read(MockResponse().setHeader("Content-Type", "video/mp4").setChunkedBody("movie", 2)))
        assertEquals("photo", read(MockResponse().setHeader("Content-Type", "application/octet-stream").setBody("photo")))
        assertEquals(100, (progress.last() as MediaExportState.InProgress).percent)
    }

    @Test fun emptyOrExpiredMediaNeverReportsCompletion() {
        reject(MockResponse().setResponseCode(204))
        reject(MockResponse().setBody(""))
        reject(MockResponse().setResponseCode(403).setBody("expired"))
    }

    @Test fun switchingUserWhileWaitingForMediaMustDiscardTheResponse() {
        client = client.newBuilder().addInterceptor { chain ->
            val response = chain.proceed(chain.request())
            currentLogin = Any()
            response
        }.build()
        reject(MockResponse().setBody("first user's media"))
        assertEquals(1, server.requestCount)
    }

    @Test fun changingLoginBeforeCollectionNeverSendsTheQueuedRequest() {
        val session = MediaExportSession { currentLogin }
        currentLogin = Any()
        server.enqueue(MockResponse().setBody("other user's media"))
        assertThrows(IOException::class.java) {
            runBlocking {
                flow<MediaExportState> {
                    streamUrlToOutput(client, session, server.url("/clip").toString(), ByteArrayOutputStream())
                }.collect()
            }
        }
        assertEquals(0, server.requestCount)
    }

    @Test fun loginChangeWhileFlushingCannotReportCompletion() {
        val output = object : ByteArrayOutputStream() {
            override fun flush() {
                super.flush()
                currentLogin = Any()
            }
        }
        server.enqueue(MockResponse().setBody("movie"))
        assertThrows(IOException::class.java) {
            runBlocking {
                flow<MediaExportState> {
                    streamUrlToOutput(client, MediaExportSession { currentLogin }, server.url("/clip").toString(), output)
                }.toList(progress)
            }
        }
        assertFalse(progress.filterIsInstance<MediaExportState.InProgress>().any { it.percent == 100 })
    }

    @Test fun closingViewerInterruptsBlockedDownloadBeforeReadTimeout() = runBlocking {
        server.enqueue(MockResponse().setBody("late").setBodyDelay(4, TimeUnit.SECONDS))
        val transfer = launch(Dispatchers.IO) {
            flow<MediaExportState> {
                streamUrlToOutput(
                    client, MediaExportSession { currentLogin }, server.url("/clip").toString(), ByteArrayOutputStream(),
                )
            }.collect()
        }
        assertTrue(server.takeRequest(3, TimeUnit.SECONDS) != null)
        val stopped = withTimeoutOrNull(1500) { transfer.cancelAndJoin(); true }
        assertEquals(true, stopped)
    }

    @Test fun sameNameBeforeEitherStreamOpensMustReserveDistinctFiles() {
        val original = directory.newFile("clip.mp4").apply { writeText("saved") }
        val first = allocateUniqueFile(directory.root, "clip.mp4")
        val second = allocateUniqueFile(directory.root, "clip.mp4")
        assertNotEquals(first, second)
        assertTrue(first.isFile && second.isFile)
        first.writeText("first")
        second.writeText("second")
        assertEquals("saved", original.readText())
        assertEquals("first", first.readText())
        assertEquals("second", second.readText())
    }
}

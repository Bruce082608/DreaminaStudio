package xyz.dreaminastudio.core.network

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.ResponseBody.Companion.asResponseBody
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import okio.ForwardingSource
import okio.buffer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.DirectorExecutionMode
import xyz.dreaminastudio.core.model.DirectorMessagePart
import xyz.dreaminastudio.core.model.DirectorModelChoice
import xyz.dreaminastudio.core.model.DirectorReasoningEffort
import xyz.dreaminastudio.core.model.DirectorVideoMode
import xyz.dreaminastudio.core.model.DirectorWireMessage

class VercelAiStreamParserTest {

    @Test
    fun `parses multi-step SSE stream into reasoning tool call and text parts`() {
        val rawLines = listOf(
            """{"type":"start","messageId":"msg-assistant-1"}""",
            """{"type":"start-step"}""",
            """{"type":"reasoning-start","id":"r-1"}""",
            """{"type":"reasoning-delta","id":"r-1","delta":"先分析"}""",
            """{"type":"reasoning-delta","id":"r-1","delta":"分镜需求"}""",
            """{"type":"reasoning-end","id":"r-1"}""",
            """{"type":"tool-input-start","toolCallId":"tc-1","toolName":"propose_production_plan"}""",
            """{"type":"tool-input-delta","toolCallId":"tc-1","inputTextDelta":"{\"title\":"}""",
            """{"type":"tool-input-delta","toolCallId":"tc-1","inputTextDelta":"\"水乡\"}"}""",
            """{"type":"tool-input-available","toolCallId":"tc-1","toolName":"propose_production_plan","input":{"title":"水乡"}}""",
            """{"type":"tool-output-available","toolCallId":"tc-1","output":{"actionId":"act-1","kind":"generation_plan","status":"pending"}}""",
            """{"type":"finish-step"}""",
            """{"type":"start-step"}""",
            """{"type":"text-start","id":"t-1"}""",
            """{"type":"text-delta","id":"t-1","delta":"已为你准备好"}""",
            """{"type":"text-delta","id":"t-1","delta":"制作方案。"}""",
            """{"type":"text-end","id":"t-1"}""",
            """{"type":"finish-step"}""",
            """{"type":"finish","finishReason":"stop"}""",
            """[DONE]""",
        )

        val accumulator = AssistantMessageStreamAccumulator(initialMessageId = "fallback-id")

        // Apply up to reasoning-delta to verify live streaming state.
        for (line in rawLines.subList(0, 5)) {
            val chunk = VercelAiStreamParser.parseDataLine(line)!!
            accumulator.apply(chunk)
        }
        val midReasoning = accumulator.snapshot()
        assertEquals("msg-assistant-1", midReasoning.id)
        val reasoningStreaming = midReasoning.parts[0] as DirectorMessagePart.Reasoning
        assertTrue(reasoningStreaming.isStreaming)
        assertEquals("先分析分镜需求", reasoningStreaming.text)

        // Apply up to tool-input-start to verify input-streaming state.
        accumulator.apply(VercelAiStreamParser.parseDataLine(rawLines[5])!!)
        val toolStartState = accumulator.apply(VercelAiStreamParser.parseDataLine(rawLines[6])!!)
        assertFalse((toolStartState.parts[0] as DirectorMessagePart.Reasoning).isStreaming)
        val toolStreaming = toolStartState.parts[1] as DirectorMessagePart.ToolCall
        assertEquals("input-streaming", toolStreaming.state)
        assertEquals("propose_production_plan", toolStreaming.toolName)

        // Apply the remaining chunks through [DONE].
        for (line in rawLines.subList(7, rawLines.size)) {
            val chunk = VercelAiStreamParser.parseDataLine(line)!!
            accumulator.apply(chunk)
        }

        val finalMessage = accumulator.snapshot()
        assertEquals("msg-assistant-1", finalMessage.id)
        assertEquals("assistant", finalMessage.role)
        assertEquals(3, finalMessage.parts.size)

        val reasoning = finalMessage.parts[0] as DirectorMessagePart.Reasoning
        assertEquals("先分析分镜需求", reasoning.text)
        assertFalse(reasoning.isStreaming)

        val toolCall = finalMessage.parts[1] as DirectorMessagePart.ToolCall
        assertEquals("tc-1", toolCall.toolCallId)
        assertEquals("propose_production_plan", toolCall.toolName)
        assertEquals("output-available", toolCall.state)
        assertEquals("水乡", (toolCall.input as JsonObject)["title"]?.jsonPrimitive?.content)
        assertEquals("act-1", (toolCall.output as JsonObject)["actionId"]?.jsonPrimitive?.content)

        val text = finalMessage.parts[2] as DirectorMessagePart.Text
        assertEquals("已为你准备好制作方案。", text.text)
        assertFalse(text.isStreaming)
    }

    @Test
    fun `handles tool errors stream errors and clears active streaming indicators`() {
        val accumulator = AssistantMessageStreamAccumulator(initialMessageId = "m-err")
        accumulator.apply(VercelAiStreamParser.parseDataLine("""{"type":"reasoning-start","id":"r-1"}""")!!)
        accumulator.apply(VercelAiStreamParser.parseDataLine("""{"type":"reasoning-delta","id":"r-1","delta":"思考中"}""")!!)
        accumulator.apply(
            VercelAiStreamParser.parseDataLine(
                """{"type":"tool-input-error","toolCallId":"tc-in-err","toolName":"revise_plan_shot","input":{"index":0},"errorText":"参数无效"}""",
            )!!,
        )
        accumulator.apply(
            VercelAiStreamParser.parseDataLine(
                """{"type":"tool-input-available","toolCallId":"tc-out-err","toolName":"get_my_balance","input":{}}""",
            )!!,
        )
        accumulator.apply(
            VercelAiStreamParser.parseDataLine(
                """{"type":"tool-output-error","toolCallId":"tc-out-err","errorText":"余额查询失败"}""",
            )!!,
        )
        val afterStreamError = accumulator.apply(
            VercelAiStreamParser.parseDataLine("""{"type":"error","errorText":"AI 导演回复失败，请稍后重试"}""")!!,
        )

        val reasoning = afterStreamError.parts[0] as DirectorMessagePart.Reasoning
        assertFalse(reasoning.isStreaming)

        val inputErrTool = afterStreamError.parts[1] as DirectorMessagePart.ToolCall
        assertEquals("output-error", inputErrTool.state)
        assertEquals("参数无效", inputErrTool.errorText)

        val outputErrTool = afterStreamError.parts[2] as DirectorMessagePart.ToolCall
        assertEquals("output-error", outputErrTool.state)
        assertEquals("余额查询失败", outputErrTool.errorText)
    }

    @Test
    fun `ignores malformed chunks blank lines and unknown chunk types safely`() {
        assertNull(VercelAiStreamParser.parseDataLine(""))
        assertNull(VercelAiStreamParser.parseDataLine("   "))
        assertNull(VercelAiStreamParser.parseDataLine("{not-valid-json"))
        assertNull(VercelAiStreamParser.parseDataLine("[]"))
        assertNull(VercelAiStreamParser.parseDataLine("""{"type":"unknown-future-chunk","foo":1}"""))
        assertNull(VercelAiStreamParser.parseDataLine("""{"type":"text-delta"}"""))
        assertNull(VercelAiStreamParser.parseDataLine("""{"type":"tool-input-start","toolCallId":"tc-1"}"""))
        assertEquals(VercelAiStreamChunk.Done, VercelAiStreamParser.parseDataLine("[DONE]"))
    }

    @Test
    fun `parseWireMessage converts stored assistant and user UIMessages`() {
        val assistantWire = DirectorWireMessage(
            id = "wire-a-1",
            role = "assistant",
            parts = listOf(
                JsonObject(mapOf("type" to JsonPrimitive("step-start"))),
                JsonObject(
                    mapOf(
                        "type" to JsonPrimitive("reasoning"),
                        "id" to JsonPrimitive("r-stored"),
                        "text" to JsonPrimitive("思考内容"),
                        "state" to JsonPrimitive("done"),
                    ),
                ),
                JsonObject(
                    mapOf(
                        "type" to JsonPrimitive("tool-propose_production_plan"),
                        "toolCallId" to JsonPrimitive("tc-stored-1"),
                        "state" to JsonPrimitive("output-available"),
                        "input" to JsonObject(mapOf("title" to JsonPrimitive("古镇茶馆"))),
                        "output" to JsonObject(mapOf("actionId" to JsonPrimitive("act-stored-1"))),
                    ),
                ),
                JsonObject(
                    mapOf(
                        "type" to JsonPrimitive("dynamic-tool"),
                        "toolName" to JsonPrimitive("ask_clarification"),
                        "toolCallId" to JsonPrimitive("tc-stored-2"),
                        "state" to JsonPrimitive("output-available"),
                        "output" to JsonObject(mapOf("question" to JsonPrimitive("选哪个风格？"))),
                    ),
                ),
                JsonObject(
                    mapOf(
                        "type" to JsonPrimitive("text"),
                        "text" to JsonPrimitive("方案已生成。"),
                        "state" to JsonPrimitive("done"),
                    ),
                ),
            ),
        )

        val assistantUi = VercelAiStreamParser.parseWireMessage(assistantWire)
        assertEquals("wire-a-1", assistantUi.id)
        assertEquals("assistant", assistantUi.role)
        assertEquals(4, assistantUi.parts.size)
        assertTrue(assistantUi.parts[0] is DirectorMessagePart.Reasoning)
        val planTool = assistantUi.parts[1] as DirectorMessagePart.ToolCall
        assertEquals("propose_production_plan", planTool.toolName)
        assertEquals("tc-stored-1", planTool.toolCallId)
        val clarifyTool = assistantUi.parts[2] as DirectorMessagePart.ToolCall
        assertEquals("ask_clarification", clarifyTool.toolName)
        val textPart = assistantUi.parts[3] as DirectorMessagePart.Text
        assertEquals("方案已生成。", textPart.text)
        assertFalse(textPart.isStreaming)

        val userWire = DirectorWireMessage(
            id = "wire-u-1",
            role = "user",
            parts = listOf(
                JsonObject(
                    mapOf(
                        "type" to JsonPrimitive("text"),
                        "text" to JsonPrimitive("拍个茶馆短片\n\n〔参考素材〕ref-2 | image | 茶壶.png"),
                    ),
                ),
            ),
            metadata = JsonObject(
                mapOf("referenceIds" to JsonArray(listOf(JsonPrimitive("ref-1")))),
            ),
        )
        val userUi = VercelAiStreamParser.parseWireMessage(userWire)
        assertEquals(listOf("ref-1", "ref-2"), userUi.referenceIds)
    }

    @Test
    fun `switching away from a silent stream closes its pending read immediately`() = runBlocking {
        val server = MockWebServer()
        server.start()
        try {
            server.enqueue(
                MockResponse().addHeader("Content-Type", "text/event-stream")
                    .setBodyDelay(3, java.util.concurrent.TimeUnit.SECONDS)
                    .setBody("data: [DONE]\n\n"),
            )
            val reading = CompletableDeferred<Unit>()
            val client = OkHttpClient.Builder().addInterceptor { chain ->
                val response = chain.proceed(chain.request().newBuilder().url(server.url("/studio-agent/chat")).build())
                val source = object : ForwardingSource(checkNotNull(response.body).source()) {
                    override fun read(sink: Buffer, byteCount: Long): Long {
                        reading.complete(Unit)
                        return super.read(sink, byteCount)
                    }
                }
                response.newBuilder().body(source.buffer().asResponseBody()).build()
            }.build()
            val repository = DirectorRepository(
                api = retrofit2.Retrofit.Builder().baseUrl(server.url("/")).build().create(DreaminaApi::class.java),
                chatStreamClient = DirectorChatStreamClient(client),
            )
            val stream = launch(Dispatchers.IO) {
                repository.streamChat("conversation-test", "本地测试").toList()
            }
            assertNotNull("Stream did not start reading", withTimeoutOrNull(2000) { reading.await() })
            stream.cancel()
            assertTrue("Cancelled request still blocked on network input", withTimeoutOrNull(900) {
                stream.join()
                true
            } == true)
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `only a successful director terminal event releases the durable scoped turn`() = runTest {
        val dir = java.nio.file.Files.createTempDirectory("chat-turns").toFile()
        val server = MockWebServer()
        server.start()
        try {
            val client = OkHttpClient.Builder().addInterceptor { chain ->
                chain.proceed(chain.request().newBuilder().url(server.url("/studio-agent/chat")).build())
            }.build()
            val api = retrofit2.Retrofit.Builder().baseUrl(server.url("/")).build().create(DreaminaApi::class.java)
            val text = "按顺序试拍一次"
            suspend fun send(
                scope: String = "server-A/alice",
                conversation: String = "conversation-first",
                refs: List<String> = listOf("file-A", "file-B"),
                mode: DirectorExecutionMode = DirectorExecutionMode.CONFIRM,
                body: String = "",
                completed: Boolean = false,
            ): String {
                server.enqueue(MockResponse().addHeader("Content-Type", "text/event-stream").setBody(body))
                // Recreate the repository each time, with a fresh local echo ID.
                val repo = DirectorRepository(api, DirectorChatStreamClient(client)) { dir }
                val events = repo.streamChat(
                    conversationId = conversation, userText = text, referenceIds = refs, submissionScope = scope,
                    executionMode = mode,
                ).toList()
                val raw = server.takeRequest().body.readUtf8()
                assertEquals(
                    if (mode == DirectorExecutionMode.AUTO) "auto" else "confirm",
                    DreaminaJson.instance.parseToJsonElement(raw).jsonObject["executionMode"]?.jsonPrimitive?.content,
                )
                val request = DreaminaJson.instance.decodeFromString(
                    xyz.dreaminastudio.core.model.DirectorChatRequest.serializer(),
                    raw,
                )
                assertEquals(conversation, request.id)
                assertEquals(request.messageId, request.messages.single().id)
                assertEquals(completed, events.last() is DirectorChatStreamEvent.Completed)
                return request.messageId
            }
            val original = send()
            val done = "data: [DONE]\n\n"
            assertEquals(original, send(body = "data: {\"type\":\"error\",\"errorText\":\"重试\"}\n\n$done"))
            assertEquals(original, send(body = "data: {\"type\":\"finish\",\"finishReason\":\"stop\"}\n\n"))
            assertFalse(original == send(scope = "server-A/bob"))
            assertFalse(original == send(scope = "server-B/alice"))
            assertFalse(original == send(conversation = "conversation-second"))
            assertFalse(original == send(refs = listOf("file-B", "file-A")))
            assertFalse(original == send(refs = listOf("file-C", "file-B")))
            val automatic = send(mode = DirectorExecutionMode.AUTO)
            assertFalse(original == automatic)
            assertEquals(automatic, send(mode = DirectorExecutionMode.AUTO))
            assertEquals(original, send())
            assertEquals(original, send(body = done, completed = true))
            assertFalse(original == send())
            assertTrue(dir.listFiles()!!.all { file ->
                listOf(text, "file-A", "alice").none { it in file.name || it in file.readText() }
            })
        } finally {
            server.shutdown()
            dir.deleteRecursively()
        }
    }

    @Test
    fun `truncated director reply preserves partial content but never reports completion`() = runTest {
        val server = MockWebServer()
        server.start()
        try {
            server.enqueue(
                MockResponse().addHeader("Content-Type", "text/event-stream")
                    .setBody(
                        "data: {\"type\":\"start\",\"messageId\":\"reply\"}\n\n" +
                            "data: {\"type\":\"text-start\",\"id\":\"t\"}\n\n" +
                            "data: {\"type\":\"text-delta\",\"id\":\"t\",\"delta\":\"半条回复\"}\n\n",
                    ),
            )
            val client = OkHttpClient.Builder().addInterceptor { chain ->
                chain.proceed(chain.request().newBuilder().url(server.url("/studio-agent/chat")).build())
            }.build()
            val repository = DirectorRepository(
                api = retrofit2.Retrofit.Builder().baseUrl(server.url("/")).build().create(DreaminaApi::class.java),
                chatStreamClient = DirectorChatStreamClient(client),
            )
            val events = repository.streamChat(
                conversationId = "conversation-test", userMessageId = "turn-A", userText = "试拍一次",
                referenceIds = listOf("ref-A", "ref-B", "ref-A"),
            ).toList()
            val request = server.takeRequest()
            val body = request.body.readUtf8()
            assertEquals(1, server.requestCount)
            assertTrue(body.contains(""""id":"conversation-test""""))
            assertTrue(body.contains(""""messageId":"turn-A""""))
            assertTrue(body.contains(""""id":"turn-A""""))
            assertTrue(body.contains(""""referenceIds":["ref-A","ref-B"]"""))
            assertTrue("Expected interrupted stream, got ${events.last()}", events.last() is DirectorChatStreamEvent.Failed)
            val partial = (events.last() as DirectorChatStreamEvent.Failed).partialMessage
            assertEquals("半条回复", (partial!!.parts.single() as DirectorMessagePart.Text).text)
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `DirectorChatStreamClient streams SSE response and handles non-2xx FastAPI error`() = runTest {
        val server = MockWebServer()
        server.start()
        try {
            val sseBody = buildString {
                append("data: {\"type\":\"start\",\"messageId\":\"a-1\"}\n\n")
                append("data: {\"type\":\"text-start\",\"id\":\"t-1\"}\n\n")
                append("data: {\"type\":\"text-delta\",\"id\":\"t-1\",\"delta\":\"你好\"}\n\n")
                append("data: {\"type\":\"text-end\",\"id\":\"t-1\"}\n\n")
                append("data: {\"type\":\"finish\",\"finishReason\":\"stop\"}\n\n")
                append("data: [DONE]\n\n")
            }
            server.enqueue(
                MockResponse()
                    .setResponseCode(200)
                    .addHeader("Content-Type", "text/event-stream")
                    .setBody(sseBody),
            )

            val client = OkHttpClient.Builder()
                .addInterceptor { chain ->
                    val original = chain.request()
                    val targetUrl = server.url("/studio-agent/chat")
                    chain.proceed(original.newBuilder().url(targetUrl).build())
                }
                .build()
            val streamClient = DirectorChatStreamClient(client)
            val repository = DirectorRepository(
                api = retrofit2.Retrofit.Builder()
                    .baseUrl(server.url("/"))
                    .build()
                    .create(DreaminaApi::class.java),
                chatStreamClient = streamClient,
            )

            val events = repository.streamChat(
                conversationId = "conv-12345678",
                userText = "帮我设计分镜",
                userMessageId = "u-1",
                referenceIds = listOf("ref-a"),
                reasoningEffort = DirectorReasoningEffort.MAX,
                videoMode = DirectorVideoMode.FRAMES2VIDEO,
                modelChoice = DirectorModelChoice.NORMAL,
            ).toList()

            val recorded = server.takeRequest()
            val sentJson = recorded.body.readUtf8()
            // An omitted value inherits the previous client's paid mode on the server.
            assertEquals("confirm", DreaminaJson.instance.parseToJsonElement(sentJson)
                .jsonObject["executionMode"]?.jsonPrimitive?.content)
            assertTrue(sentJson.contains(""""trigger":"submit-message""""))
            assertTrue(sentJson.contains(""""reasoningEffort":"max""""))
            assertTrue(sentJson.contains(""""videoMode":"frames2video""""))
            assertTrue(sentJson.contains(""""referenceIds":["ref-a"]"""))

            val completed = events.last() as DirectorChatStreamEvent.Completed
            assertEquals("stop", completed.finishReason)
            assertEquals("a-1", completed.message.id)
            assertEquals("你好", (completed.message.parts.single() as DirectorMessagePart.Text).text)

            // Non-2xx FastAPI error body
            server.enqueue(
                MockResponse()
                    .setResponseCode(409)
                    .setBody("""{"detail":"上一条消息还在回复中，请稍候"}"""),
            )
            val failedEvents = repository.streamChat(
                conversationId = "conv-12345678",
                userText = "再发一条",
            ).toList()
            val failed = failedEvents.single() as DirectorChatStreamEvent.Failed
            assertEquals(409, failed.error.statusCode)
            assertEquals("上一条消息还在回复中，请稍候", failed.error.message)
        } finally {
            server.shutdown()
        }
    }
}

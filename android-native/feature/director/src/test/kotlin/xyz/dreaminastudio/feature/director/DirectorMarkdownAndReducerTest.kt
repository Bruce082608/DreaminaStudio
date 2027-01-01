package xyz.dreaminastudio.feature.director

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.AgentUploadResponse
import xyz.dreaminastudio.core.model.DirectorConversationDetail
import xyz.dreaminastudio.core.model.DirectorConversationSummary
import xyz.dreaminastudio.core.model.DirectorExecutionMode
import xyz.dreaminastudio.core.model.DirectorMessagePart
import xyz.dreaminastudio.core.model.DirectorUiMessage
import xyz.dreaminastudio.core.model.StudioActionView
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.StudioShotRunSummary
import xyz.dreaminastudio.core.model.StudioShotTake
import xyz.dreaminastudio.core.model.TakeQuoteResponse
import xyz.dreaminastudio.core.model.UploadedReferenceItem
import xyz.dreaminastudio.core.network.DreaminaJson

class DirectorMarkdownAndReducerTest {
    @Test
    fun showTheOriginalLimitAndCostBeforeReenablingRecurringRetries() {
        val view = DreaminaJson.instance.decodeFromString(
            StudioActionView.serializer(),
            """{"status":"running","autoFollow":false,"autoExecute":true,"retryNotice":"仅限一次。"}""",
        )
        for (status in listOf("pending", "running", "partial")) {
            val note = view.copy(status = status).retryPolicyNote()
            assertTrue(note.contains("仅限一次"))
            assertTrue(note.contains("重试总次数不限"))
            assertTrue(note.contains("可能额外扣积分"))
        }
        val enabled = view.copy(autoFollow = true)
        assertFalse(enabled.retryPolicyNote().contains("仅限一次"))
        assertTrue(enabled.retryPolicyNote().contains("可能额外扣积分"))
        val confirmed = enabled.copy(status = "pending", autoExecute = false, maxAutoRetries = 4)
        assertTrue(confirmed.retryPolicyNote().contains("每项最多 4 次"))
        assertFalse(confirmed.retryPolicyNote().contains("不限"))
    }

    @Test
    fun `paid execution requires an explicit choice for this conversation and never comes from history`() {
        val remote = DreaminaJson.instance.decodeFromString(
            DirectorConversationDetail.serializer(),
            """{"id":"web-chat","executionMode":"auto","videoMode":"preset"}""",
        )
        val opened = DirectorUiState().switchedTo(remote.id, ConversationSwitch(detail = remote))
        assertEquals(DirectorExecutionMode.CONFIRM, opened.executionMode)
        val selected = opened.chooseExecutionMode(remote.id, DirectorExecutionMode.AUTO)
        assertEquals(DirectorExecutionMode.AUTO, selected.executionMode)
        assertEquals(opened, selected.chooseExecutionMode(remote.id, DirectorExecutionMode.CONFIRM))
        val switched = selected.switchedTo("new-chat")
        assertEquals(DirectorExecutionMode.CONFIRM, switched.executionMode)
        assertEquals(switched, switched.chooseExecutionMode(remote.id, DirectorExecutionMode.AUTO))
        val restored = switched.switchedTo(remote.id, ConversationSwitch(detail = remote))
        assertEquals(DirectorExecutionMode.CONFIRM, restored.executionMode)
        assertEquals(DirectorExecutionMode.CONFIRM, DirectorUiState(conversationId = remote.id).executionMode)
        listOf(
            opened.openingConversation(),
            opened.copy(pendingSwitch = ConversationSwitch()),
            opened.copy(isStreaming = true),
        ).forEach { busy ->
            assertEquals(busy, busy.chooseExecutionMode(remote.id, DirectorExecutionMode.AUTO))
        }
    }

    @Test
    fun `missing upload ID leaves a retryable item with its original key and blocks partial submission`() {
        val local = UploadedReferenceItem("local-key", name = "image.png", isUploading = true)
        val invalid = local.withDirectorUpload(AgentUploadResponse(" ", ""))
        assertNotNull(invalid.error)
        assertNull(invalid.id)
        assertFalse(invalid.isUploading)
        val state = DirectorUiState(draftInput = "拍摄", attachments = listOf(invalid))
        assertFalse(state.canSend)
        val retried = invalid.withDirectorUpload(AgentUploadResponse(" ref-B ", ""))
        assertEquals(local.localKey, retried.localKey)
        assertEquals("ref-B", retried.id)
        assertNull(retried.error)
        assertTrue(state.copy(attachments = listOf(retried)).canSend)
    }

    @Test
    fun `sending empties the composer and a late acknowledgement keeps a newer draft`() {
        val first = UploadedReferenceItem("first", id = "source", name = "look.png")
        val next = UploadedReferenceItem("next", id = "replacement", name = "look.png")
        val sent = DirectorUiState(conversationId = "a", draftInput = "已发送", attachments = listOf(first))
            .beginTurn("已发送", listOf(first))
        assertTrue(sent.isStreaming)
        assertEquals("", sent.draftInput)
        assertTrue(sent.attachments.isEmpty())
        assertTrue(sent.needsDraftConfirmation("b"))
        val done = sent.copy(draftInput = "后续草稿", attachments = listOf(next)).acknowledgeTurn("a")
        assertEquals("后续草稿", done.draftInput)
        assertEquals(listOf(next), done.attachments)
        assertFalse(done.isStreaming)
        assertNull(done.inFlightDraft)
        val other = sent.copy(conversationId = "b")
        assertEquals(other, other.acknowledgeTurn("a"))
        // A quick action must not replace an unrelated draft.
        assertEquals("草稿", DirectorUiState(draftInput = "草稿").beginTurn(null, emptyList()).draftInput)
    }

    @Test
    fun `an unanswered message returns unchanged without replacing a newer draft`() {
        val first = UploadedReferenceItem("first", id = "source", name = "look.png")
        val sent = DirectorUiState(conversationId = "a", draftInput = "拍一只猫 ", attachments = listOf(first))
            .beginTurn("拍一只猫 ", listOf(first))
        val failed = sent.returnTurn()
        assertEquals("拍一只猫 ", failed.draftInput)
        assertEquals(listOf(first), failed.attachments)
        assertTrue(failed.canSend)
        assertNull(failed.heldDraft)
        val held = sent.copy(draftInput = "另一个想法").returnTurn()
        assertEquals("另一个想法", held.draftInput)
        val swapped = held.swapHeldDraft()
        assertEquals("拍一只猫 ", swapped.draftInput)
        assertEquals(listOf(first), swapped.attachments)
        assertEquals("另一个想法", swapped.heldDraft?.text)
        assertNull(failed.returnTurn().heldDraft)
    }


    @Test
    fun `restoring a session cannot send another deployment its last conversation ID`() {
        val first = conversationStorageKey("alice", "https://first.test/api")
        val stored = mapOf(first to "old-plan-conversation")
        assertEquals("old-plan-conversation", stored[conversationStorageKey("alice", "https://first.test/api")])
        assertNull(stored[conversationStorageKey("alice", "https://second.test/api")])
        assertNull(stored[conversationStorageKey("alice", "https://first.test/alternate")])
        assertNull(stored[conversationStorageKey("bob", "https://first.test/api")])
        assertNull(stored["active_conversation_alice"])
    }

    @Test
    fun `failed conversation selection keeps the send target aligned with the visible draft and uploaded assets`() {
        val state = DirectorUiState(
            conversationId = "old", draftInput = "仅供旧方案使用",
            attachments = listOf(UploadedReferenceItem("local", id = "private", name = "reference")),
            pinnedPlanActionId = "old-plan",
        )
        val loading = state.openingConversation()
        assertFalse(loading.canSend)
        val failed = loading.copy(isLoadingConversation = false, errorMessage = "offline")
        assertTrue(failed.canSend)
        assertEquals("old", failed.conversationId)
        assertEquals(state.attachments, failed.attachments)
        assertEquals(state.draftInput, failed.draftInput)
        assertEquals("old-plan", failed.pinnedPlanActionId)
    }

    @Test
    fun `an action confirmation arriving after a conversation switch cannot repopulate the old plan`() {
        val older = StudioActionView(actionId = "old-plan", status = "pending")
        val state = DirectorUiState(conversationId = "old", actionViews = mapOf(older.actionId to older))
        val delayed = older.copy(status = "running", updatedAt = 77.0)
        assertEquals(delayed, state.withUpdatedAction(delayed).actionViews["old-plan"])
        val switched = state.switchedTo("new")
        assertEquals(switched, switched.withUpdatedAction(delayed))
        val pinned = switched.copy(pinnedPlanActionId = "new-plan")
        val newPlan = delayed.copy(actionId = "new-plan")
        assertEquals(newPlan, pinned.withUpdatedAction(newPlan).actionViews["new-plan"])
    }

    @Test
    fun `switching to another conversation requires draft confirmation and resets only conversation state`() {
        val state = DirectorUiState(
            conversationId = "old", foreground = true, pinnedPlanActionId = "old-plan",
            conversations = listOf(DirectorConversationSummary(id = "new")),
            attachments = listOf(UploadedReferenceItem("upload", name = "reference", isUploading = true)),
            actionViews = mapOf("old-plan" to StudioActionView(actionId = "old-plan")),
            isFollowing = true,
        )
        assertTrue(state.needsDraftConfirmation("new"))
        assertFalse(state.needsDraftConfirmation("old"))
        assertTrue(state.copy(attachments = emptyList(), draftInput = "brief").needsDraftConfirmation(null))
        val waiting = state.openingConversation().copy(isLoadingConversation = false, pendingSwitch = ConversationSwitch())
        assertEquals(state, waiting.copy(pendingSwitch = null))
        val switched = waiting.switchedTo("new")
        assertNull(switched.pendingSwitch)
        assertEquals("new", switched.conversationId)
        assertFalse(switched.hasUploadingAttachments)
        assertFalse(switched.needsDraftConfirmation(null))
        assertTrue(switched.visiblePlanIds().isEmpty())
        assertTrue(switched.actionViews.isEmpty())
        assertFalse(switched.isFollowing)
        assertTrue(switched.foreground)
        assertEquals(state.conversations, switched.conversations)
        val briefAsset = UploadedReferenceItem("brief", id = "new-id", name = "new-asset")
        val brief = ConversationSwitch(brief = "new brief", briefAttachments = listOf(briefAsset))
        val withBrief = waiting.switchedTo("new", brief)
        assertEquals("new brief", withBrief.draftInput)
        assertEquals(listOf(briefAsset), withBrief.attachments)
        assertTrue(withBrief.canSend)
        assertFalse(withBrief.copy(pendingSwitch = ConversationSwitch()).canSend)
    }

    private fun pausedPlan(reason: String): StudioActionView = DreaminaJson.instance.decodeFromString(
        StudioActionView.serializer(),
        """{"actionId":"p","updatedAt":52.1,"status":"partial","phase":"video",
            "pauseReason":"请在「比较版本」中重新采用已有视频",
            "shots":[{"index":1,"state":"failed","run":null,"preferredRunId":null,$reason,
            "takes":[{"id":"existing","kind":"video","status":"completed"}]}]}""",
    )

    @Test
    fun `a deleted preferred video directs users to existing versions`() {
        val plan = pausedPlan(""""reselectTake":true""")
        assertEquals("待选版本", formatShotStatusText(plan.shots.single()))
        assertFalse(plan.canApprovePlan)
        assertFalse(DirectorMessageReducer.needsActionPolling(plan))
    }

    @Test
    fun `a deleted preferred video invalidates a quote even if the action timestamp is unchanged`() {
        val plan = pausedPlan(""""reselectTake":true""")
        val target = ShotTakesTarget("p", StudioPlanShot(index = 1, preferredRunId = "deleted"), plan.updatedAt)
        val request = TrialAttempts().bind(target, "video", TakeQuoteResponse(10, plan.updatedAt))
        val state = DirectorUiState(takesSheet = target, takesQuote = request, actionViews = mapOf("p" to plan))
        assertNull(state.withLatestShot().takesQuote)
    }

    @Test
    fun `a paused settlement remains visible and refreshes until the refund is confirmed`() {
        val pending = pausedPlan(""""refundPending":true""")
        val manual = pausedPlan(""""manualSettlement":"manual_reconciliation"""")
        val refunded = pausedPlan(""""manualSettlement":"manual_refunded"""")
        assertFalse(pending.canApprovePlan)
        assertFalse(manual.canApprovePlan)
        assertTrue(refunded.canApprovePlan)
        assertEquals("等待退款", formatShotStatusText(pending.shots.single()))
        assertEquals("等待核对", formatShotStatusText(manual.shots.single()))
        assertTrue(DirectorMessageReducer.needsActionPolling(pending))
        assertTrue(DirectorMessageReducer.needsActionPolling(manual))
        assertFalse(DirectorMessageReducer.needsActionPolling(refunded))
        assertFalse(DirectorMessageReducer.actionChargeSignature(manual) == DirectorMessageReducer.actionChargeSignature(refunded))
    }

    @Test
    fun `resume refreshes a distinct set of visible plans without discarding the draft or editor`() {
        val plan = pausedPlan(""""reselectTake":true""")
        val shot = plan.shots.single()
        val state = DirectorUiState(
            pinnedPlanActionId = "p", editingShot = ShotEditorTarget("editor", shot, 43.0),
            takesSheet = ShotTakesTarget("p", shot, plan.updatedAt),
            draftInput = "未发送的创作要求", actionViews = mapOf("p" to plan),
        )
        assertTrue(state.visiblePlanIds().isEmpty())
        val resumed = state.copy(foreground = true)
        assertEquals(setOf("p", "editor"), resumed.visiblePlanIds())
        assertTrue(resumed.copy(isLoadingConversation = true).visiblePlanIds().isEmpty())
        assertEquals(setOf("p"), resumed.copy(busyActionIds = setOf("editor")).visiblePlanIds())
        val corrected = shot.copy(reselectTake = false, preferredRunId = "existing")
        val updated = plan.copy(shots = listOf(corrected), updatedAt = 52.2, pauseReason = null)
        val refreshed = resumed.copy(actionViews = mapOf("p" to updated)).withLatestShot()
        assertEquals("existing", refreshed.takesSheet?.shot?.preferredRunId)
        assertEquals(state.draftInput, refreshed.draftInput)
        assertEquals(state.editingShot, refreshed.editingShot)
        assertTrue(updated.canApprovePlan)
        val directorFollowing = updated.copy(awaitingRetryFollowup = true)
        assertFalse(directorFollowing.canApprovePlan)
        assertTrue(DirectorMessageReducer.needsActionPolling(directorFollowing))
    }

    @Test
    fun `a retry reuses the nonce across quote changes and reopening only for the same trial`() {
        val trials = TrialAttempts()
        val target = ShotTakesTarget("p", StudioPlanShot(index = 1), 90.1)
        val quote = TakeQuoteResponse(credits = 10, updatedAt = 90.1)
        val request = requireNotNull(trials.bind(target, "video", quote))
        val reopened = target.copy(sheetId = "reopened")
        val retry = trials.bind(reopened, "video", quote.copy(credits = 13))
        assertEquals(request.copy(expectedCredits = 13), retry)
        assertNull(trials.bind(target, "video", quote.copy(updatedAt = 90.2)))
        assertFalse(request.nonce == trials.bind(target, "frame", quote)?.nonce)
        assertFalse(request.nonce == trials.bind(target.copy(actionId = "other"), "video", quote)?.nonce)
        trials.acknowledge(request)
        assertFalse(request.nonce == trials.bind(target, "video", quote)?.nonce)
    }

    @Test
    fun `a changed plan invalidates a quote even if the prompt and price match`() {
        val shot = StudioPlanShot(index = 1, prompt = "海边", duration = 5)
        val target = ShotTakesTarget("p", shot, 90.1)
        val action = StudioActionView(actionId = "p", shots = listOf(shot), updatedAt = 90.1)
        val request = TrialAttempts().bind(target, "video", TakeQuoteResponse(10, 90.1))
        val state = DirectorUiState(takesSheet = target, takesQuote = request, actionViews = mapOf("p" to action))
        assertEquals(request, state.withLatestShot().takesQuote)
        val newer = action.copy(updatedAt = 90.2, shots = listOf(shot.copy(duration = 4)))
        val after = state.copy(actionViews = mapOf("p" to newer)).withLatestShot()
        assertNull(after.takesQuote)
        assertEquals(4, after.takesSheet?.shot?.duration)
        assertTrue(after.takesError.orEmpty().contains("方案已更新"))
        assertNull(state.copy(actionViews = mapOf("p" to action.copy(status = "superseded"))).withLatestShot().takesQuote)
    }

    @Test
    fun `parseMarkdownBlocks parses headings rules and paragraphs`() {
        val md = """
            # 分镜总览
            ## 第一幕
            ### 镜头 01
            ---
            晨雾笼罩古镇石桥，船夫缓缓摇橹穿过水面。
            镜头缓慢推进。
        """.trimIndent()

        val blocks = parseMarkdownBlocks(md)
        assertEquals(5, blocks.size)
        assertEquals(MarkdownBlock.Heading(1, "分镜总览"), blocks[0])
        assertEquals(MarkdownBlock.Heading(2, "第一幕"), blocks[1])
        assertEquals(MarkdownBlock.Heading(3, "镜头 01"), blocks[2])
        assertEquals(MarkdownBlock.HorizontalRule, blocks[3])
        assertEquals(
            MarkdownBlock.Paragraph("晨雾笼罩古镇石桥，船夫缓缓摇橹穿过水面。\n镜头缓慢推进。"),
            blocks[4],
        )
    }

    @Test
    fun `parseMarkdownBlocks parses bullet and ordered lists`() {
        val md = """
            - 主体：江南乌篷船
            - 光影：清晨暖金色逆光

            1. 建立远景
            2. 人物近景特写
        """.trimIndent()

        val blocks = parseMarkdownBlocks(md)
        assertEquals(2, blocks.size)
        assertEquals(
            MarkdownBlock.BulletList(listOf("主体：江南乌篷船", "光影：清晨暖金色逆光")),
            blocks[0],
        )
        assertEquals(
            MarkdownBlock.OrderedList(listOf(1 to "建立远景", 2 to "人物近景特写")),
            blocks[1],
        )
    }

    @Test
    fun `parseMarkdownBlocks parses blockquotes and fenced prompt blocks including streaming unclosed`() {
        val md = """
            > 导演说明：保持电影胶片质感

            ```prompt
            清晨薄雾中的江南水乡，一叶乌篷船缓缓驶过石拱桥。
            ```

            ```
            正在流式输出中的第二段提示词
        """.trimIndent()

        val blocks = parseMarkdownBlocks(md)
        assertEquals(3, blocks.size)
        assertEquals(MarkdownBlock.Blockquote(listOf("导演说明：保持电影胶片质感")), blocks[0])
        assertEquals(
            MarkdownBlock.FencedCode(
                info = "prompt",
                code = "清晨薄雾中的江南水乡，一叶乌篷船缓缓驶过石拱桥。",
                isClosed = true,
            ),
            blocks[1],
        )
        assertEquals(
            MarkdownBlock.FencedCode(
                info = "",
                code = "正在流式输出中的第二段提示词",
                isClosed = false,
            ),
            blocks[2],
        )
    }

    @Test
    fun `parseInlineSpans parses bold italic code and links`() {
        val spans = parseInlineSpans("请用 **电影感** 配合 *缓慢推镜* 和 `720p` 查看 [参考文档](https://dreamer3.com)")
        assertEquals(
            listOf(
                InlineMarkdownSpan.Text("请用 "),
                InlineMarkdownSpan.Bold("电影感"),
                InlineMarkdownSpan.Text(" 配合 "),
                InlineMarkdownSpan.Italic("缓慢推镜"),
                InlineMarkdownSpan.Text(" 和 "),
                InlineMarkdownSpan.Code("720p"),
                InlineMarkdownSpan.Text(" 查看 "),
                InlineMarkdownSpan.Link("参考文档", "https://dreamer3.com"),
            ),
            spans,
        )
    }

    @Test
    fun `extractActionViews extracts valid plan and skips errored outputs`() {
        val validPlanOutput = JsonObject(
            mapOf(
                "actionId" to JsonPrimitive("act-1"),
                "kind" to JsonPrimitive("generation_plan"),
                "status" to JsonPrimitive("pending"),
                "title" to JsonPrimitive("江南水乡短片"),
                "totalCredits" to JsonPrimitive(30),
                "updatedAt" to JsonPrimitive(100.0),
            ),
        )
        val erroredPlanOutput = JsonObject(
            mapOf(
                "actionId" to JsonPrimitive("act-err"),
                "kind" to JsonPrimitive("generation_plan"),
                "error" to JsonPrimitive("参数无效"),
            ),
        )
        val messages = listOf(
            DirectorUiMessage(
                id = "m1",
                role = "assistant",
                parts = listOf(
                    DirectorMessagePart.ToolCall(
                        toolCallId = "tc-1",
                        toolName = "propose_production_plan",
                        state = "output-available",
                        output = validPlanOutput,
                    ),
                    DirectorMessagePart.ToolCall(
                        toolCallId = "tc-2",
                        toolName = "propose_production_plan",
                        state = "output-available",
                        output = erroredPlanOutput,
                    ),
                ),
            ),
        )

        val extracted = DirectorMessageReducer.extractActionViews(messages)
        assertEquals(1, extracted.size)
        val plan = extracted["act-1"]
        assertNotNull(plan)
        assertEquals("江南水乡短片", plan?.title)
        assertEquals(30, plan?.totalCredits)
    }

    @Test
    fun `mergeActionView keeps newer timestamp and preserves shots on equal timestamp`() {
        val existingWithShots = StudioActionView(
            actionId = "act-1",
            status = "running",
            updatedAt = 200.0,
            shots = listOf(StudioPlanShot(index = 0, title = "镜头 1")),
        )
        val staleIncoming = StudioActionView(
            actionId = "act-1",
            status = "pending",
            updatedAt = 150.0,
        )
        val emptySameTimestamp = StudioActionView(
            actionId = "act-1",
            status = "running",
            updatedAt = 200.0,
            shots = emptyList(),
        )
        val newerIncoming = StudioActionView(
            actionId = "act-1",
            status = "completed",
            updatedAt = 250.0,
            shots = listOf(StudioPlanShot(index = 0, title = "镜头 1")),
        )

        assertEquals(existingWithShots, DirectorMessageReducer.mergeActionView(existingWithShots, staleIncoming))
        assertEquals(existingWithShots, DirectorMessageReducer.mergeActionView(existingWithShots, emptySameTimestamp))
        assertEquals(newerIncoming, DirectorMessageReducer.mergeActionView(existingWithShots, newerIncoming))
    }

    @Test
    fun `findLatestClarification returns question only when last message is assistant`() {
        val clarificationOutput = JsonObject(
            mapOf(
                "question" to JsonPrimitive("想要什么节奏的配乐？"),
                "options" to JsonArray(
                    listOf(
                        JsonPrimitive("舒缓古风"),
                        JsonPrimitive("现代电子"),
                    ),
                ),
            ),
        )
        val assistantMsg = DirectorUiMessage(
            id = "a1",
            role = "assistant",
            parts = listOf(
                DirectorMessagePart.ToolCall(
                    toolCallId = "q-1",
                    toolName = "ask_clarification",
                    state = "output-available",
                    output = clarificationOutput,
                ),
            ),
        )
        val userFollowUp = DirectorUiMessage(
            id = "u2",
            role = "user",
            parts = listOf(DirectorMessagePart.Text("t2", "舒缓古风")),
        )

        val active = DirectorMessageReducer.findLatestClarification(listOf(assistantMsg))
        assertNotNull(active)
        assertEquals("想要什么节奏的配乐？", active?.question)
        assertEquals(listOf("舒缓古风", "现代电子"), active?.options)

        assertNull(DirectorMessageReducer.findLatestClarification(listOf(assistantMsg, userFollowUp)))
    }

    @Test
    fun `needsActionPolling detects running status active runs and active takes`() {
        val completedView = StudioActionView(
            actionId = "a1",
            status = "completed",
            shots = listOf(
                StudioPlanShot(
                    index = 0,
                    run = StudioShotRunSummary(id = "r1", status = "completed"),
                    takes = listOf(StudioShotTake(id = "t1", status = "completed")),
                ),
            ),
        )
        assertFalse(DirectorMessageReducer.needsActionPolling(completedView))

        val runningPlan = completedView.copy(status = "running")
        assertTrue(DirectorMessageReducer.needsActionPolling(runningPlan))

        val activeTakePlan = completedView.copy(
            shots = listOf(
                StudioPlanShot(
                    index = 0,
                    takes = listOf(StudioShotTake(id = "t2", status = "generating")),
                ),
            ),
        )
        assertTrue(DirectorMessageReducer.needsActionPolling(activeTakePlan))
    }

    @Test
    fun `sortConversations places pinned conversations first then orders by updatedAt`() {
        val list = listOf(
            DirectorConversationSummary(id = "1", title = "普通旧", updatedAt = 100.0),
            DirectorConversationSummary(id = "2", title = "普通新", updatedAt = 300.0),
            DirectorConversationSummary(id = "3", title = "置顶旧", pinned = true, pinnedAt = 50.0, updatedAt = 50.0),
            DirectorConversationSummary(id = "4", title = "置顶新", pinned = true, pinnedAt = 150.0, updatedAt = 80.0),
        )

        val sorted = DirectorMessageReducer.sortConversations(list)
        assertEquals(listOf("4", "3", "2", "1"), sorted.map { it.id })
    }
}

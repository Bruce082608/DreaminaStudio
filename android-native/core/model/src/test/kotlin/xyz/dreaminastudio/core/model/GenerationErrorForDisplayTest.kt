package xyz.dreaminastudio.core.model

import org.junit.Assert.assertEquals
import org.junit.Test

class GenerationErrorForDisplayTest {
    @Test
    fun keepsTheReasonAndRefundButDropsTheProviderPayload() {
        val run = AgentRun(
            error = "视频生成失败：参考视频无法读取\n{\"projectId\":\"private\",\"upstream\":{}}",
            creditRefund = 100,
        )
        assertEquals("视频生成失败：参考视频无法读取。已退回 100 积分。", run.displayError)
    }

    @Test
    fun summarizesComplianceAndOldEditFailures() {
        assertEquals(
            "生成服务暂时不可用，请稍后重试。",
            generationErrorForDisplay("api error: ret=4010, message=AigcComplianceConfirmationRequired"),
        )
        assertEquals(
            "视频编辑需要沿用原视频的比例和时长，请确认待编辑的视频后重试。",
            generationErrorForDisplay(
                "模型识别到这是视频编辑任务，比例必须传 adaptive，时长必须传 -1。\n{\"upstream\":{}}",
            ),
        )
        assertEquals("任务生成失败，请稍后重试。", generationErrorForDisplay("{\"upstream\":{}}"))
    }
}

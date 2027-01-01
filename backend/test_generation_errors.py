import json
import unittest
from pathlib import Path

from backend.generation_errors import (
    CATALOG, extract_reason, failure_allows_auto_retry, failure_kind, public_generation_error, viewer_error,
)
from backend import jimeng_cli, studio_actions


class GenerationErrorTest(unittest.TestCase):
    def test_task_viewer_hides_raw_edit_error_for_all_accounts(self):
        from backend.schemas import AgentRun, AgentRunScene
        from backend.video_service import run_for_viewer

        upstream = (
            "模型根据提示词识别到这是视频编辑任务。比例（ratio）必须传 adaptive 或不传，"
            "时长（duration）必须传 -1 或不传。"
        )
        raw = json.dumps({"fail_reason": upstream, "upstream": {"projectId": "private"}}, ensure_ascii=False)
        run = AgentRun(
            id="edit", userId="owner", userEmail="owner@example.com", idea="编辑视频",
            duration=5, style="", ratio="16:9", error=raw, createdAt=1, updatedAt=1,
            scenes=[AgentRunScene(id="scene", number="1", time="", title="", prompt="", duration=5, error=raw)],
        )
        visible = run_for_viewer(run)
        self.assertEqual(visible.error, visible.scenes[0].error)
        self.assertIn("沿用原视频", visible.error)
        self.assertNotIn("private", visible.error)
        self.assertEqual(run.error, raw)

    def test_other_input_rejections_stop_without_losing_specific_error_messages(self):
        for message in (
            "输入内容未通过即梦内容审核，请调整提示词或参考素材", "泽西参数校验未通过",
            "InputTextSensitiveContentDetected.PolicyViolation", "duration must be between 4 and 30",
            "--video_resolution is required", "Error: --image must not be empty", "ratio is invalid",
            "Error: resolution_type is required\nRun dreamina --help for usage.",
            "Wan 3.0 参考视频总时长不能超过 15 秒",
            "Seedance 2.0 单个视频时长需要在 1.8-15.2 秒之间",
            {"data": {"fail_reason": "pre-TNS check did not pass"}},
        ):
            with self.subTest(reason=message):
                self.assertFalse(failure_allows_auto_retry(message))
                self.assertIn("修改", studio_actions.classify_failure(message)[1])
        for message in (
            "生成结果未通过即梦内容审核，请调整提示词或参考素材",
            "OutputTextSensitiveContentDetected.PolicyViolation", "video upload connection timed out",
            "prompt service missing a required network connection", "image download failed: invalid response",
            "no token supports model", "download path not supported by video service",
        ):
            with self.subTest(reason=message):
                self.assertTrue(failure_allows_auto_retry(message))

    def test_edit_parameter_rejection_matches_either_field_but_not_generic_errors(self):
        for message in (
            "模型根据提示词识别到这是视频编辑任务。该任务下输出时长必须跟随待编辑视频，因此时长（duration）必须传 -1 或不传。",
            "视频编辑任务的比例（ratio）必须传 `adaptive` 或不传。",
            "Video editing: duration must be -1.",
        ):
            with self.subTest(message=message):
                self.assertEqual(failure_kind(message), "video_edit_parameters")
                self.assertFalse(failure_allows_auto_retry(message))
        for message in (
            "duration must be between 4 and 30",
            "视频编辑任务的焦点敏感，审核失败",
            "视频编辑任务的 duration 必须传 -10",
        ):
            self.assertNotEqual(failure_kind(message), "video_edit_parameters")

    def test_invalid_inputs_cannot_be_retried_as_is_or_mistaken_for_an_unknown_receipt(self):
        for message in (
            "即梦参数校验未通过：图片尺寸不支持", "missing duration metadata", "方舟参数校验未通过",
            "MiniMax 参数校验未通过", "提示词含身份声明被 MiniMax 拒绝", "InputImageSensitiveContentDetected.PrivacyInformation",
            "InputTextIpBlock", "pre-TNS check did not pass", "输入内容未通过方舟内容审核", "参考音频未通过 MiniMax 内容审核",
        ):
            with self.subTest(reason=message):
                self.assertFalse(failure_allows_auto_retry(message))
                cause, advice = studio_actions.classify_failure(message)
                self.assertIn("修改", advice)
                self.assertNotIn("受理", advice)
                self.assertTrue(cause)
        for message in ("post-tns check did not pass", "生成结果未通过方舟内容审核", "生成结果未通过 MiniMax 内容审核",
                        "upload phase, no file upload", "saveResourceRef failed", "网络超时", "服务繁忙"):
            with self.subTest(transient=message):
                self.assertTrue(failure_allows_auto_retry(message))
        self.assertIn("受理", studio_actions.classify_failure("提交响应不确定，避免重复扣费")[1])

    def test_stale_event_without_error_cannot_retry_a_rejected_input_at_either_end_of_a_round(self):
        shot = {"index": 0, "status": "submitted", "runId": "failed", "outcome": "failed",
                "error": "MiniMax 参数校验未通过"}
        payload = {"shots": [shot], "perShotRetries": True, "autoExecute": True}
        event = {"type": "shot_failed", "shot": 0, "runId": "failed"}
        self.assertFalse(studio_actions.event_needs_retry(payload, event))
        shot.update(autoRetries=studio_actions.MAX_AUTO_RETRIES)
        self.assertFalse(studio_actions.retry_limit_event(payload, event))
        self.assertEqual(studio_actions._settle_status(payload, None), "partial")
        self.assertIn("修改", payload["pauseReason"])

    def test_novel_item_feedback_survives_wrapping_history_and_notices(self):
        detail = '第2张参考图中的"蓝发角色"涉及游戏IP，未通过本次版权审核。'
        summary = '生成结果未通过即梦内容审核，请调整提示词或参考素材'
        envelope = {'fail_reason': summary, 'upstream': {'context': {'invocation_id': 'private'},
                    'data': {'items': [{'status': 'failed', 'error_message': detail, 'runId': 'private'}]}}}
        raw = '视频生成失败：' + summary + '\n' + detail + '\n' + json.dumps(envelope, ensure_ascii=False)
        expected = '即梦反馈：' + detail
        for value in (raw, envelope, json.dumps(envelope), summary + '\n' + detail, expected):
            self.assertEqual(public_generation_error(value), expected)
        self.assertEqual(failure_kind(raw), 'moderation')
        self.assertEqual(studio_actions.readable_error(raw), expected)
        self.assertEqual(viewer_error(raw + '\n已自动退回 90 积分。'), expected + '已自动退回 90 积分。')
        action = {'id': 'act', 'payload': {'shots': [{'title': '窗边', 'index': 0, 'runId': 'last'}]}}
        event = {'type': 'shot_failed', 'shot': 0, 'runId': 'older', 'error': raw}
        notice = studio_actions.describe_events(action, [event])
        self.assertIn(expected, notice)
        self.assertNotIn('private', notice)

    def test_jimeng_feedback_filters_internal_diagnostics_and_never_invents_a_reason(self):
        summary = '输入内容未通过即梦内容审核，请调整提示词或参考素材'
        for message in ('', '核对 https://private/path', '诊断 /app/data/private', 'logid=private',
                        '授权 Authorization: Bearer private', '账号 token=private'):
            text = public_generation_error({'fail_reason': summary, 'upstream': {'data': {'items': [
                {'error_message': message, 'key': 'private'},
            ]}}})
            self.assertNotIn('private', text)
            self.assertIn('未提供更具体', text)
        self.assertEqual(public_generation_error({'fail_reason': summary, 'upstream': {
            'data': {'items': [{'error_message': '即梦生成账号积分不足'}]}}}), '服务器功能维护中，请稍等。')
        self.assertEqual(public_generation_error({'fail_reason': summary, 'upstream': {
            'data': {'items': [{'error_message': '输入内容可能涉及第三方享有权利的内容。'}]}}}),
            '即梦反馈：输入内容可能涉及第三方享有权利的内容。')
        self.assertEqual(public_generation_error(summary + '\n第2张参考图片不合规。 logid=private'),
                         '即梦反馈：第2张参考图片不合规。')

    def test_shared_official_samples(self):
        samples = json.loads(Path(__file__).with_name('generation_error_samples.json').read_text(encoding='utf-8'))
        for sample in samples:
            with self.subTest(sample=sample):
                expected = next(rule['message'] for rule in CATALOG if rule['id'] == sample['kind'])
                self.assertEqual(failure_kind(sample['input']), sample['kind'])
                self.assertEqual(public_generation_error(sample['input']), expected)

    def test_terminal_reason_wins_over_outer_success(self):
        payload = {'message': 'success', 'data': {'gen_status': 'fail', 'fail_reason': 'pre-TNS check did not pass'}}
        self.assertEqual(extract_reason(payload), 'pre-TNS check did not pass')
        self.assertEqual(jimeng_cli.cli_error_detail(json.dumps(payload), ''), 'pre-TNS check did not pass')
        self.assertEqual(extract_reason({'data': {'results': [payload]}}), 'pre-TNS check did not pass')

    def test_new_errors_keep_code_and_reason(self):
        self.assertEqual(public_generation_error({'ret': 9898, 'message': 'NewProviderFailure'}), '即梦返回错误 9898：NewProviderFailure')
        self.assertEqual(public_generation_error('duration must be between 4 and 30'), '时长超出允许范围（4 至 30），请调整后重试。')

    def test_risk_is_not_content_moderation_or_an_invented_binding_requirement(self):
        cause, advice = studio_actions.classify_failure('risk control blocked')
        self.assertIn('异常行为', cause)
        self.assertNotIn('审核', cause)
        self.assertIn('原提示词', advice)
        self.assertNotIn('绑定', jimeng_cli.friendly_generation_failure_detail('api error ret=4013'))

    def test_notice_preserves_actual_chinese_failure_reason(self):
        for reason in ['pre-TNS check did not pass', 'resource store failed: saveResourceRef fail', 'AigcComplianceConfirmationRequired']:
            action = {'id': 'plan', 'payload': {'shots': [{'index': 0, 'title': '镜头', 'runId': 'new', 'request': {}}]}}
            event = {'type': 'shot_failed', 'shot': 0, 'runId': 'old', 'error': reason}
            notice = studio_actions.describe_events(action, [event])
            self.assertIn(public_generation_error(reason), notice)
            self.assertNotIn('生成服务暂不可用', notice)

    def test_cli_detail_keeps_multiline_error_not_only_help_hint(self):
        text = 'Error: resolution_type is required\nRun dreamina --help for usage.'
        self.assertEqual(jimeng_cli.cli_error_detail('', text), text)

    def test_admin_error_preserves_full_stderr_beyond_display_length(self):
        from backend.agent_service import generation_error_detail
        detail = 'raw diagnostic ' * 100 + ' logid=keep-the-last-log'
        error = jimeng_cli.JimengCliError('CLI failed', detail=detail, result={'fail_reason': 'actual reason'})
        stored = generation_error_detail(error)
        self.assertIn(detail, stored)
        self.assertIn('actual reason', stored)


class GenerationErrorAsyncTest(unittest.IsolatedAsyncioTestCase):
    async def test_exit_zero_api_rejection_preserves_actual_reason(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(jimeng_cli.JimengCliGenerationFailed) as raised:
                await jimeng_cli.wait_for_dreamina_result(
                    command=['dreamina'], initial_result={'ret': 9898, 'message': 'NewProviderFailure'},
                    output_dir=Path(directory), public_root=None, public_url_prefix='/outputs', timeout_seconds=1,
                )
        self.assertEqual(raised.exception.reason, 'api error: ret=9898, message=NewProviderFailure')
        self.assertEqual(raised.exception.result['ret'], 9898)

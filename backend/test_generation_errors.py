import json
import unittest
from pathlib import Path

from backend.generation_errors import CATALOG, extract_reason, failure_kind, public_generation_error
from backend import jimeng_cli, studio_actions


class GenerationErrorTest(unittest.TestCase):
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

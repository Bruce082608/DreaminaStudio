"""Paid CLI replies must be complete and unambiguous before binding a receipt."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import jimeng_cli as cli
from backend.cli_json import generation_objects
from backend.test_jimeng_cli import FakeCliProcess


class GenerationJsonTest(unittest.IsolatedAsyncioTestCase):
    def test_multiline_replies_and_log_prefixes_still_work(self):
        output = (
            '\x1b[?25l[2026-12-29 16:00:00] [INFO] preparing [1/2]\x1b[2K\x1b[?25h\n'
            '\x1b[32m[done]\x1b[0m {"submit_id":17}\n'
            'result: {\n "data": [{"taskId":"17", "gen_status":"success", '
            '"prompt":"braces: } { and [ ]"}]\n}\nfinished\n'
        )
        reply = cli._generation_reply(output, '[DEBUG] {"ret":0}')
        self.assertEqual(cli.find_submit_id(reply), "17")
        self.assertEqual(cli.find_generation_status(reply), "success")
        # The non-generation status/list APIs may contain many different tasks.
        tasks = cli.parse_json_value('tasks: [{"submit_id":"A"},{"submit_id":"B"}]')
        self.assertEqual(len(tasks), 2)

    def test_generation_parser_rejects_unframed_keys_and_ambiguous_blocks(self):
        for raw in (
            '"submit_id":"A","data":{"submit_id":"B"}',
            '{"submit_id":"A"}\n{"taskId":"B"}',
            '{"submit_id":"A","task_id":"B"}',
            ' {"submit_id":"A","data":{"runId":"x","runId":"y"}}',
            '{"submit_id":"A","data":NaN}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                generation_objects(raw)

    async def test_interrupted_output_cannot_bind_a_nested_or_overwritten_receipt(self):
        for output in (
            '{"submit_id":"A","data":{"submit_id":"B"}',
            '[{"submit_id":"A"},{"submit_id":"B"}',
            '{"submit_id":"A","submit_id":"B"}',
            '{"submit_id":"A","submit\\u005fid":"B"}',
            '{"data":{"submit_id":"A"},"data":{"submit_id":"B"}}',
            '{"submit_id":"A","data":{"taskId":" "}}',
            '{"submit_id":"A","data":{"taskId":false}}',
            '{"submit_id":"A","data":{"taskId":""}}',
            '{"submit_id":"A","data":{"taskId":null}}',
            '{"submit_id":"A\\u0000B"}',
            '{"submit_id":"A"}\n{"submit_id":"B',
        ):
            accepted = []
            with self.subTest(output=output):
                with self.assertRaises(cli.JimengCliSubmissionUncertain):
                    await cli._preserve_failed_command_receipt(output, accepted.append)
                self.assertEqual(accepted, [])

    async def test_separate_streams_cannot_complete_each_others_receipts(self):
        for backend in ("legacy", "dreamina"):
            for code in (0, 1):
                accepted = []
                process = FakeCliProcess(code, b'{"submit_id":', b'"other"}')
                with (
                    self.subTest(backend=backend, code=code), tempfile.TemporaryDirectory() as folder,
                    patch.object(cli, "cli_working_directory", return_value=Path(folder)),
                    patch.object(cli, "reference_image_cache_root", return_value=Path(folder)),
                    patch.object(cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as launch,
                    patch.object(cli, "wait_for_dreamina_result", AsyncMock()) as poll,
                ):
                    with self.assertRaises(cli.JimengCliSubmissionUncertain):
                        await cli.generate_video(
                            prompt="test", duration=5, ratio="16:9", model="seedance2.0fast",
                            region="cn", output_dir=Path(folder), cli_backend=backend,
                            command_override=["fake"], on_submit=accepted.append,
                        )
                    self.assertEqual(accepted, [])
                    self.assertEqual(launch.await_count, 1)
                    poll.assert_not_awaited()

    async def test_poll_rejects_incomplete_and_duplicate_outer_objects(self):
        nested = b'{"submit_id":"owned","gen_status":"success","video_url":"https://media.example/wrong.mp4"}'
        failed = b'{"submit_id":"owned","gen_status":"failed","fail_reason":"AigcComplianceConfirmationRequired"}'
        for process in (
            FakeCliProcess(stdout=b'{"submit_id":"other","data":' + nested),
            FakeCliProcess(stdout=b'{"submit_id":"other",' + nested[1:]),
            FakeCliProcess(1, b'{"submit_id":"other","data":' + failed),
            FakeCliProcess(1, b'{"submit_id":"other",' + failed[1:]),
        ):
            with (
                self.subTest(response=process.stdout), tempfile.TemporaryDirectory() as folder,
                patch.object(cli, "cli_working_directory", return_value=Path(folder)),
                patch.object(cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)),
                patch.object(cli.asyncio, "sleep", AsyncMock()),
            ):
                with self.assertRaises(cli.JimengCliTaskPending) as pending:
                    await cli.resume_dreamina_video(
                        submit_id="owned", output_dir=Path(folder), public_root=Path(folder), command_override=["fake"],
                    )
                self.assertEqual(pending.exception.submit_id, "owned")

    async def test_query_diagnostics_do_not_expose_raw_stderr_or_signed_urls(self):
        secret = "TEST-PRIVATE-DIAGNOSTIC"
        process = FakeCliProcess(1, stderr=f"gateway failed https://media.example/?token={secret}".encode())
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(cli, "cli_working_directory", return_value=Path(folder)),
            patch.object(cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as launch,
            patch.object(cli.asyncio, "sleep", AsyncMock()),
            patch.object(cli, "QUERY_RETRY_ATTEMPTS", 2),
            self.assertLogs(cli.logger, "WARNING") as captured,
            self.assertRaises(cli.JimengCliTaskPending) as pending,
        ):
            await cli.resume_dreamina_video(
                submit_id="owned", output_dir=Path(folder), public_root=Path(folder), command_override=["fake"],
            )
        self.assertEqual(pending.exception.submit_id, "owned")
        self.assertEqual(launch.await_count, 2)
        self.assertNotIn(secret, str(captured.output))
        self.assertNotIn(secret, str(pending.exception))
        self.assertNotIn(secret, pending.exception.detail)

    async def test_polling_login_loss_does_not_pass_raw_diagnostics_to_the_account_pool(self):
        secret = "TEST-PRIVATE-LOGIN-DATA"
        process = FakeCliProcess(1, stderr=f"{cli.OFFICIAL_LOGIN_REQUIRED_MARKER} token={secret}".encode())
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(cli, "cli_working_directory", return_value=Path(folder)),
            patch.object(cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)),
            patch.object(cli.asyncio, "sleep", AsyncMock()),
            self.assertRaises(cli.JimengCliOfficialLoginRequired) as expired,
        ):
            await cli.resume_dreamina_video(
                submit_id="owned", output_dir=Path(folder), public_root=Path(folder), command_override=["fake"],
            )
        self.assertIn("登录已失效", str(expired.exception))
        self.assertNotIn(secret, str(expired.exception))
        self.assertNotIn(secret, expired.exception.detail or "")

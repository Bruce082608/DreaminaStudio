import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import jimeng_cli
from backend import patch_jimeng_cli
from backend.test_video_container import MP4_BYTES
from backend.dreamina_capabilities import (
    CapabilityError,
    GenerationRequest,
    validate_generation_request_params,
)


def write_official_token(home_dir: Path, *, logged_in: bool) -> Path:
    """Create an official CLI token file inside one isolated HOME."""
    credentials = home_dir / ".local" / "share" / "dreamina" / "byted_cli_user_token.json"
    credentials.parent.mkdir(parents=True, exist_ok=True)
    if logged_in:
        credentials.write_text(
            '{"access_token":"valid-token","token_expires_at":"2999-01-01T00:00:00Z"}',
            encoding="utf-8",
        )
    else:
        credentials.write_text(
            '{"device_code":"pending-device-flow","user_code":"ABCD"}',
            encoding="utf-8",
        )
    return credentials


class FakeCliProcess:
    def __init__(self, returncode=0, stdout=b"", stderr=b""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    async def communicate(self):
        return self.stdout, self.stderr

    def kill(self):
        self.returncode = -9


class JimengCliTest(unittest.IsolatedAsyncioTestCase):
    def test_compliance_failure_has_account_specific_guidance_and_preserves_log_id(self):
        reason = (
            "api error: ret=4010, message=AigcComplianceConfirmationRequired, "
            "aigc compliance confirmation required, logid=202610240455351720180000028694952"
        )
        failure = jimeng_cli.JimengCliGenerationFailed(
            submit_id="compliance-submit", reason=reason, result={"fail_reason": reason},
        )
        self.assertIn("错误码 4010", str(failure))
        self.assertIn("实际调用的即梦账号", str(failure))
        self.assertIn("首次生成及一次性合规授权", str(failure))
        self.assertIn("202610240455351720180000028694952", str(failure))
        self.assertEqual(failure.reason, reason)
        self.assertFalse(failure.retry_with_new_submission)
        self.assertFalse(failure.retry_with_same_submission)
        self.assertIn("合规确认", jimeng_cli.friendly_generation_failure_detail(reason))
        self.assertEqual(jimeng_cli.friendly_generation_failure_detail("task 4010"), "task 4010")

    async def test_nonzero_cli_compliance_error_is_actionable_and_keeps_raw_detail(self):
        reason = "api error: ret=4010, message=AigcComplianceConfirmationRequired, logid=503123"
        process = FakeCliProcess(returncode=1, stderr=reason.encode())
        with patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)):
            with self.assertRaises(jimeng_cli.JimengCliComplianceConfirmationRequired) as raised:
                await jimeng_cli.run_cli_json(["dreamina", "text2video"])
        self.assertEqual(raised.exception.detail, reason)
        self.assertIn("合规确认", str(raised.exception))

    async def test_compliance_rejection_during_query_is_not_reported_as_pending(self):
        failure = jimeng_cli.JimengCliComplianceConfirmationRequired(
            "aigc compliance confirmation required"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.object(jimeng_cli, "run_cli_json", AsyncMock(side_effect=failure)) as runner,
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
            ):
                with self.assertRaises(jimeng_cli.JimengCliComplianceConfirmationRequired):
                    await jimeng_cli.wait_for_dreamina_result(
                        command=["dreamina"],
                        initial_result={"submit_id": "compliance-query", "gen_status": "querying"},
                        output_dir=Path(temp_dir),
                        public_root=Path(temp_dir),
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                    )
                runner.assert_awaited_once()

    async def test_terminal_compliance_failure_is_not_polled_again(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(jimeng_cli, "run_cli_json", AsyncMock()) as runner:
                with self.assertRaises(jimeng_cli.JimengCliGenerationFailed) as raised:
                    await jimeng_cli.wait_for_dreamina_result(
                        command=["dreamina"],
                        initial_result={
                            "submit_id": "compliance-submit",
                            "gen_status": "fail",
                            "fail_reason": "api error: ret=4010, message=AigcComplianceConfirmationRequired",
                        },
                        output_dir=Path(temp_dir),
                        public_root=Path(temp_dir),
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                    )
                runner.assert_not_awaited()
        self.assertIn("合规确认", str(raised.exception))
        self.assertFalse(raised.exception.retry_with_new_submission)

    def test_legacy_model_ids_are_explicit_and_never_fall_back(self):
        self.assertEqual(
            jimeng_cli.legacy_cli_model_id("seedance2.5"),
            "jimeng-video-seedance-2.5",
        )
        self.assertEqual(
            jimeng_cli.legacy_cli_model_id("seedance2.0fast"),
            "jimeng-video-seedance-2.0-fast",
        )
        with self.assertRaises(jimeng_cli.JimengCliError):
            jimeng_cli.legacy_cli_model_id("future-model")

    def test_cli_error_detail_extracts_nested_message_from_multiline_json(self):
        output = """
CLI output
{
  "object": "jimeng_cli_result",
  "data": {
    "message": "omni_reference 模式不支持当前模型"
  }
}
"""

        self.assertEqual(
            jimeng_cli.cli_error_detail(output, ""),
            "omni_reference 模式不支持当前模型",
        )

    def test_4013_error_has_clear_chinese_message(self):
        detail = jimeng_cli.friendly_generation_failure_detail(
            "[请求失败]: 生成失败，疑似存在异常行为，请重新尝试 (错误码: 4013)"
        )

        self.assertIn("即梦官方拒绝", detail)
        self.assertIn("错误码 4013", detail)
        self.assertIn("疑似异常行为", detail)
        self.assertNotIn("绑定剪映账号", detail)
        self.assertEqual(jimeng_cli.friendly_generation_failure_detail("task 4013"), "task 4013")

    def test_seedance_mini_accepts_reference_images(self):
        jimeng_cli.validate_generation_request("seedance2.0mini", has_references=True)
        self.assertEqual(
            jimeng_cli.legacy_cli_model_id("seedance2.0mini"),
            "jimeng-video-seedance-2.0-mini",
        )

    def test_all_advertised_models_accept_reference_images(self):
        expected = {
            "seedance2.5",
            "seedance2.0",
            "seedance2.0_vip",
            "seedance2.0fast",
            "seedance2.0fast_vip",
            "seedance2.0mini",
        }
        self.assertEqual(set(jimeng_cli.LEGACY_CLI_MODEL_IDS), expected)
        self.assertEqual(jimeng_cli.REFERENCE_CAPABLE_MODELS, expected)
        for model in expected:
            jimeng_cli.validate_generation_request(model, has_references=True)

    def test_vip_models_use_their_distinct_cli_ids(self):
        self.assertEqual(
            jimeng_cli.legacy_cli_model_id("seedance2.0_vip"),
            "jimeng-video-seedance-2.0-vip",
        )
        self.assertEqual(
            jimeng_cli.legacy_cli_model_id("seedance2.0fast_vip"),
            "jimeng-video-seedance-2.0-fast-vip",
        )
        self.assertEqual(
            jimeng_cli.legacy_cli_model_id("jimeng-video-seedance-2.0-vip"),
            "jimeng-video-seedance-2.0-vip",
        )
        self.assertEqual(
            jimeng_cli.legacy_cli_model_id("jimeng-video-seedance-2.0-fast-vip"),
            "jimeng-video-seedance-2.0-fast-vip",
        )

    def test_cli_patch_uses_current_fast_5_second_benefit(self):
        self.assertEqual(
            patch_jimeng_cli.FAST_VIDEO_BENEFIT,
            "seedance_20_fast_720p_output",
        )

    def test_cli_patch_adds_current_roi_query_for_every_video_model(self):
        source = Path(patch_jimeng_cli.__file__).read_text(encoding="utf-8")

        self.assertEqual(
            patch_jimeng_cli.VIDEO_ROI_SCENARIO,
            "image_video_generation",
        )
        self.assertEqual(
            patch_jimeng_cli.VIDEO_ROI_FEATURE_ENTRANCE,
            "to-generate",
        )
        self.assertEqual(patch_jimeng_cli.VIDEO_ROI_TOOL_ID, "tool_video")
        self.assertIn('generate_id: `gen-${{util_default.uuid()}}`', source)
        self.assertIn("babi_param: JSON.stringify", source)
        self.assertIn('model_id: model', source)
        self.assertIn('generate_type: roiGenerateType', source)
        self.assertNotIn("babi_param: encodeURIComponent", source)

    def test_cli_patch_resolves_the_cookie_user_identity(self):
        source = Path(patch_jimeng_cli.__file__).read_text(encoding="utf-8")
        self.assertIn("COOKIE_USER_ID_BY_TOKEN", source)
        self.assertIn("resolveCookieUserId", source)
        self.assertIn('uri !== "/passport/account/info/v2"', source)
        self.assertEqual(
            patch_jimeng_cli.FAST_REFERENCE_BENEFIT,
            "seedance_20_fast_720p_output",
        )
        self.assertEqual(
            patch_jimeng_cli.FAST_MODEL_KEY,
            "dreamina_seedance_40",
        )
        self.assertEqual(
            patch_jimeng_cli.FAST_VIP_MODEL_KEY,
            "dreamina_seedance_40_vision",
        )
        self.assertEqual(
            patch_jimeng_cli.PRO_MODEL_KEY,
            "dreamina_seedance_40_pro",
        )
        self.assertEqual(
            patch_jimeng_cli.PRO_VIP_MODEL_KEY,
            "dreamina_seedance_40_pro_vision",
        )
        # Standard and VIP tiers must never share a request key, otherwise the
        # official platform bills standard generations at the VIP credit rate.
        self.assertNotEqual(
            patch_jimeng_cli.FAST_MODEL_KEY,
            patch_jimeng_cli.FAST_VIP_MODEL_KEY,
        )
        self.assertNotEqual(
            patch_jimeng_cli.PRO_MODEL_KEY,
            patch_jimeng_cli.PRO_VIP_MODEL_KEY,
        )
        self.assertEqual(
            patch_jimeng_cli.FAST_VIP_5_SECOND_BENEFIT,
            "seedance_20_fast_720p_output",
        )
        self.assertEqual(
            patch_jimeng_cli.PRO_REFERENCE_BENEFIT,
            "seedance_20_pro_720p_output",
        )
        self.assertEqual(
            patch_jimeng_cli.PRO_VIP_REFERENCE_BENEFIT,
            "seedance_20_pro_720p_output",
        )
        self.assertEqual(
            patch_jimeng_cli.MINI_REFERENCE_BENEFIT,
            "seedance_20_mini_720p_output",
        )

    def test_cli_patch_reuses_browser_device_identity_without_session_override(self):
        source = Path(patch_jimeng_cli.__file__).read_text(encoding="utf-8")

        self.assertIn("resolveBrowserCookies", source)
        self.assertIn("getCookieWebId", source)
        self.assertIn("JIMENG_BROWSER_COOKIES_FILE", source)
        self.assertIn("{ webId: getCookieWebId(tokenWithRegion) }", source)
        for protected_name in (
            "sessionid",
            "sessionid_ss",
            "sid_tt",
            "sid_guard",
            "uid_tt",
            "uid_tt_ss",
        ):
            self.assertNotIn(f'  "{protected_name}",', source)

    def test_cli_patch_expands_current_vision_models_to_all_platform_aliases(self):
        source = Path(patch_jimeng_cli.__file__).read_text(encoding="utf-8")

        self.assertIn("expandCurrentSeedanceAliases", source)
        self.assertIn(
            'const videoIds = expandCurrentSeedanceAliases(videoModels.map',
            source,
        )
        self.assertIn(
            '["jimeng-video-seedance-2.0", "jimeng-video-seedance-2.0-vip"]',
            source,
        )
        self.assertIn(
            '["jimeng-video-seedance-2.0-fast", "jimeng-video-seedance-2.0-fast-vip"]',
            source,
        )

    async def test_legacy_reference_submission_uses_normalized_model_and_prepared_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "original.png"
            prepared = root / "prepared.jpg"
            source.write_bytes(b"original")
            prepared.write_bytes(b"prepared")
            payload = json.dumps(
                {
                    "data": {"video_url": "https://media.example/video.mp4"},
                    "task_id": "official-history-1",
                }
            ).encode()
            process = FakeCliProcess(stdout=payload)
            submitted_ids = []

            with (
                patch.object(
                    jimeng_cli,
                    "prepare_reference_images",
                    AsyncMock(return_value=[prepared.resolve()]),
                ) as optimizer,
                patch.object(
                    jimeng_cli.asyncio,
                    "create_subprocess_exec",
                    AsyncMock(return_value=process),
                ) as spawn,
            ):
                result = await jimeng_cli.generate_video(
                    prompt="test",
                    duration=5,
                    ratio="16:9",
                    model="seedance2.0fast",
                    region="cn",
                    output_dir=root / "output",
                    reference_paths=[source],
                    cli_backend="legacy",
                    command_override=["jimeng"],
                    on_submit=submitted_ids.append,
                )

            optimizer.assert_awaited_once()
            command = list(spawn.await_args.args)
            self.assertEqual(command[command.index("--model") + 1], "jimeng-video-seedance-2.0-fast")
            self.assertEqual(command[command.index("--image-file") + 1], str(prepared.resolve()))
            self.assertNotIn(str(source.resolve()), command)
            self.assertEqual(result.video_url, "https://media.example/video.mp4")
            self.assertEqual(result.submit_id, "official-history-1")
            self.assertEqual(submitted_ids, ["official-history-1"])

    async def test_legacy_local_download_requires_a_complete_video_with_or_without_an_id(self):
        for receipt in ("legacy-id", None):
            for valid in (False, True):
                with self.subTest(receipt=receipt, valid=valid), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    path = root / "clip.mp4"
                    path.write_bytes(MP4_BYTES if valid else MP4_BYTES[:-1])
                    response = {"files": [path.name], "gen_status": "success"}
                    if receipt:
                        response["task_id"] = receipt
                    process = FakeCliProcess(stdout=json.dumps(response).encode())
                    submitted = []
                    with (
                        patch.object(jimeng_cli, "reference_image_cache_root", return_value=root),
                        patch.object(jimeng_cli.asyncio, "create_subprocess_exec", return_value=process) as spawn,
                    ):
                        result = jimeng_cli.generate_video(
                            prompt="test", duration=5, ratio="16:9", model="seedance2.0fast", region="cn",
                            output_dir=root, public_root=root, reference_paths=[], cli_backend="legacy",
                            command_override=["jimeng"], on_submit=submitted.append,
                        )
                        if valid:
                            self.assertEqual((await result).video_url, "/api/outputs/clip.mp4")
                        else:
                            error = (jimeng_cli.JimengCliTaskPending if receipt
                                     else jimeng_cli.JimengCliSubmissionUncertain)
                            with self.assertRaises(error):
                                await result
                    self.assertEqual(spawn.await_count, 1)
                    self.assertEqual(submitted, [receipt] if receipt else [])

    async def test_legacy_multiline_json_error_exposes_real_message(self):
        process = FakeCliProcess(
            returncode=1,
            stdout=(
                b'log line\n{\n  "object": "jimeng_cli_result",\n'
                b'  "data": {"message": "reference model is unsupported"}\n}\n'
            ),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                jimeng_cli.asyncio,
                "create_subprocess_exec",
                AsyncMock(return_value=process),
            ):
                with self.assertRaises(jimeng_cli.JimengCliError) as raised:
                    await jimeng_cli.generate_video(
                        prompt="test",
                        duration=5,
                        ratio="16:9",
                        model="seedance2.0fast",
                        region="cn",
                        output_dir=Path(temp_dir),
                        cli_backend="legacy",
                        command_override=["jimeng"],
                    )

        self.assertIn("reference model is unsupported", str(raised.exception))
        self.assertNotIn("：}", str(raised.exception))

    async def test_legacy_4013_error_is_not_retried_and_is_user_friendly(self):
        process = FakeCliProcess(
            returncode=1,
            stdout=json.dumps(
                {
                    "data": {
                        "message": (
                            "[请求失败]: 生成失败，疑似存在异常行为，"
                            "请重新尝试 (错误码: 4013)"
                        )
                    }
                },
                ensure_ascii=False,
            ).encode(),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                jimeng_cli.asyncio,
                "create_subprocess_exec",
                AsyncMock(return_value=process),
            ) as spawn:
                with self.assertRaises(jimeng_cli.JimengCliError) as raised:
                    await jimeng_cli.generate_video(
                        prompt="test",
                        duration=5,
                        ratio="16:9",
                        model="seedance2.0fast",
                        region="cn",
                        output_dir=Path(temp_dir),
                        cli_backend="legacy",
                        command_override=["jimeng"],
                    )

        self.assertEqual(spawn.await_count, 1)
        self.assertIn("即梦官方拒绝", str(raised.exception))
        self.assertIn("错误码 4013", str(raised.exception))
        self.assertNotIn("绑定剪映账号", str(raised.exception))

    async def test_legacy_timeout_after_process_start_requires_manual_reconciliation(self):
        process = FakeCliProcess(returncode=None)
        process.communicate = AsyncMock(side_effect=[TimeoutError(), (b"", b"")])
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(jimeng_cli, "resolve_dreamina_command", return_value=[]),
            patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as launch,
            self.assertRaises(jimeng_cli.JimengCliSubmissionUncertain),
        ):
            await jimeng_cli.generate_video(
                prompt="test", duration=5, ratio="16:9", model="seedance2.0fast",
                region="cn", output_dir=Path(folder), cli_backend="legacy", command_override=["fake"],
            )
        self.assertEqual(launch.await_count, 1)
        self.assertEqual(process.returncode, -9)

    async def test_cli_deadline_keeps_receipt_buffered_before_process_exit(self):
        original_wait = asyncio.wait_for

        async def short_deadline(aw, timeout):
            return await original_wait(aw, timeout=min(timeout, 0.05))

        for backend in ("legacy", "dreamina"):
            for already_exited in (False, True):
                with self.subTest(backend=backend, already_exited=already_exited):
                    process = FakeCliProcess(returncode=None)
                    drained = asyncio.Event()

                    async def communicate():
                        # The CLI wrote the receipt and stalled before closing both pipes.
                        await drained.wait()
                        return b'{"submit_id":"original-id"}\n', b""

                    def kill():
                        process.returncode = 0 if already_exited else -9
                        drained.set()
                        if already_exited:
                            raise ProcessLookupError()

                    process.communicate = AsyncMock(side_effect=communicate)
                    process.kill = kill
                    receipts = []
                    with (
                        tempfile.TemporaryDirectory() as folder,
                        patch.object(jimeng_cli, "resolve_dreamina_command", return_value=[]),
                        patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as launch,
                        patch.object(jimeng_cli.asyncio, "wait_for", short_deadline),
                        self.assertRaises(jimeng_cli.JimengCliTaskPending) as pending,
                    ):
                        await jimeng_cli.generate_video(
                            prompt="test", duration=5, ratio="16:9", model="seedance2.0fast",
                            region="cn", output_dir=Path(folder), cli_backend=backend,
                            command_override=["fake"], on_submit=receipts.append,
                        )
                    self.assertEqual(launch.await_count, 1)
                    self.assertEqual(process.communicate.await_count, 1)
                    self.assertEqual(receipts, ["original-id"])
                    self.assertEqual(pending.exception.submit_id, "original-id")

    async def test_cli_pipe_error_after_spawn_does_not_make_submission_safe_to_retry(self):
        for backend in ("legacy", "dreamina"):
            for failure in (TimeoutError(), asyncio.TimeoutError(), BrokenPipeError()):
                with self.subTest(backend=backend, failure=type(failure)):
                    process = FakeCliProcess(returncode=None)
                    process.communicate = AsyncMock(side_effect=failure)
                    with (
                        tempfile.TemporaryDirectory() as folder,
                        patch.object(jimeng_cli, "resolve_dreamina_command", return_value=[]),
                        patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as launch,
                        self.assertRaises(jimeng_cli.JimengCliSubmissionUncertain),
                    ):
                        await jimeng_cli.generate_video(
                            prompt="test", duration=5, ratio="16:9", model="seedance2.0fast",
                            region="cn", output_dir=Path(folder), cli_backend=backend, command_override=["fake"],
                        )
                    self.assertEqual(launch.await_count, 1)
                    self.assertEqual(process.returncode, -9)

    async def test_cli_descendant_cannot_hold_the_drain_open_after_deadline(self):
        process = FakeCliProcess(returncode=None)
        process.communicate = AsyncMock(side_effect=asyncio.Event().wait)
        original_wait = asyncio.wait_for

        async def short_deadlines(aw, timeout):
            return await original_wait(aw, timeout=min(timeout, 0.025))

        with (
            patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)),
            patch.object(jimeng_cli.asyncio, "wait_for", short_deadlines),
            self.assertRaises(jimeng_cli.JimengCliError),
        ):
            await original_wait(jimeng_cli.run_cli_json(["fake"], timeout_seconds=1), timeout=1)
        self.assertEqual(process.returncode, -9)
        self.assertEqual(process.communicate.await_count, 1)

    async def test_interrupted_login_does_not_expose_drained_output(self):
        process = FakeCliProcess(returncode=None)
        drained = asyncio.Event()

        async def communicate():
            await drained.wait()
            return b"fake-sensitive-login-data", b""

        process.communicate = communicate
        process.kill = drained.set
        with (
            patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)),
            self.assertRaises(jimeng_cli.JimengCliError) as error,
        ):
            await jimeng_cli.run_cli_json(["fake", "login"], timeout_seconds=0.025)
        self.assertIsNone(error.exception.detail)

    async def test_legacy_model_cache_miss_refreshes_same_pool_and_retries_once(self):
        cache_miss = FakeCliProcess(
            returncode=1,
            stdout=json.dumps(
                {
                    "data": {
                        "message": (
                            "region 已匹配，但无 token 支持模型 "
                            "jimeng-video-seedance-2.0-fast"
                        )
                    }
                },
                ensure_ascii=False,
            ).encode(),
        )
        success = FakeCliProcess(
            stdout=json.dumps(
                {"data": {"video_url": "https://media.example/retried.mp4"}}
            ).encode(),
        )
        account_env = {
            "HOME": "/account/home",
            "TOKEN_POOL_FILE": "/account/home/.jimeng/token-pool.json",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.object(
                    jimeng_cli.asyncio,
                    "create_subprocess_exec",
                    AsyncMock(side_effect=[cache_miss, success]),
                ) as spawn,
                patch.object(
                    jimeng_cli,
                    "run_cli_json",
                    AsyncMock(return_value={"data": [{"videoModels": 7}]}),
                ) as cli,
            ):
                result = await jimeng_cli.generate_video(
                    prompt="test",
                    duration=5,
                    ratio="16:9",
                    model="seedance2.0fast",
                    region="cn",
                    output_dir=Path(temp_dir),
                    cli_backend="legacy",
                    command_override=["jimeng"],
                    env_overrides=account_env,
                )

        self.assertEqual(spawn.await_count, 2)
        cli.assert_awaited_once_with(
            ["jimeng", "models", "refresh", "--json"],
            timeout_seconds=90,
            env_overrides=account_env,
        )
        self.assertEqual(result.video_url, "https://media.example/retried.mp4")

    async def test_legacy_model_cache_retry_is_bounded(self):
        failures = [
            FakeCliProcess(
                returncode=1,
                stdout=(
                    b'{"data":{"message":"region matched but no token supports model"}}'
                ),
            )
            for _ in range(2)
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.object(
                    jimeng_cli.asyncio,
                    "create_subprocess_exec",
                    AsyncMock(side_effect=failures),
                ) as spawn,
                patch.object(
                    jimeng_cli,
                    "run_cli_json",
                    AsyncMock(return_value={"data": []}),
                ) as cli,
            ):
                with self.assertRaises(jimeng_cli.JimengCliError):
                    await jimeng_cli.generate_video(
                        prompt="test",
                        duration=5,
                        ratio="16:9",
                        model="seedance2.0fast",
                        region="cn",
                        output_dir=Path(temp_dir),
                        cli_backend="legacy",
                        command_override=["jimeng"],
                    )

        self.assertEqual(spawn.await_count, 2)
        self.assertEqual(cli.await_count, 1)

    async def test_concurrency_limit_response_becomes_unbounded_studio_requeue(self):
        detail = "api error: ret=1310, message=ExceedConcurrencyLimit, logid=test-log"
        self.assertTrue(jimeng_cli.is_concurrency_limit_message(detail))
        self.assertEqual(
            jimeng_cli.find_concurrency_limit_detail(
                {"ret": 1310, "message": "ExceedConcurrencyLimit"}
            ),
            "api error: ret=1310, message=ExceedConcurrencyLimit",
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                jimeng_cli,
                "run_cli_json",
                AsyncMock(return_value={"ret": 1310, "message": "ExceedConcurrencyLimit"}),
            ):
                with self.assertRaises(jimeng_cli.JimengCliConcurrencyLimited) as raised:
                    await jimeng_cli.generate_video_with_dreamina(
                        prompt="A concise test prompt",
                        duration=4,
                        ratio="16:9",
                        model="seedance2.0mini",
                        output_dir=Path(temp_dir),
                        reference_paths=[],
                        public_root=Path(temp_dir),
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                        command_override=["dreamina"],
                    )

        failure = raised.exception
        self.assertTrue(failure.retry_without_attempt_limit)
        self.assertTrue(failure.requeue_immediately)
        self.assertNotIn("生成失败", str(failure))

    async def test_post_tns_failure_is_structured_and_safe_for_display(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(jimeng_cli.JimengCliGenerationFailed) as raised:
                await jimeng_cli.wait_for_dreamina_result(
                    command=["dreamina"],
                    initial_result={
                        "submit_id": "failed-submit",
                        "gen_status": "fail",
                        "fail_reason": "generation failed: post-TNS check did not pass",
                    },
                    output_dir=Path(temp_dir),
                    public_root=Path(temp_dir),
                    public_url_prefix="/api/outputs",
                    timeout_seconds=30,
                )

        failure = raised.exception
        self.assertEqual(failure.submit_id, "failed-submit")
        self.assertEqual(str(failure), "即梦内容安全后检未通过")
        self.assertTrue(failure.retry_with_new_submission)

    async def test_reference_upload_failure_retries_with_new_submission(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(jimeng_cli.JimengCliGenerationFailed) as raised:
                await jimeng_cli.wait_for_dreamina_result(
                    command=["dreamina"],
                    initial_result={
                        "submit_id": "upload-failed-submit",
                        "gen_status": "fail",
                        "fail_reason": (
                            'upload resource "/tmp/reference.png": upload image: '
                            "upload phase, no file upload, please check log for more details"
                        ),
                    },
                    output_dir=Path(temp_dir),
                    public_root=Path(temp_dir),
                    public_url_prefix="/api/outputs",
                    timeout_seconds=30,
                )

        failure = raised.exception
        self.assertEqual(failure.submit_id, "upload-failed-submit")
        self.assertTrue(failure.retry_with_new_submission)
        self.assertEqual(str(failure), "即梦参考图上传服务暂时异常")
        self.assertEqual(failure.retry_delay_seconds, 15.0)
        self.assertIn("upload phase, no file upload", failure.reason)

    async def test_resource_store_failure_verifies_same_submission_before_replacement(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(jimeng_cli.JimengCliGenerationFailed) as raised:
                await jimeng_cli.wait_for_dreamina_result(
                    command=["dreamina"],
                    initial_result={
                        "submit_id": "resource-store-failed-submit",
                        "gen_status": "fail",
                        "fail_reason": (
                            "resource store: resource store failed: "
                            "ret=10017 msg=saveResourceRef fail"
                        ),
                    },
                    output_dir=Path(temp_dir),
                    public_root=Path(temp_dir),
                    public_url_prefix="/api/outputs",
                    timeout_seconds=30,
                )

        failure = raised.exception
        self.assertEqual(failure.submit_id, "resource-store-failed-submit")
        self.assertFalse(failure.retry_with_new_submission)
        self.assertTrue(failure.retry_with_same_submission)
        self.assertEqual(failure.retry_delay_seconds, 30.0)
        self.assertIn("saveResourceRef", failure.reason)

    async def test_large_reference_images_are_downscaled_to_private_pngs(self):
        if not jimeng_cli.shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is required for reference image optimization")

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "large-reference.ppm"
            source.write_bytes(b"P6\n800 800\n255\n" + (b"\xff\x00\x00" * 800 * 800))
            original_size = source.stat().st_size
            staging_dir = root / "private-cache"

            with patch.dict(
                os.environ,
                {
                    "DREAMINA_REFERENCE_IMAGE_OPTIMIZE_BYTES": "1",
                    "DREAMINA_REFERENCE_IMAGE_MAX_EDGE": "720",
                },
                clear=False,
            ):
                prepared = await jimeng_cli.prepare_reference_images(
                    [source],
                    staging_dir,
                )

            self.assertEqual(len(prepared), 1)
            self.assertNotEqual(prepared[0], source.resolve())
            self.assertEqual(prepared[0].suffix, ".jpg")
            self.assertTrue(prepared[0].is_file())
            self.assertLess(prepared[0].stat().st_size, original_size)
            self.assertEqual(source.stat().st_size, original_size)

    async def test_official_multimodal_submission_uses_prepared_references(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "original.png"
            prepared = root / "prepared.png"
            cache_root = root / "cache"
            source.write_bytes(b"original")
            prepared.write_bytes(b"prepared")
            cache_root.mkdir()

            with (
                patch.object(
                    jimeng_cli,
                    "prepare_reference_images",
                    AsyncMock(return_value=[prepared.resolve()]),
                ) as optimizer,
                patch.object(
                    jimeng_cli,
                    "reference_image_cache_root",
                    return_value=cache_root,
                ),
                patch.object(
                    jimeng_cli,
                    "run_cli_json",
                    AsyncMock(
                        return_value={
                            "submit_id": "upload-failed-submit",
                            "gen_status": "fail",
                            "fail_reason": "upload phase, no file upload",
                        }
                    ),
                ) as runner,
            ):
                with self.assertRaises(jimeng_cli.JimengCliGenerationFailed):
                    await jimeng_cli.generate_video_with_dreamina(
                        prompt="A concise test prompt",
                        duration=4,
                        ratio="16:9",
                        model="seedance2.0mini",
                        output_dir=root / "outputs",
                        reference_paths=[source],
                        public_root=root / "outputs",
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                        command_override=["dreamina"],
                    )

            optimizer.assert_awaited_once()
            command = runner.await_args.args[0]
            self.assertEqual(command[command.index("--image") + 1], str(prepared.resolve()))
            self.assertNotIn(str(source.resolve()), command)

    async def test_official_queue_info_parses_structured_and_text_responses(self):
        structured = jimeng_cli.find_official_queue_info(
            {
                "data": {
                    "queue_info": {
                        "ahead_count": "2,341",
                        "queue_total": 12309,
                        "estimated_wait_seconds": 600,
                    }
                }
            }
        )
        self.assertIsNotNone(structured)
        self.assertEqual(structured.tasks_ahead, 2341)
        self.assertEqual(structured.position, 2342)
        self.assertEqual(structured.total, 12309)
        self.assertEqual(structured.estimated_wait_seconds, 600)

        text_queue = jimeng_cli.find_official_queue_info(
            {"message": "即梦官方排队 2341/12309，前方还有 2340 个任务"}
        )
        self.assertIsNotNone(text_queue)
        self.assertEqual(text_queue.tasks_ahead, 2340)
        self.assertEqual(text_queue.position, 2341)
        self.assertEqual(text_queue.total, 12309)

        production_shape = jimeng_cli.find_official_queue_info(
            {
                "queue_info": {
                    "queue_idx": 7344,
                    "priority": 1,
                    "queue_status": "Queueing",
                    "queue_length": 302577,
                }
            }
        )
        self.assertIsNotNone(production_shape)
        self.assertEqual(production_shape.position, 7344)
        self.assertEqual(production_shape.tasks_ahead, 7343)
        self.assertEqual(production_shape.total, 302577)

    async def test_cli_status_requires_persisted_official_credentials(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir) / "cli-home"
            home_dir.mkdir()
            with (
                patch.dict(os.environ, {"HOME": str(home_dir)}, clear=False),
                patch.object(jimeng_cli, "resolve_dreamina_command", return_value=["dreamina"]),
                patch.object(jimeng_cli, "resolve_legacy_cli_command", return_value=None),
            ):
                self.assertFalse(
                    jimeng_cli.cli_public_status()["officialCredentialsConfigured"]
                )

                # The official CLI persists to $HOME/.local/share/dreamina and
                # writes the device-flow material there before authorization
                # completes: that pending file must NOT count as configured.
                credentials_file = (
                    home_dir / ".local" / "share" / "dreamina" / "byted_cli_user_token.json"
                )
                credentials_file.parent.mkdir(parents=True)
                credentials_file.write_text(
                    '{"device_code":"pending-device-flow","user_code":"ABCD"}',
                    encoding="utf-8",
                )
                pending_status = jimeng_cli.cli_public_status()
                self.assertFalse(pending_status["officialCredentialsConfigured"])
                self.assertEqual(pending_status["officialLoginState"], "authorizing")

                credentials_file.write_text(
                    '{"access_token":"valid-token","token_expires_at":"2999-01-01T00:00:00Z"}',
                    encoding="utf-8",
                )
                ready_status = jimeng_cli.cli_public_status()
                self.assertTrue(ready_status["officialCredentialsConfigured"])
                self.assertEqual(ready_status["officialLoginState"], "logged_in")

    async def test_cli_process_uses_configured_writable_working_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.dict(os.environ, {"DREAMINA_CLI_WORKDIR": temp_dir}):
                result = await jimeng_cli.run_cli_json(
                    [
                        sys.executable,
                        "-c",
                        "import json, os; print(json.dumps({'cwd': os.getcwd()}))",
                    ],
                    timeout_seconds=10,
                )

            self.assertEqual(Path(result["cwd"]).resolve(), Path(temp_dir).resolve())

    async def test_damaged_download_stays_on_original_receipt_without_publishing_a_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "scene"
            for remote in (None, "https://media.example/clip.mp4"):
                with self.subTest(remote=remote):
                    async def query(command, **_kwargs):
                        self.assertIn("query_result", command)
                        self.assertIn("--submit_id=paid-id", command)
                        self.assertEqual(cli.await_count, 1)
                        path = Path(command[command.index("--download_dir") + 1]) / "clip.MP4"
                        path.write_bytes(MP4_BYTES[:-1])
                        return {
                            "submit_id": "paid-id", "gen_status": "success",
                            "downloaded_files": [str(path)], "video_url": remote,
                        }

                    with (
                        patch.object(jimeng_cli, "run_cli_json", side_effect=query) as cli,
                        patch.object(jimeng_cli.asyncio, "sleep", new=AsyncMock()),
                    ):
                        with self.assertRaises(jimeng_cli.JimengCliTaskPending) as pending:
                            await jimeng_cli.resume_dreamina_video(
                                submit_id="paid-id", output_dir=output, public_root=Path(temp_dir),
                                timeout_seconds=10, command_override=["dreamina"],
                            )
                    self.assertEqual(pending.exception.submit_id, "paid-id")
                    self.assertEqual(cli.await_count, 1)
                    self.assertEqual(list(output.iterdir()), [])

    async def test_official_cli_downloads_successful_remote_result_for_compilation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "scene"
            downloaded_file = output_dir / "clip.mp4"

            async def fake_run(command, **_kwargs):
                nonlocal downloaded_file
                if "query_result" in command:
                    downloaded_file = Path(command[command.index("--download_dir") + 1]) / "clip.mp4"
                    downloaded_file.write_bytes(MP4_BYTES)
                    return {
                        "submit_id": "submit-1",
                        "gen_status": "success",
                        "video_url": "https://media.example/clip.mp4",
                        "downloaded_files": [str(downloaded_file)],
                    }
                return {
                    "submit_id": "submit-1",
                    "gen_status": "success",
                    "video_url": "https://media.example/clip.mp4",
                }

            runner = AsyncMock(side_effect=fake_run)
            submitted_ids = []
            with patch.object(jimeng_cli, "run_cli_json", runner):
                result = await jimeng_cli.generate_video_with_dreamina(
                    prompt="A concise test prompt",
                    duration=4,
                    ratio="16:9",
                    model="seedance2.0fast",
                    output_dir=output_dir,
                    reference_paths=[],
                    public_root=Path(temp_dir),
                    public_url_prefix="/api/outputs",
                    timeout_seconds=30,
                    command_override=["dreamina"],
                    on_submit=submitted_ids.append,
                )

            self.assertEqual(runner.await_count, 2)
            self.assertEqual(submitted_ids, ["submit-1"])
            initial_command = runner.await_args_list[0].args[0]
            self.assertEqual(initial_command[initial_command.index("--poll") + 1], "0")
            query_command = runner.await_args_list[1].args[0]
            self.assertIn("query_result", query_command)
            self.assertIn("--download_dir", query_command)
            self.assertEqual(result.files, [str(downloaded_file)])
            self.assertTrue(downloaded_file.is_file())

    async def test_official_cli_polls_processing_task_without_resubmitting(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "scene"
            downloaded_file = output_dir / "clip.mp4"
            responses = [
                {"submit_id": "submit-2", "gen_status": "querying"},
                {
                    "submit_id": "submit-2",
                    "gen_status": "processing",
                    "queue_info": {
                        "tasks_ahead": 2341,
                        "queue_total": 12309,
                        "estimated_wait_seconds": 480,
                    },
                },
                {
                    "submit_id": "submit-2",
                    "gen_status": "success",
                    "downloaded_files": [str(downloaded_file)],
                },
            ]

            async def fake_run(_command, **_kwargs):
                nonlocal downloaded_file
                response = responses.pop(0)
                if response.get("gen_status") == "success":
                    downloaded_file = Path(_command[_command.index("--download_dir") + 1]) / "clip.mp4"
                    downloaded_file.write_bytes(MP4_BYTES)
                    response["downloaded_files"] = ["clip.mp4"]
                return response

            updates = []
            with (
                patch.object(jimeng_cli, "run_cli_json", AsyncMock(side_effect=fake_run)) as runner,
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
            ):
                result = await jimeng_cli.generate_video_with_dreamina(
                    prompt="A concise test prompt",
                    duration=4,
                    ratio="16:9",
                    model="seedance2.0mini",
                    output_dir=output_dir,
                    reference_paths=[],
                    public_root=Path(temp_dir),
                    public_url_prefix="/api/outputs",
                    timeout_seconds=30,
                    command_override=["dreamina"],
                    on_update=updates.append,
                )

            self.assertEqual(runner.await_count, 3)
            self.assertEqual(runner.await_args_list[0].args[0].count("text2video"), 1)
            self.assertTrue(all("text2video" not in call.args[0] for call in runner.await_args_list[1:]))
            self.assertEqual(result.files, [str(downloaded_file)])
            queue_update = next(update for update in updates if update.queue_info)
            self.assertEqual(queue_update.submit_id, "submit-2")
            self.assertEqual(queue_update.queue_info.tasks_ahead, 2341)
            self.assertEqual(queue_update.queue_info.total, 12309)
            self.assertEqual(queue_update.queue_info.estimated_wait_seconds, 480)

    async def test_query_timeout_preserves_submit_id_as_pending(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.object(
                    jimeng_cli,
                    "run_cli_json",
                    AsyncMock(side_effect=jimeng_cli.JimengCliError("即梦 CLI 命令超时")),
                ),
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
            ):
                with self.assertRaises(jimeng_cli.JimengCliTaskPending) as raised:
                    await jimeng_cli.wait_for_dreamina_result(
                        command=["dreamina"],
                        initial_result={"submit_id": "submit-pending", "gen_status": "querying"},
                        output_dir=Path(temp_dir),
                        public_root=Path(temp_dir),
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                    )

            self.assertEqual(raised.exception.submit_id, "submit-pending")

    async def test_resume_creates_persistent_output_directory_before_query(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "missing-scene-output"
            expected = jimeng_cli.JimengCliResult(
                video_url="/api/outputs/result.mp4",
                files=["result.mp4"],
                submit_id="submit-persistent-output",
            )
            with patch.object(
                jimeng_cli,
                "wait_for_dreamina_result",
                AsyncMock(return_value=expected),
            ) as wait_mock:
                result = await jimeng_cli.resume_dreamina_video(
                    submit_id="submit-persistent-output",
                    output_dir=output_dir,
                    public_root=Path(temp_dir),
                    command_override=["dreamina"],
                )

            self.assertEqual(result, expected)
            self.assertTrue(output_dir.is_dir())
            self.assertEqual(wait_mock.await_count, 1)

    async def test_query_command_error_preserves_submit_id_and_exposes_detail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.object(
                    jimeng_cli,
                    "run_cli_json",
                    AsyncMock(side_effect=jimeng_cli.JimengCliError("即梦 CLI 命令失败：未知错误")),
                ),
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
            ):
                with self.assertRaises(jimeng_cli.JimengCliTaskPending) as raised:
                    await jimeng_cli.wait_for_dreamina_result(
                        command=["dreamina"],
                        initial_result={"submit_id": "submit-query-error", "gen_status": "querying"},
                        output_dir=Path(temp_dir),
                        public_root=Path(temp_dir),
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                    )

        pending = raised.exception
        self.assertEqual(pending.submit_id, "submit-query-error")
        self.assertTrue(pending.retry_without_attempt_limit)
        self.assertIn("将继续查询原任务", str(pending))
        self.assertIn("未知错误", str(pending))

    async def test_initial_submit_timeout_is_not_automatically_retried(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                jimeng_cli,
                "run_cli_json",
                AsyncMock(side_effect=jimeng_cli.JimengCliError("即梦 CLI 命令超时")),
            ):
                with self.assertRaises(jimeng_cli.JimengCliSubmissionUncertain):
                    await jimeng_cli.generate_video_with_dreamina(
                        prompt="A concise test prompt",
                        duration=4,
                        ratio="16:9",
                        model="seedance2.0mini",
                        output_dir=Path(temp_dir),
                        reference_paths=[],
                        public_root=Path(temp_dir),
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                        command_override=["dreamina"],
                    )


def official_request(**overrides):
    values = dict(
        task_type="text2image",
        prompt="一只在星空下奔跑的猫",
        model="5.0",
        ratio="1:1",
        resolution="2k",
        generate_num=2,
    )
    values.update(overrides)
    return GenerationRequest(**values)


class DreaminaOfficialArgumentBuilderTest(unittest.TestCase):
    def build(self, request, **paths):
        validated = validate_generation_request_params(request)
        return jimeng_cli.build_generation_arguments(validated, **paths)

    def test_text2image_argv_uses_ratio_resolution_and_generate_num(self):
        argv = self.build(official_request())

        self.assertEqual(argv[0], "text2image")
        self.assertEqual(argv[argv.index("--prompt") + 1], "一只在星空下奔跑的猫")
        self.assertEqual(argv[argv.index("--model_version") + 1], "5.0")
        self.assertEqual(argv[argv.index("--ratio") + 1], "1:1")
        self.assertEqual(argv[argv.index("--resolution_type") + 1], "2k")
        self.assertEqual(argv[argv.index("--generate_num") + 1], "2")
        self.assertEqual(argv[argv.index("--poll") + 1], "0")
        self.assertNotIn("--video_resolution", argv)

    def test_text2image_custom_size_replaces_ratio(self):
        argv = self.build(
            official_request(ratio="", width=1024, height=2048, resolution="2k")
        )

        self.assertEqual(argv[argv.index("--width") + 1], "1024")
        self.assertEqual(argv[argv.index("--height") + 1], "2048")
        self.assertNotIn("--ratio", argv)

    def test_image2image_argv_repeats_images_flag(self):
        images = [Path("/tmp/a.png"), Path("/tmp/b.png")]
        argv = self.build(
            official_request(task_type="image2image", image_count=2),
            image_paths=images,
        )

        self.assertEqual(argv[0], "image2image")
        cli_images = [value for flag, value in zip(argv, argv[1:]) if flag == "--images"]
        self.assertEqual(cli_images, [str(path) for path in images])
        self.assertEqual(argv[argv.index("--resolution_type") + 1], "2k")

    def test_image_upscale_argv_is_single_image_and_resolution(self):
        image = Path("/tmp/photo.png")
        argv = self.build(
            official_request(
                task_type="image_upscale",
                model="",
                prompt="",
                ratio="",
                resolution="8k",
                generate_num=1,
                image_count=1,
            ),
            image_paths=[image],
        )

        self.assertEqual(argv[0], "image_upscale")
        self.assertEqual(argv[argv.index("--image") + 1], str(image))
        self.assertEqual(argv[argv.index("--resolution_type") + 1], "8k")
        self.assertNotIn("--model_version", argv)
        self.assertNotIn("--prompt", argv)
        self.assertNotIn("--generate_num", argv)

    def test_text2video_argv_uses_video_resolution(self):
        argv = self.build(
            official_request(
                task_type="text2video",
                model="seedance2.5",
                ratio="16:9",
                resolution="1080p",
                duration=30,
                generate_num=1,
            )
        )

        self.assertEqual(argv[0], "text2video")
        self.assertEqual(argv[argv.index("--duration") + 1], "30")
        self.assertEqual(argv[argv.index("--video_resolution") + 1], "1080p")
        self.assertEqual(argv[argv.index("--model_version") + 1], "seedance2.5")
        self.assertNotIn("--resolution_type", argv)

    def test_image2video_argv_never_passes_ratio(self):
        image = Path("/tmp/first.png")
        argv = self.build(
            official_request(
                task_type="image2video",
                model="seedance2.0",
                ratio="16:9",
                resolution="720p",
                duration=12,
                generate_num=1,
                image_count=1,
            ),
            image_paths=[image],
        )

        self.assertEqual(argv[0], "image2video")
        self.assertEqual(argv[argv.index("--image") + 1], str(image))
        self.assertNotIn("--ratio", argv)

    def test_frames2video_argv_uses_first_and_last(self):
        first_frame = Path("/tmp/first.png")
        last_frame = Path("/tmp/last.png")
        argv = self.build(
            official_request(
                task_type="frames2video",
                model="seedance2.0_vip",
                ratio="16:9",
                resolution="4k",
                duration=10,
                generate_num=1,
                image_count=2,
            ),
            image_paths=[first_frame, last_frame],
        )

        self.assertEqual(argv[0], "frames2video")
        self.assertEqual(argv[argv.index("--first") + 1], str(first_frame))
        self.assertEqual(argv[argv.index("--last") + 1], str(last_frame))
        self.assertEqual(argv[argv.index("--video_resolution") + 1], "4k")
        self.assertNotIn("--ratio", argv)

    def test_multimodal_argv_passes_all_reference_kinds(self):
        images = [Path("/tmp/a.png"), Path("/tmp/b.png")]
        video = Path("/tmp/ref.mp4")
        audio = Path("/tmp/voice.mp3")
        argv = self.build(
            official_request(
                task_type="multimodal2video",
                model="seedance2.5",
                ratio="16:9",
                resolution="480p",
                duration=8,
                generate_num=1,
                image_count=2,
                video_count=1,
                audio_count=1,
            ),
            image_paths=images,
            video_paths=[video],
            audio_paths=[audio],
        )

        self.assertEqual(argv[0], "multimodal2video")
        cli_images = [value for flag, value in zip(argv, argv[1:]) if flag == "--image"]
        self.assertEqual(cli_images, [str(path) for path in images])
        self.assertEqual(argv[argv.index("--video") + 1], str(video))
        self.assertEqual(argv[argv.index("--audio") + 1], str(audio))
        self.assertEqual(argv[argv.index("--ratio") + 1], "16:9")

    def test_multiframe_two_images_use_prompt_and_duration(self):
        argv = self.build(
            official_request(
                task_type="multiframe2video",
                model="",
                ratio="",
                resolution="720p",
                generate_num=1,
                image_count=2,
                transition_durations=(4.5,),
            ),
            image_paths=[Path("/tmp/f1.png"), Path("/tmp/f2.png")],
        )

        self.assertEqual(argv[0], "multiframe2video")
        self.assertEqual(argv.count("--images"), 2)
        self.assertEqual(argv[argv.index("--prompt") + 1], "一只在星空下奔跑的猫")
        self.assertEqual(argv[argv.index("--duration") + 1], "4.5")
        self.assertEqual(argv[argv.index("--video_resolution") + 1], "720p")
        self.assertNotIn("--model_version", argv)

    def test_multiframe_many_images_use_transition_flags(self):
        argv = self.build(
            official_request(
                task_type="multiframe2video",
                model="",
                prompt="",
                ratio="",
                resolution="1080p",
                generate_num=1,
                image_count=3,
                transition_prompts=("推近镜头", "拉远镜头"),
                transition_durations=(2.0, 3.0),
            ),
            image_paths=[Path("/tmp/f1.png"), Path("/tmp/f2.png"), Path("/tmp/f3.png")],
        )

        self.assertEqual(argv.count("--transition-prompt"), 2)
        self.assertEqual(argv.count("--transition-duration"), 2)
        self.assertEqual(argv[argv.index("--video_resolution") + 1], "1080p")
        self.assertNotIn("--duration", argv)


class DreaminaCapabilityValidationTest(unittest.TestCase):
    def assert_rejected(self, request, message_fragment):
        with self.assertRaises(CapabilityError) as raised:
            validate_generation_request_params(request)
        self.assertIn(message_fragment, str(raised.exception))

    def test_ratio_and_custom_size_are_mutually_exclusive(self):
        self.assert_rejected(
            official_request(width=1024, height=1024),
            "不能同时使用",
        )

    def test_width_requires_height(self):
        self.assert_rejected(
            official_request(ratio="", width=1024),
            "必须同时提供",
        )

    def test_generate_num_range_is_official_1_to_10(self):
        self.assert_rejected(official_request(generate_num=11), "1-10")
        validated = validate_generation_request_params(official_request(generate_num=10))
        self.assertEqual(validated.generate_num, 10)

    def test_videos_never_accept_generate_num(self):
        self.assert_rejected(
            official_request(
                task_type="text2video",
                model="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                duration=5,
                generate_num=2,
            ),
            "不支持一次生成多个结果",
        )

    def test_seedream_5_pro_supports_1_5k_but_not_1k(self):
        validated = validate_generation_request_params(
            official_request(model="5.0Pro", resolution="1.5k", generate_num=1)
        )
        self.assertEqual(validated.resolution, "1.5k")
        self.assert_rejected(
            official_request(model="5.0Pro", resolution="1k", generate_num=1),
            "不支持分辨率 1k",
        )

    def test_seedream_55_is_accepted_for_text_and_image_input(self):
        for task_type, image_count in (("text2image", 0), ("image2image", 1)):
            for resolution in ("1.5k", "2k"):
                with self.subTest(task_type=task_type, resolution=resolution):
                    validated = validate_generation_request_params(official_request(
                        task_type=task_type, model="5.5", resolution=resolution,
                        image_count=image_count, generate_num=1,
                    ))
                    self.assertEqual((validated.model, validated.resolution), ("5.5", resolution))
        # Seedream 5.5 runs on jimeng-novel: 1.5K / 2K only, at most 4 images,
        # ratio only (no custom width / height, no 3:2).
        for resolution in ("1k", "4k"):
            self.assert_rejected(
                official_request(model="5.5", resolution=resolution, generate_num=1),
                f"不支持分辨率 {resolution}",
            )
        self.assert_rejected(
            official_request(model="5.5", resolution="2k", generate_num=5),
            "生成张数必须在 1-4 之间",
        )
        self.assert_rejected(
            official_request(model="5.5", resolution="2k", ratio="3:2", generate_num=1),
            "不支持画幅 3:2",
        )
        self.assert_rejected(
            official_request(model="5.5", resolution="2k", ratio="", width=1024, height=1024, generate_num=1),
            "不支持自定义宽高",
        )

    def test_image2image_rejects_legacy_1k_only_models(self):
        self.assert_rejected(
            official_request(task_type="image2image", model="3.0", image_count=1),
            "不支持模型 3.0",
        )

    def test_deleted_models_are_rejected_for_new_tasks(self):
        self.assert_rejected(official_request(model="4.5"), "不支持模型 4.5")
        self.assert_rejected(
            official_request(
                task_type="image2video",
                model="seedance1.0fast",
                resolution="720p",
                duration=5,
                image_count=1,
            ),
            "不支持模型 seedance1.0fast",
        )

    def test_resolution_must_be_explicit(self):
        self.assert_rejected(official_request(resolution=""), "必须显式选择生成分辨率")

    def test_seedance25_duration_reaches_30_seconds(self):
        validated = validate_generation_request_params(
            official_request(
                task_type="text2video",
                model="seedance2.5",
                ratio="16:9",
                resolution="720p",
                duration=30,
                generate_num=1,
            )
        )
        self.assertEqual(validated.duration, 30)
        self.assert_rejected(
            official_request(
                task_type="text2video",
                model="seedance2.5",
                ratio="16:9",
                resolution="720p",
                duration=31,
                generate_num=1,
            ),
            "4-30 秒",
        )
        self.assert_rejected(
            official_request(
                task_type="text2video",
                model="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                duration=16,
                generate_num=1,
            ),
            "4-15 秒",
        )

    def test_video_resolutions_follow_model_matrix(self):
        validated = validate_generation_request_params(
            official_request(
                task_type="text2video",
                model="seedance2.0_vip",
                ratio="16:9",
                resolution="4k",
                duration=5,
                generate_num=1,
            )
        )
        self.assertEqual(validated.resolution, "4k")
        self.assert_rejected(
            official_request(
                task_type="text2video",
                model="seedance2.0fast",
                ratio="16:9",
                resolution="1080p",
                duration=5,
                generate_num=1,
            ),
            "不支持分辨率 1080p",
        )

    def test_ratio_is_dropped_for_image_inferred_tasks(self):
        validated = validate_generation_request_params(
            official_request(
                task_type="image2video",
                model="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                duration=5,
                generate_num=1,
                image_count=1,
            )
        )
        self.assertEqual(validated.ratio, "")

    def test_multimodal_reference_limits_by_model(self):
        self.assert_rejected(
            official_request(
                task_type="multimodal2video",
                model="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                duration=5,
                generate_num=1,
                image_count=10,
            ),
            "最多上传 9 张图片",
        )
        # Audio-only input is rejected on 2.0 but allowed on Seedance 2.5.
        self.assert_rejected(
            official_request(
                task_type="multimodal2video",
                model="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                duration=5,
                generate_num=1,
                audio_count=1,
            ),
            "至少需要一张图片或一个视频",
        )
        validated = validate_generation_request_params(
            official_request(
                task_type="multimodal2video",
                model="seedance2.5",
                ratio="16:9",
                resolution="720p",
                duration=5,
                generate_num=1,
                audio_count=1,
            )
        )
        self.assertEqual(validated.audio_count, 1)

    def test_multimodal_requires_at_least_one_reference(self):
        self.assert_rejected(
            official_request(
                task_type="multimodal2video",
                model="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                duration=5,
                generate_num=1,
            ),
            "至少需要上传一个参考素材",
        )

    def test_frames2video_requires_exactly_two_images(self):
        self.assert_rejected(
            official_request(
                task_type="frames2video",
                model="seedance2.0fast",
                ratio="",
                resolution="720p",
                duration=5,
                generate_num=1,
                image_count=1,
            ),
            "首帧与尾帧",
        )

    def test_image_tasks_reject_video_and_audio_references(self):
        self.assert_rejected(
            official_request(task_type="image2image", image_count=1, video_count=1),
            "不支持上传视频或音频素材",
        )

    def test_multiframe_rules(self):
        self.assert_rejected(
            official_request(
                task_type="multiframe2video",
                model="",
                prompt="",
                ratio="",
                resolution="720p",
                generate_num=1,
                image_count=2,
            ),
            "需要填写提示词",
        )
        self.assert_rejected(
            official_request(
                task_type="multiframe2video",
                model="",
                prompt="",
                ratio="",
                resolution="720p",
                generate_num=1,
                image_count=3,
                transition_prompts=("只有一条",),
                transition_durations=(2.0, 2.0),
            ),
            "2 条转场提示词",
        )
        self.assert_rejected(
            official_request(
                task_type="multiframe2video",
                model="",
                ratio="",
                resolution="720p",
                generate_num=1,
                image_count=2,
                transition_durations=(9.0,),
            ),
            "1-8 秒",
        )
        self.assert_rejected(
            official_request(
                task_type="multiframe2video",
                model="",
                ratio="",
                resolution="480p",
                generate_num=1,
                image_count=2,
                transition_durations=(3.0,),
            ),
            "不支持分辨率 480p",
        )

    def test_image_upscale_only_supports_official_resolutions(self):
        validated = validate_generation_request_params(
            official_request(
                task_type="image_upscale",
                model="",
                prompt="",
                ratio="",
                resolution="4k",
                generate_num=1,
                image_count=1,
            )
        )
        self.assertEqual(validated.resolution, "4k")
        self.assert_rejected(
            official_request(
                task_type="image_upscale",
                model="",
                prompt="",
                ratio="",
                resolution="1k",
                generate_num=1,
                image_count=1,
            ),
            "不支持分辨率 1k",
        )


class DreaminaImageResultTest(unittest.IsolatedAsyncioTestCase):
    def test_find_media_urls_prefers_matching_media_kind(self):
        result = {
            "data": {
                "image_urls": [],
                "items": [
                    {"image_url": "https://media.example/a.png"},
                    {"image_url": "https://media.example/b.png"},
                    {"cover_url": "https://media.example/cover.png"},
                ],
                "video_url": "https://media.example/clip.mp4",
            }
        }

        image_urls = jimeng_cli.find_media_urls(result, "image")
        self.assertEqual(
            image_urls,
            ["https://media.example/a.png", "https://media.example/b.png"],
        )
        video_urls = jimeng_cli.find_media_urls(result, "video")
        self.assertEqual(video_urls[0], "https://media.example/clip.mp4")

    async def test_text2image_generation_returns_all_downloaded_images(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "scene"

            async def fake_run(command, **_kwargs):
                if "query_result" in command:
                    destination = Path(command[command.index("--download_dir") + 1])
                    downloads = [destination / "img-1.png", destination / "img-2.png"]
                    for path in downloads:
                        path.write_bytes(b"png")
                    return {
                        "submit_id": "image-submit-1",
                        "gen_status": "success",
                        "image_urls": [
                            "https://media.example/img-1.png",
                            "https://media.example/img-2.png",
                        ],
                        "downloaded_files": [str(path) for path in downloads],
                    }
                return {"submit_id": "image-submit-1", "gen_status": "querying"}

            runner = AsyncMock(side_effect=fake_run)
            with (
                patch.object(jimeng_cli, "run_cli_json", runner),
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
            ):
                result = await jimeng_cli.generate_media(
                    task_type="text2image",
                    prompt="星空下的城市",
                    model="5.0",
                    ratio="1:1",
                    resolution="2k",
                    generate_num=2,
                    output_dir=output_dir,
                    public_root=Path(temp_dir),
                    public_url_prefix="/api/outputs",
                    timeout_seconds=30,
                    command_override=["dreamina"],
                )

            submit_command = runner.await_args_list[0].args[0]
            self.assertIn("text2image", submit_command)
            self.assertEqual(
                submit_command[submit_command.index("--resolution_type") + 1],
                "2k",
            )
            self.assertEqual(result.media_type, "image")
            self.assertEqual(len(result.media_urls), 2)
            self.assertTrue(all(url.startswith("/api/outputs/") for url in result.media_urls))
            self.assertEqual(result.video_url, result.media_urls[0])

    async def test_failed_image_task_raises_immediately_without_requerying(self):
        runner = AsyncMock()
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(jimeng_cli, "run_cli_json", runner):
                with self.assertRaises(jimeng_cli.JimengCliGenerationFailed) as raised:
                    await jimeng_cli.wait_for_dreamina_result(
                        command=["dreamina"],
                        initial_result={
                            "submit_id": "failed-image-submit",
                            "gen_status": "fail",
                            "fail_reason": "图像生成失败",
                        },
                        output_dir=Path(temp_dir),
                        public_root=Path(temp_dir),
                        public_url_prefix="/api/outputs",
                        timeout_seconds=30,
                        media_kind="image",
                    )

        # A failed task must never be re-queried or reported as querying.
        self.assertEqual(runner.await_count, 0)
        self.assertEqual(raised.exception.submit_id, "failed-image-submit")

    async def test_capability_violation_is_rejected_before_submission(self):
        runner = AsyncMock()
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(jimeng_cli, "run_cli_json", runner):
                with self.assertRaises(jimeng_cli.JimengCliError) as raised:
                    await jimeng_cli.generate_media(
                        task_type="text2image",
                        prompt="非法组合",
                        model="5.0",
                        ratio="1:1",
                        resolution="2k",
                        generate_num=1,
                        width=1024,
                        height=1024,
                        output_dir=Path(temp_dir),
                        command_override=["dreamina"],
                    )

        self.assertEqual(runner.await_count, 0)
        self.assertIn("不能同时使用", str(raised.exception))

    async def test_legacy_backend_rejects_official_only_task_types(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(jimeng_cli.JimengCliError) as raised:
                await jimeng_cli.generate_media(
                    task_type="text2image",
                    prompt="仅官方 CLI 支持",
                    model="5.0",
                    ratio="1:1",
                    resolution="2k",
                    output_dir=Path(temp_dir),
                    cli_backend="legacy",
                    command_override=["jimeng"],
                )

        self.assertIn("官方 dreamina CLI", str(raised.exception))

    async def test_legacy_backend_account_with_official_login_runs_image_task_officially(self):
        """The production bug: a legacy-backend pool account must not block
        image tasks when the official CLI is installed and authorized."""
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir) / "account-home"
            write_official_token(home_dir, logged_in=True)
            output_dir = Path(temp_dir) / "scene"

            async def fake_run(command, **_kwargs):
                if "query_result" in command:
                    downloaded = Path(command[command.index("--download_dir") + 1]) / "img.png"
                    downloaded.write_bytes(b"png")
                    return {
                        "submit_id": "official-1",
                        "gen_status": "success",
                        "downloaded_files": [str(downloaded)],
                    }
                return {"submit_id": "official-1", "gen_status": "querying"}

            runner = AsyncMock(side_effect=fake_run)
            with (
                patch.object(jimeng_cli, "run_cli_json", runner),
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
                patch.object(
                    jimeng_cli,
                    "resolve_dreamina_command",
                    return_value=["/usr/local/bin/dreamina"],
                ),
            ):
                result = await jimeng_cli.generate_media(
                    task_type="text2image",
                    prompt="星空",
                    model="5.0",
                    ratio="1:1",
                    resolution="2k",
                    output_dir=output_dir,
                    public_root=Path(temp_dir),
                    public_url_prefix="/api/outputs",
                    cli_backend="legacy",
                    command_override=["node", "/legacy/jimeng-cli/index.js"],
                    env_overrides={"HOME": str(home_dir)},
                )

            submit_command = runner.await_args_list[0].args[0]
            # The official binary must be used; the account's legacy npm CLI
            # command must never leak into the official invocation.
            self.assertEqual(submit_command[0], "/usr/local/bin/dreamina")
            self.assertIn("text2image", submit_command)
            self.assertEqual(result.media_type, "image")

    async def test_image_task_without_official_login_reports_missing_authorization(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir) / "account-home"
            home_dir.mkdir(parents=True)
            runner = AsyncMock()
            with (
                patch.object(jimeng_cli, "run_cli_json", runner),
                patch.object(
                    jimeng_cli,
                    "resolve_dreamina_command",
                    return_value=["/usr/local/bin/dreamina"],
                ),
            ):
                with self.assertRaises(jimeng_cli.JimengCliOfficialLoginRequired) as raised:
                    await jimeng_cli.generate_media(
                        task_type="text2image",
                        prompt="星空",
                        model="5.0",
                        ratio="1:1",
                        resolution="2k",
                        output_dir=Path(temp_dir) / "scene",
                        cli_backend="auto",
                        env_overrides={"HOME": str(home_dir)},
                    )

        self.assertEqual(runner.await_count, 0)
        self.assertIn("尚未完成官方 CLI 授权登录", str(raised.exception))

    async def test_image_task_with_pending_authorization_reports_pending(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home_dir = Path(temp_dir) / "account-home"
            write_official_token(home_dir, logged_in=False)
            with patch.object(
                jimeng_cli,
                "resolve_dreamina_command",
                return_value=["/usr/local/bin/dreamina"],
            ):
                with self.assertRaises(jimeng_cli.JimengCliOfficialLoginRequired) as raised:
                    await jimeng_cli.generate_media(
                        task_type="text2image",
                        prompt="星空",
                        model="5.0",
                        ratio="1:1",
                        resolution="2k",
                        output_dir=Path(temp_dir) / "scene",
                        env_overrides={"HOME": str(home_dir)},
                    )

        self.assertIn("授权尚未完成", str(raised.exception))

    async def test_image_task_without_official_binary_reports_missing_binary(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(jimeng_cli, "resolve_dreamina_command", return_value=None):
                with self.assertRaises(jimeng_cli.JimengCliError) as raised:
                    await jimeng_cli.generate_media(
                        task_type="text2image",
                        prompt="星空",
                        model="5.0",
                        ratio="1:1",
                        resolution="2k",
                        output_dir=Path(temp_dir) / "scene",
                        env_overrides={"HOME": temp_dir},
                    )

        self.assertIn("未安装官方 dreamina CLI", str(raised.exception))

    def test_video_backend_selection_is_credential_aware_and_home_isolated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            official_home = Path(temp_dir) / "official-home"
            write_official_token(official_home, logged_in=True)
            legacy_home = Path(temp_dir) / "legacy-home"
            token_pool = legacy_home / ".jimeng" / "token-pool.json"
            token_pool.parent.mkdir(parents=True)
            token_pool.write_text('{"tokens": [{"enabled": true}]}', encoding="utf-8")

            with (
                patch.object(
                    jimeng_cli,
                    "resolve_dreamina_command",
                    return_value=["/usr/local/bin/dreamina"],
                ),
                patch.object(
                    jimeng_cli,
                    "resolve_legacy_cli_command",
                    return_value=["node", "/legacy/index.js"],
                ),
            ):
                # Official login in the account HOME wins.
                self.assertEqual(
                    jimeng_cli.resolve_effective_backend(
                        task_type="text2video",
                        env_overrides={"HOME": str(official_home)},
                    ),
                    "dreamina",
                )
                # No official login but a legacy token pool: legacy fallback,
                # so already-logged-in legacy video accounts keep working.
                self.assertEqual(
                    jimeng_cli.resolve_effective_backend(
                        task_type="text2video",
                        env_overrides={
                            "HOME": str(legacy_home),
                            "TOKEN_POOL_FILE": str(token_pool),
                        },
                    ),
                    "legacy",
                )
                # Image tasks are official-only even for the legacy HOME.
                with self.assertRaises(jimeng_cli.JimengCliOfficialLoginRequired):
                    jimeng_cli.resolve_effective_backend(
                        task_type="text2image",
                        env_overrides={
                            "HOME": str(legacy_home),
                            "TOKEN_POOL_FILE": str(token_pool),
                        },
                    )

    async def test_run_cli_json_maps_login_loss_to_actionable_error(self):
        command = [
            sys.executable,
            "-X", "utf8",
            "-c",
            "import sys; sys.stderr.write('未检测到有效登录态，请先执行 dreamina login\\n'); sys.exit(1)",
        ]
        with self.assertRaises(jimeng_cli.JimengCliOfficialLoginRequired) as raised:
            await jimeng_cli.run_cli_json(command, timeout_seconds=15)

        self.assertIn("官方 dreamina CLI 登录已失效或未完成", str(raised.exception))

    async def test_image_editing_inputs_are_never_lossy_optimized(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "original.png"
            source.write_bytes(b"original")

            async def fake_run(command, **_kwargs):
                return {
                    "submit_id": "upscale-1",
                    "gen_status": "fail",
                    "fail_reason": "test stops here",
                }

            with (
                patch.object(
                    jimeng_cli,
                    "prepare_reference_images",
                    AsyncMock(side_effect=AssertionError("must not optimize")),
                ) as optimizer,
                patch.object(jimeng_cli, "run_cli_json", AsyncMock(side_effect=fake_run)) as runner,
            ):
                with self.assertRaises(jimeng_cli.JimengCliGenerationFailed):
                    await jimeng_cli.generate_media(
                        task_type="image_upscale",
                        prompt="",
                        resolution="2k",
                        image_paths=[source],
                        output_dir=root / "outputs",
                        public_root=root / "outputs",
                        timeout_seconds=30,
                        command_override=["dreamina"],
                    )

            optimizer.assert_not_awaited()
            command = runner.await_args_list[0].args[0]
            self.assertEqual(command[command.index("--image") + 1], str(source.resolve()))


class DreaminaQueryResilienceTest(unittest.IsolatedAsyncioTestCase):
    """Transient query failures stay on the owning account instead of requeueing."""

    async def test_split_receipts_cannot_be_discarded_by_a_later_error_or_other_task(self):
        accepted = b'{"submit_id":"accepted","gen_status":"processing"}'
        overload = b'{"ret":1310,"message":"ExceedConcurrencyLimit"}'
        other = b'{"submit_id":"foreign","gen_status":"failed"}'
        for backend in ("dreamina", "legacy"):
            for code, out, err in (
                (1, accepted, overload), (1, overload, accepted),
                (1, accepted + b"\n" + overload, b""), (0, accepted + b"\n" + overload, b""),
                (0, accepted + b"\n" + other, b""), (1, accepted, other),
            ):
                process = FakeCliProcess(returncode=code, stdout=out, stderr=err)
                submitted = []
                conflict = other in out or other in err
                expected = jimeng_cli.JimengCliSubmissionUncertain if conflict else jimeng_cli.JimengCliTaskPending
                with (
                    self.subTest(backend=backend, code=code, out=out, err=err), tempfile.TemporaryDirectory() as folder,
                    patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as spawn,
                    patch.object(jimeng_cli, "reference_image_cache_root", return_value=Path(folder)),
                    patch.object(jimeng_cli, "cli_working_directory", return_value=Path(folder)),
                ):
                    with self.assertRaises(expected):
                        await jimeng_cli.generate_video(
                            prompt="test", duration=5, ratio="16:9", model="seedance2.0fast", region="cn",
                            output_dir=Path(folder), cli_backend=backend, command_override=["fake"],
                            on_submit=submitted.append, timeout_seconds=2,
                        )
                    self.assertEqual(submitted, [] if conflict else ["accepted"])
                    self.assertEqual(spawn.await_count, 1)

    async def test_nonzero_query_error_cannot_override_another_receipt(self):
        for identity in ({"task_id": "other"}, {}, {"submit_id": "submit-owned", "data": {"taskId": "other"}}):
            response = {**identity, "gen_status": "failed", "fail_reason": "AigcComplianceConfirmationRequired"}
            process = FakeCliProcess(returncode=1, stdout=json.dumps(response).encode())
            with (
                self.subTest(identity=identity), tempfile.TemporaryDirectory() as folder,
                patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)),
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
                patch.object(jimeng_cli, "cli_working_directory", return_value=Path(folder)),
            ):
                with self.assertRaises(jimeng_cli.JimengCliTaskPending) as pending:
                    await jimeng_cli.resume_dreamina_video(
                        submit_id="submit-owned", output_dir=Path(folder), public_root=Path(folder),
                        command_override=["fake"],
                    )
                self.assertEqual(pending.exception.submit_id, "submit-owned")

    async def test_local_download_directory_failure_does_not_refund_an_accepted_task(self):
        with tempfile.TemporaryDirectory() as folder:
            for target, method in ((Path, "mkdir"), (tempfile, "mkdtemp")):
                with (
                    self.subTest(method=method), patch.object(target, method, side_effect=OSError("busy disk")),
                    patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
                    patch.object(jimeng_cli, "run_cli_json", AsyncMock()) as runner,
                ):
                    with self.assertRaises(jimeng_cli.JimengCliTaskPending) as pending:
                        await jimeng_cli.resume_dreamina_video(
                            submit_id="submit-owned", output_dir=Path(folder), public_root=Path(folder),
                            command_override=["fake"],
                        )
                    self.assertEqual(pending.exception.submit_id, "submit-owned")
                    runner.assert_not_awaited()

    async def test_invalid_download_path_leaves_the_original_task_pollable(self):
        result = {"submit_id": "submit-owned", "gen_status": "success"}
        expected = "https://media.example/clip?signed=1"
        runner = AsyncMock(side_effect=[{**result, "files": ["\0bad.mp4"]}, {**result, "video_url": expected}])
        with tempfile.TemporaryDirectory() as folder:
            received = await self.wait(folder, runner, AsyncMock())
        self.assertEqual(received.video_url, expected)
        self.assertEqual([call.args[0][2] for call in runner.await_args_list], ["--submit_id=submit-owned"] * 2)

    async def test_paid_cli_receipts_survive_nonzero_exit_and_overload(self):
        for backend in ("dreamina", "legacy"):
            for code, extra in ((1, {}), (0, {"error": {"code": 1310}})):
                payload = {"submit_id": "accepted", "gen_status": "processing", **extra}
                process = FakeCliProcess(returncode=code, stdout=json.dumps(payload).encode(), stderr=b"connection closed")
                submitted = []
                with (
                    self.subTest(backend=backend, code=code), tempfile.TemporaryDirectory() as folder,
                    patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as spawn,
                    patch.object(jimeng_cli, "reference_image_cache_root", return_value=Path(folder)),
                ):
                    with self.assertRaises(jimeng_cli.JimengCliTaskPending) as pending:
                        await jimeng_cli.generate_video(
                            prompt="test", duration=5, ratio="16:9", model="seedance2.0fast", region="cn",
                            output_dir=Path(folder), cli_backend=backend, command_override=["fake"],
                            on_submit=submitted.append, timeout_seconds=2,
                        )
                    self.assertEqual(submitted, ["accepted"])
                    self.assertEqual(pending.exception.submit_id, "accepted")
                    self.assertEqual(spawn.await_count, 1)

    async def test_legacy_nonterminal_or_failed_reply_cannot_deliver_inputs_or_previews(self):
        for extra, expected in (
            ({"gen_status": "failed", "input": {"url": "https://media.example/input.png"}}, jimeng_cli.JimengCliGenerationFailed),
            ({"status": "processing", "preview": {"url": "https://media.example/preview.jpg"}}, jimeng_cli.JimengCliTaskPending),
            ({"status": "processing"}, jimeng_cli.JimengCliTaskPending),
            ({"preview": {"url": "https://media.example/preview.jpg"}}, jimeng_cli.JimengCliTaskPending),
        ):
            payload = {"task_id": "accepted", **extra}
            process = FakeCliProcess(stdout=json.dumps(payload).encode())
            with (
                self.subTest(reply=extra), tempfile.TemporaryDirectory() as folder,
                patch.object(jimeng_cli.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)),
                self.assertRaises(expected),
            ):
                await jimeng_cli.generate_video(
                    prompt="test", duration=5, ratio="16:9", model="seedance2.0fast", region="cn",
                    output_dir=Path(folder), cli_backend="legacy", command_override=["fake"],
                )

    async def test_mixed_submit_receipts_hold_and_overload_with_id_only_polls(self):
        for reply, expected in (
            ({"submit_id": "A", "task_id": "B", "gen_status": "fail"}, jimeng_cli.JimengCliSubmissionUncertain),
            ({"submit_id": "A", "ret": 1310, "message": "ExceedConcurrencyLimit"}, jimeng_cli.JimengCliTaskPending),
            ({"submit_id": "A", "ret": 503, "message": "gateway error"}, jimeng_cli.JimengCliTaskPending),
        ):
            submitted = []
            with (
                self.subTest(reply=reply), tempfile.TemporaryDirectory() as directory,
                patch.object(jimeng_cli, "run_cli_json", AsyncMock(return_value=reply)),
            ):
                with self.assertRaises(expected):
                    await jimeng_cli.generate_video_with_dreamina(
                        prompt="测试", duration=4, ratio="16:9", model="seedance2.0mini",
                        public_root=Path(directory), public_url_prefix="/api/outputs", timeout_seconds=30,
                        output_dir=Path(directory), reference_paths=[], command_override=["dreamina"],
                        on_submit=submitted.append,
                    )
                self.assertEqual(submitted, ["A"] if expected is jimeng_cli.JimengCliTaskPending else [])

    async def test_query_cannot_switch_task_or_deliver_an_unconfirmed_url(self):
        for reply in (
            {"submit_id": "submit-owned", "ret": 403, "message": "denied"},
            {"submit_id": "submit-owned", "data": {"task_id": "other", "gen_status": "success"}},
            {"submit_id": "submit-owned", "taskId": "other", "gen_status": "fail"},
            {"submit_id": "other", "gen_status": "success"},
            {"submit_id": "other", "gen_status": "fail", "fail_reason": "upload phase, no file upload"},
            {"submit_id": "submit-owned", "gen_status": "unexpected"},
            {"gen_status": "success"},
            {"gen_status": "processing"},
            {},
        ):
            with self.subTest(reply=reply), tempfile.TemporaryDirectory() as temp_dir:
                runner = AsyncMock(return_value={**reply, "video_url": "https://media.example/wrong.mp4"})
                updates = []
                with (
                    patch.object(jimeng_cli, "run_cli_json", runner),
                    patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
                    self.assertRaises(jimeng_cli.JimengCliTaskPending) as caught,
                ):
                    await jimeng_cli.resume_dreamina_video(
                        submit_id="submit-owned", output_dir=Path(temp_dir), public_root=Path(temp_dir),
                        command_override=["dreamina"], on_update=updates.append,
                    )
                self.assertEqual(caught.exception.submit_id, "submit-owned")
                self.assertEqual([update.submit_id for update in updates], ["submit-owned"])
                self.assertEqual(runner.await_count, 1)

    async def test_initial_reply_without_task_or_confirmed_status_is_uncertain(self):
        for reply in ({"gen_status": "processing"}, {"gen_status": "unexpected"}, {}):
            with self.subTest(reply=reply), tempfile.TemporaryDirectory() as temp_dir:
                runner = AsyncMock(return_value={**reply, "video_url": "https://media.example/input.mp4"})
                with (
                    patch.object(jimeng_cli, "run_cli_json", runner),
                    self.assertRaises(jimeng_cli.JimengCliSubmissionUncertain),
                ):
                    await jimeng_cli.generate_video_with_dreamina(
                        prompt="测试", duration=4, ratio="16:9", model="seedance2.0mini",
                        public_root=Path(temp_dir), public_url_prefix="/api/outputs", timeout_seconds=30,
                        output_dir=Path(temp_dir), reference_paths=[], command_override=["dreamina"],
                    )
                self.assertEqual(runner.await_count, 1)

    async def wait(self, temp_dir, run_cli, sleep):
        with patch.object(jimeng_cli, "run_cli_json", run_cli), patch.object(jimeng_cli.asyncio, "sleep", sleep):
            return await jimeng_cli.wait_for_dreamina_result(
                command=["dreamina"],
                initial_result={"submit_id": "submit-owned", "gen_status": "querying"},
                output_dir=Path(temp_dir),
                public_root=Path(temp_dir),
                public_url_prefix="/api/outputs",
                timeout_seconds=600,
            )

    async def test_transient_query_errors_are_retried_in_place_with_backoff(self):
        run_cli = AsyncMock(side_effect=[
            jimeng_cli.JimengCliError("即梦 CLI 命令超时"),
            jimeng_cli.JimengCliSpawnError("即梦 CLI 进程暂时无法启动：[Errno 11]"),
            {"submit_id": "submit-owned", "gen_status": "success", "video_url": "https://media.example/clip.mp4"},
        ])
        sleep = AsyncMock()
        with tempfile.TemporaryDirectory() as temp_dir:
            result = await self.wait(temp_dir, run_cli, sleep)

        self.assertEqual(result.submit_id, "submit-owned")
        self.assertEqual(result.video_url, "https://media.example/clip.mp4")
        self.assertEqual(run_cli.await_count, 3)
        delays = [call.args[0] for call in sleep.await_args_list]
        self.assertEqual(delays[-2:], [5.0, 10.0])

    async def test_in_place_retries_are_bounded_before_returning_to_the_scheduler(self):
        run_cli = AsyncMock(side_effect=jimeng_cli.JimengCliError("即梦 CLI 命令失败：connection reset"))
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(jimeng_cli.JimengCliTaskPending) as raised:
                await self.wait(temp_dir, run_cli, AsyncMock())

        self.assertEqual(raised.exception.submit_id, "submit-owned")
        self.assertEqual(run_cli.await_count, jimeng_cli.QUERY_RETRY_ATTEMPTS)
        self.assertEqual(jimeng_cli.query_retry_delay(1), 5.0)
        self.assertEqual(jimeng_cli.query_retry_delay(10), jimeng_cli.QUERY_RETRY_MAX_DELAY_SECONDS)

    async def test_expired_login_while_polling_is_reported_not_retried(self):
        run_cli = AsyncMock(side_effect=jimeng_cli.JimengCliOfficialLoginRequired("官方 dreamina CLI 登录已失效"))
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(jimeng_cli.JimengCliOfficialLoginRequired):
                await self.wait(temp_dir, run_cli, AsyncMock())

        self.assertEqual(run_cli.await_count, 1)

    async def test_process_spawn_failure_is_a_cli_error(self):
        spawn = AsyncMock(side_effect=BlockingIOError(11, "Resource temporarily unavailable"))
        with patch.object(jimeng_cli.asyncio, "create_subprocess_exec", spawn):
            with self.assertRaises(jimeng_cli.JimengCliSpawnError) as raised:
                await jimeng_cli.run_cli_json(["dreamina", "query_result"], timeout_seconds=5)

        self.assertIn("暂时无法启动", str(raised.exception))
        self.assertIsInstance(raised.exception.__cause__, BlockingIOError)


if __name__ == "__main__":
    unittest.main()

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import jimeng_cli
from backend import patch_jimeng_cli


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
        self.assertIn("绑定剪映账号", detail)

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
        self.assertIn("绑定剪映账号", str(raised.exception))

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
            "ExceedConcurrencyLimit",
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
            data_home = Path(temp_dir) / "data-home"
            with (
                patch.dict(os.environ, {"XDG_DATA_HOME": str(data_home)}, clear=False),
                patch.object(jimeng_cli, "resolve_dreamina_command", return_value=["dreamina"]),
                patch.object(jimeng_cli, "resolve_legacy_cli_command", return_value=None),
            ):
                self.assertFalse(
                    jimeng_cli.cli_public_status()["officialCredentialsConfigured"]
                )

                credentials_file = data_home / "dreamina" / "byted_cli_user_token.json"
                credentials_file.parent.mkdir(parents=True)
                credentials_file.write_text('{"configured":true}', encoding="utf-8")

                self.assertTrue(
                    jimeng_cli.cli_public_status()["officialCredentialsConfigured"]
                )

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

    async def test_official_cli_downloads_successful_remote_result_for_compilation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "scene"
            downloaded_file = output_dir / "clip.mp4"

            async def fake_run(command, **_kwargs):
                if "query_result" in command:
                    output_dir.mkdir(parents=True, exist_ok=True)
                    downloaded_file.write_bytes(b"video")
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
                response = responses.pop(0)
                if response.get("gen_status") == "success":
                    output_dir.mkdir(parents=True, exist_ok=True)
                    downloaded_file.write_bytes(b"video")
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


if __name__ == "__main__":
    unittest.main()

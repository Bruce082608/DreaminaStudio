import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import jimeng_cli


class JimengCliTest(unittest.IsolatedAsyncioTestCase):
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
                {"submit_id": "submit-2", "gen_status": "processing"},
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
                )

            self.assertEqual(runner.await_count, 3)
            self.assertEqual(runner.await_args_list[0].args[0].count("text2video"), 1)
            self.assertTrue(all("text2video" not in call.args[0] for call in runner.await_args_list[1:]))
            self.assertEqual(result.files, [str(downloaded_file)])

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

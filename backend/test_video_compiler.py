import asyncio
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.video_compiler import (
    FfmpegUnavailable,
    VideoCompilationError,
    compile_video_clips,
)


class FakeProcess:
    def __init__(
        self,
        return_code,
        output_path=None,
        stderr=b"",
        *,
        stdout=b"",
        hangs=False,
    ):
        self.planned_return_code = return_code
        self.output_path = output_path
        self.stderr = stderr
        self.stdout = stdout
        self.hangs = hangs
        self.returncode = None
        self.killed = False
        self._never_complete = asyncio.Event()

    async def communicate(self):
        if self.hangs:
            await self._never_complete.wait()
        self.returncode = self.planned_return_code
        if self.output_path is not None and self.returncode == 0:
            self.output_path.write_bytes(b"compiled-video")
        elif self.output_path is not None:
            self.output_path.write_bytes(b"partial-output")
        return self.stdout, self.stderr

    def kill(self):
        self.killed = True
        self.returncode = -9

    async def wait(self):
        return self.returncode


class VideoCompilerTest(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def probe_output(
        *,
        has_audio=True,
        duration=2.0,
        video_duration=None,
        audio_duration=None,
        codec_name="aac",
        sample_rate="48000",
        channels=2,
        channel_layout="stereo",
    ):
        effective_video_duration = duration if video_duration is None else video_duration
        effective_audio_duration = duration if audio_duration is None else audio_duration
        streams = [
            {"codec_type": "video", "duration": str(effective_video_duration)}
        ]
        if has_audio:
            streams.append(
                {
                    "codec_type": "audio",
                    "codec_name": codec_name,
                    "sample_rate": sample_rate,
                    "channels": channels,
                    "channel_layout": channel_layout,
                    "duration": str(effective_audio_duration),
                }
            )
        return json.dumps(
            {"streams": streams, "format": {"duration": str(duration)}}
        ).encode("utf-8")

    async def test_copy_success_atomically_replaces_output_and_cleans_manifest(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clip = directory / "first clip's.mp4"
            clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            commands = []
            manifests = []

            async def create_process(*arguments, **kwargs):
                commands.append(arguments)
                if arguments[0] == "ffprobe":
                    return FakeProcess(0, stdout=self.probe_output(duration=2.0))
                manifest = Path(arguments[arguments.index("-i") + 1])
                manifests.append(manifest.read_text(encoding="utf-8"))
                return FakeProcess(0, Path(arguments[-1]))

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                result = await compile_video_clips([clip], output)

            self.assertEqual(result, output.absolute())
            self.assertEqual(output.read_bytes(), b"compiled-video")
            ffmpeg_commands = [command for command in commands if command[0] == "ffmpeg"]
            self.assertEqual(len(ffmpeg_commands), 1)
            self.assertIn("concat", ffmpeg_commands[0])
            self.assertIn("copy", ffmpeg_commands[0])
            self.assertIn("first clip'\\''s.mp4", manifests[0])
            self.assertFalse(any(path.suffix == ".ffconcat" for path in directory.iterdir()))
            self.assertFalse(
                any(path.name.startswith(".dreamina-compile-") for path in directory.iterdir())
            )

    async def test_copy_failure_falls_back_to_h264_aac_filter_concat(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clips = [directory / "one.mp4", directory / "two.mp4"]
            for clip in clips:
                clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            commands = []
            outcomes = [(1, b"stream mismatch"), (0, b"")]

            async def create_process(*arguments, **kwargs):
                commands.append(arguments)
                if arguments[0] == "ffprobe":
                    probed_path = Path(arguments[-1])
                    duration = 2.0 if probed_path in clips else 4.0
                    return FakeProcess(0, stdout=self.probe_output(duration=duration))
                return_code, stderr = outcomes.pop(0)
                return FakeProcess(return_code, Path(arguments[-1]), stderr)

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                await compile_video_clips(clips, output, volume=0.5)

            ffmpeg_commands = [command for command in commands if command[0] == "ffmpeg"]
            self.assertEqual(len(ffmpeg_commands), 2)
            fallback = ffmpeg_commands[1]
            filter_graph = fallback[fallback.index("-filter_complex") + 1]
            self.assertEqual(fallback.count("-i"), 2)
            self.assertIn("concat=n=2:v=1:a=1", filter_graph)
            self.assertIn("volume=0.5", filter_graph)
            self.assertIn("libx264", fallback)
            self.assertIn("aac", fallback)
            self.assertEqual(output.read_bytes(), b"compiled-video")

    async def test_fallback_synthesizes_silence_for_mixed_audio_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clips = [directory / "with-audio.mp4", directory / "silent.mp4"]
            for clip in clips:
                clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            commands = []

            async def create_process(*arguments, **kwargs):
                commands.append(arguments)
                if arguments[0] == "ffprobe":
                    probed_path = Path(arguments[-1])
                    if probed_path not in clips:
                        return FakeProcess(
                            0,
                            stdout=self.probe_output(has_audio=True, duration=3.75),
                        )
                    has_audio = probed_path.name == "with-audio.mp4"
                    duration = 1.25 if has_audio else 2.5
                    return FakeProcess(
                        0,
                        stdout=self.probe_output(
                            has_audio=has_audio,
                            duration=duration,
                        ),
                    )
                return FakeProcess(0, Path(arguments[-1]))

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                await compile_video_clips(clips, output)

            ffmpeg_commands = [command for command in commands if command[0] == "ffmpeg"]
            self.assertEqual(len(ffmpeg_commands), 1)
            fallback = ffmpeg_commands[0]
            filter_graph = fallback[fallback.index("-filter_complex") + 1]
            self.assertNotIn("concat", fallback[: fallback.index("-filter_complex")])
            self.assertIn("[0:a:0]", filter_graph)
            self.assertIn("apad,atrim=duration=1.25", filter_graph)
            self.assertNotIn("[1:a:0]", filter_graph)
            self.assertIn("anullsrc=channel_layout=stereo:sample_rate=48000", filter_graph)
            self.assertIn("atrim=duration=2.5", filter_graph)
            self.assertIn("concat=n=2:v=1:a=1", filter_graph)
            self.assertEqual(output.read_bytes(), b"compiled-video")

    async def test_invalid_copy_audio_duration_triggers_transcode_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clips = [directory / "one.mp4", directory / "two.mp4"]
            for clip in clips:
                clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            ffmpeg_commands = []
            output_probe_count = 0

            async def create_process(*arguments, **kwargs):
                nonlocal output_probe_count
                if arguments[0] == "ffprobe":
                    probed_path = Path(arguments[-1])
                    if probed_path in clips:
                        return FakeProcess(
                            0,
                            stdout=self.probe_output(has_audio=True, duration=1.0),
                        )
                    output_probe_count += 1
                    if output_probe_count == 1:
                        return FakeProcess(
                            0,
                            stdout=self.probe_output(
                                has_audio=True,
                                duration=2.0,
                                audio_duration=1.0,
                            ),
                        )
                    return FakeProcess(
                        0,
                        stdout=self.probe_output(has_audio=True, duration=2.0),
                    )
                ffmpeg_commands.append(arguments)
                return FakeProcess(0, Path(arguments[-1]))

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                await compile_video_clips(clips, output)

            self.assertEqual(len(ffmpeg_commands), 2)
            self.assertIn("copy", ffmpeg_commands[0])
            self.assertIn("-filter_complex", ffmpeg_commands[1])
            self.assertEqual(output.read_bytes(), b"compiled-video")

    async def test_mismatched_audio_layout_skips_stream_copy(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clips = [directory / "mono.mp4", directory / "stereo.mp4"]
            for clip in clips:
                clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            ffmpeg_commands = []

            async def create_process(*arguments, **kwargs):
                if arguments[0] == "ffprobe":
                    probed_path = Path(arguments[-1])
                    if probed_path == clips[0]:
                        return FakeProcess(
                            0,
                            stdout=self.probe_output(
                                duration=1.0,
                                channels=1,
                                channel_layout="mono",
                            ),
                        )
                    if probed_path == clips[1]:
                        return FakeProcess(
                            0,
                            stdout=self.probe_output(duration=1.0),
                        )
                    return FakeProcess(
                        0,
                        stdout=self.probe_output(duration=2.0),
                    )
                ffmpeg_commands.append(arguments)
                return FakeProcess(0, Path(arguments[-1]))

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                await compile_video_clips(clips, output)

            self.assertEqual(len(ffmpeg_commands), 1)
            self.assertIn("-filter_complex", ffmpeg_commands[0])
            self.assertNotIn("copy", ffmpeg_commands[0])
            self.assertEqual(output.read_bytes(), b"compiled-video")

    async def test_fallback_synthesizes_silence_when_all_inputs_are_silent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clips = [directory / "silent-one.mp4", directory / "silent-two.mp4"]
            for clip in clips:
                clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            ffmpeg_calls = 0
            fallback = None

            async def create_process(*arguments, **kwargs):
                nonlocal ffmpeg_calls, fallback
                if arguments[0] == "ffprobe":
                    if Path(arguments[-1]) not in clips:
                        return FakeProcess(
                            0,
                            stdout=self.probe_output(has_audio=True, duration=6.0),
                        )
                    return FakeProcess(
                        0,
                        stdout=self.probe_output(has_audio=False, duration=3.0),
                    )
                ffmpeg_calls += 1
                if ffmpeg_calls == 2:
                    fallback = arguments
                return FakeProcess(
                    1 if ffmpeg_calls == 1 else 0,
                    Path(arguments[-1]),
                    b"missing audio" if ffmpeg_calls == 1 else b"",
                )

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                await compile_video_clips(clips, output, volume=0.25)

            self.assertIsNotNone(fallback)
            filter_graph = fallback[fallback.index("-filter_complex") + 1]
            self.assertEqual(filter_graph.count("anullsrc="), 2)
            self.assertNotIn(":a:0]", filter_graph)
            self.assertNotIn("volume=0.25", filter_graph)
            self.assertIn("concat=n=2:v=1:a=1", filter_graph)
            self.assertEqual(output.read_bytes(), b"compiled-video")

    async def test_timeout_kills_process_and_removes_temporary_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clip = directory / "clip.mp4"
            clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            processes = []

            async def create_process(*arguments, **kwargs):
                if arguments[0] == "ffprobe":
                    return FakeProcess(0, stdout=self.probe_output(duration=2.0))
                process = FakeProcess(0, Path(arguments[-1]), hangs=True)
                processes.append(process)
                return process

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                with self.assertRaisesRegex(VideoCompilationError, "timed out"):
                    await compile_video_clips([clip], output, timeout_seconds=0.01)

            self.assertTrue(processes[0].killed)
            self.assertFalse(output.exists())
            self.assertEqual(list(directory.iterdir()), [clip])

    async def test_atomic_replace_oserror_is_wrapped_and_temporary_files_are_removed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clip = directory / "clip.mp4"
            clip.write_bytes(b"clip")
            output = directory / "final.mp4"

            async def create_process(*arguments, **kwargs):
                if arguments[0] == "ffprobe":
                    return FakeProcess(0, stdout=self.probe_output(duration=2.0))
                return FakeProcess(0, Path(arguments[-1]))

            with (
                patch(
                    "backend.video_compiler.asyncio.create_subprocess_exec",
                    side_effect=create_process,
                ),
                patch(
                    "backend.video_compiler.os.replace",
                    side_effect=OSError("disk full"),
                ),
            ):
                with self.assertRaisesRegex(VideoCompilationError, "disk full"):
                    await compile_video_clips([clip], output)

            self.assertFalse(output.exists())
            self.assertEqual(list(directory.iterdir()), [clip])

    async def test_probe_timeout_kills_process_and_removes_copy_artifact(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clip = directory / "clip.mp4"
            clip.write_bytes(b"clip")
            output = directory / "final.mp4"
            processes = []

            async def create_process(*arguments, **kwargs):
                if arguments[0] == "ffmpeg":
                    return FakeProcess(1, Path(arguments[-1]), b"copy failed")
                process = FakeProcess(0, stdout=self.probe_output(), hangs=True)
                processes.append(process)
                return process

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ):
                with self.assertRaisesRegex(VideoCompilationError, "ffprobe timed out"):
                    await compile_video_clips([clip], output, timeout_seconds=0.01)

            self.assertTrue(processes[0].killed)
            self.assertFalse(output.exists())
            self.assertEqual(list(directory.iterdir()), [clip])

    async def test_empty_input_is_rejected_without_starting_ffmpeg(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            create_process = AsyncMock()
            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                create_process,
            ):
                with self.assertRaisesRegex(VideoCompilationError, "At least one"):
                    await compile_video_clips([], Path(temp_dir) / "final.mp4")
            create_process.assert_not_awaited()

    async def test_clip_without_video_stream_is_rejected_as_compilation_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clip = directory / "audio-only.mp4"
            clip.write_bytes(b"clip")
            probe_output = json.dumps(
                {
                    "streams": [{"codec_type": "audio", "duration": "2.0"}],
                    "format": {"duration": "2.0"},
                }
            ).encode("utf-8")

            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                AsyncMock(return_value=FakeProcess(0, stdout=probe_output)),
            ):
                with self.assertRaisesRegex(VideoCompilationError, "invalid metadata"):
                    await compile_video_clips([clip], directory / "final.mp4")

    async def test_missing_ffmpeg_raises_specific_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            clip = directory / "clip.mp4"
            clip.write_bytes(b"clip")
            with patch(
                "backend.video_compiler.asyncio.create_subprocess_exec",
                AsyncMock(side_effect=FileNotFoundError),
            ):
                with self.assertRaises(FfmpegUnavailable):
                    await compile_video_clips([clip], directory / "final.mp4")

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "ffmpeg and ffprobe are required for the integration regression",
    )
    async def test_real_mixed_audio_compilation_keeps_audio_for_full_duration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            with_audio = directory / "with-audio.mp4"
            silent = directory / "silent.mp4"
            output = directory / "final.mp4"
            common = ["-hide_banner", "-loglevel", "error", "-y"]
            subprocess.run(
                [
                    "ffmpeg",
                    *common,
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=320x240:r=25:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=48000:duration=1",
                    "-shortest",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(with_audio),
                ],
                check=True,
            )
            subprocess.run(
                [
                    "ffmpeg",
                    *common,
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=320x240:r=25:d=1",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-an",
                    str(silent),
                ],
                check=True,
            )

            await compile_video_clips([with_audio, silent], output, timeout_seconds=30)

            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type,duration",
                    "-of",
                    "json",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            streams = json.loads(probe.stdout)["streams"]
            video_duration = float(
                next(stream["duration"] for stream in streams if stream["codec_type"] == "video")
            )
            audio_duration = float(
                next(stream["duration"] for stream in streams if stream["codec_type"] == "audio")
            )
            self.assertGreater(video_duration, 1.8)
            self.assertAlmostEqual(audio_duration, video_duration, delta=0.25)


if __name__ == "__main__":
    unittest.main()

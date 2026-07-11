import asyncio
import json
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence


class VideoCompilationError(RuntimeError):
    pass


class FfmpegUnavailable(VideoCompilationError):
    pass


@dataclass(frozen=True)
class _ClipProbe:
    has_audio: bool
    duration_seconds: float
    video_duration_seconds: float
    audio_duration_seconds: Optional[float]
    audio_topology: Optional[tuple[int, str, str, str, str]]


def _concat_quote(path: Path) -> str:
    value = path.as_posix()
    if any(character in value for character in ("\x00", "\r", "\n")):
        raise VideoCompilationError("Video clip paths cannot contain line breaks or NUL bytes")
    return "'" + value.replace("'", "'\\''") + "'"


def _reserve_output_path(directory: Path) -> Path:
    descriptor, name = tempfile.mkstemp(
        prefix=".dreamina-compile-",
        suffix=".mp4",
        dir=directory,
    )
    os.close(descriptor)
    return Path(name)


def _diagnostic(stderr: bytes) -> str:
    message = stderr.decode("utf-8", errors="replace").strip()
    if not message:
        return "ffmpeg returned no diagnostic output"
    return message[-2000:]


async def _kill_process(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        process.kill()
    except ProcessLookupError:
        pass
    try:
        await process.wait()
    except ProcessLookupError:
        pass


async def _run_media_tool(
    executable: str,
    arguments: Sequence[str],
    timeout_seconds: float,
    *,
    capture_stdout: bool = False,
) -> tuple[int, bytes, bytes]:
    try:
        process = await asyncio.create_subprocess_exec(
            executable,
            *arguments,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=(
                asyncio.subprocess.PIPE
                if capture_stdout
                else asyncio.subprocess.DEVNULL
            ),
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise FfmpegUnavailable(
            f"{executable} is not installed or is not available on PATH"
        ) from exc
    except OSError as exc:
        raise VideoCompilationError(f"Unable to start {executable}: {exc}") from exc

    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(),
            timeout=timeout_seconds,
        )
    except asyncio.TimeoutError as exc:
        await _kill_process(process)
        raise VideoCompilationError(
            f"{executable} timed out after {timeout_seconds:g} seconds"
        ) from exc
    except asyncio.CancelledError:
        await asyncio.shield(_kill_process(process))
        raise
    except Exception as exc:
        await _kill_process(process)
        raise VideoCompilationError(f"{executable} process failed: {exc}") from exc

    if process.returncode is None:
        await _kill_process(process)
        raise VideoCompilationError(f"{executable} exited without a return code")
    return process.returncode, stdout or b"", stderr or b""


async def _run_ffmpeg(arguments: Sequence[str], timeout_seconds: float) -> tuple[int, bytes]:
    return_code, _, stderr = await _run_media_tool(
        "ffmpeg",
        arguments,
        timeout_seconds,
    )
    return return_code, stderr


async def _probe_clip(clip_path: Path, timeout_seconds: float) -> _ClipProbe:
    return_code, stdout, stderr = await _run_media_tool(
        "ffprobe",
        (
            "-v",
            "error",
            "-show_entries",
            (
                "stream=codec_type,codec_name,sample_rate,channels,"
                "channel_layout,duration:format=duration"
            ),
            "-of",
            "json",
            str(clip_path),
        ),
        timeout_seconds,
        capture_stdout=True,
    )
    if return_code != 0:
        raise VideoCompilationError(
            f"ffprobe could not inspect {clip_path.name}: {_diagnostic(stderr)}"
        )

    try:
        payload = json.loads(stdout.decode("utf-8"))
        streams = payload.get("streams") or []
        video_stream = next(
            stream for stream in streams if stream.get("codec_type") == "video"
        )
        audio_streams = [
            stream for stream in streams if stream.get("codec_type") == "audio"
        ]
        audio_stream = audio_streams[0] if audio_streams else None
        format_duration_value = (payload.get("format") or {}).get("duration")
        format_duration = (
            None
            if format_duration_value in (None, "N/A")
            else float(format_duration_value)
        )
        video_duration_value = video_stream.get("duration")
        video_duration = (
            format_duration
            if video_duration_value in (None, "N/A")
            else float(video_duration_value)
        )
        if video_duration is None:
            raise ValueError("missing video duration")
        audio_duration: Optional[float] = None
        if audio_stream is not None:
            audio_duration_value = audio_stream.get("duration")
            audio_duration = (
                format_duration
                if audio_duration_value in (None, "N/A")
                else float(audio_duration_value)
            )
            audio_topology = (
                len(audio_streams),
                str(audio_stream.get("codec_name") or ""),
                str(audio_stream.get("sample_rate") or ""),
                str(audio_stream.get("channels") or ""),
                str(audio_stream.get("channel_layout") or ""),
            )
        else:
            audio_topology = None
        duration_seconds = video_duration
    except (AttributeError, StopIteration, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise VideoCompilationError(
            f"ffprobe returned invalid metadata for {clip_path.name}"
        ) from exc

    durations = [duration_seconds, video_duration]
    if audio_duration is not None:
        durations.append(audio_duration)
    if any(not math.isfinite(value) or value <= 0 for value in durations):
        raise VideoCompilationError(
            f"ffprobe returned an invalid duration for {clip_path.name}"
        )
    return _ClipProbe(
        has_audio=audio_stream is not None,
        duration_seconds=duration_seconds,
        video_duration_seconds=video_duration,
        audio_duration_seconds=audio_duration,
        audio_topology=audio_topology,
    )


def _validate_compiled_probe(
    probe: _ClipProbe,
    *,
    expected_duration: float,
    expected_audio: bool,
) -> None:
    tolerance = max(0.5, min(2.0, expected_duration * 0.02))
    if abs(probe.video_duration_seconds - expected_duration) > tolerance:
        raise VideoCompilationError(
            "Compiled video duration does not match its source clips "
            f"({probe.video_duration_seconds:.3f}s vs {expected_duration:.3f}s)"
        )
    if expected_audio and not probe.has_audio:
        raise VideoCompilationError("Compiled video is missing its expected audio stream")
    if probe.has_audio:
        if probe.audio_duration_seconds is None:
            raise VideoCompilationError("Compiled video audio duration is unavailable")
        if abs(probe.audio_duration_seconds - expected_duration) > tolerance:
            raise VideoCompilationError(
                "Compiled audio duration does not match its source clips "
                f"({probe.audio_duration_seconds:.3f}s vs {expected_duration:.3f}s)"
            )


def _copy_arguments(manifest_path: Path, staged_path: Path) -> list[str]:
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(manifest_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(staged_path),
    ]


def _volume_arguments(source_path: Path, staged_path: Path, volume: float) -> list[str]:
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-i",
        str(source_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-filter:a",
        f"volume={volume:g}",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(staged_path),
    ]


def _fallback_arguments(
    clip_paths: Sequence[Path],
    clip_probes: Sequence[_ClipProbe],
    staged_path: Path,
    volume: Optional[float],
) -> list[str]:
    arguments = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    for clip_path in clip_paths:
        arguments.extend(("-i", str(clip_path)))

    filters: list[str] = []
    concat_inputs: list[str] = []
    volume_filter = "" if volume is None else f",volume={volume:g}"
    for index, probe in enumerate(clip_probes):
        duration = f"{probe.duration_seconds:.9g}"
        filters.append(
            f"[{index}:v:0]setpts=PTS-STARTPTS,setsar=1,format=yuv420p[v{index}]"
        )
        if probe.has_audio:
            filters.append(
                f"[{index}:a:0]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"apad,atrim=duration={duration},asetpts=PTS-STARTPTS"
                f"{volume_filter}[a{index}]"
            )
        else:
            filters.append(
                "anullsrc=channel_layout=stereo:sample_rate=48000,"
                f"atrim=duration={duration},asetpts=PTS-STARTPTS[a{index}]"
            )
        concat_inputs.extend((f"[v{index}]", f"[a{index}]"))
    filters.append(
        "".join(concat_inputs)
        + f"concat=n={len(clip_paths)}:v=1:a=1[vout][aout]"
    )

    arguments.extend(
        (
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(staged_path),
        )
    )
    return arguments


async def _compile_video_clips(
    clip_paths: Sequence[Path],
    output_path: Path,
    *,
    volume: Optional[float] = None,
    timeout_seconds: float = 300.0,
) -> Path:
    if not clip_paths:
        raise VideoCompilationError("At least one video clip is required")

    try:
        normalized_timeout = float(timeout_seconds)
    except (TypeError, ValueError) as exc:
        raise VideoCompilationError("timeout_seconds must be a positive number") from exc
    if not math.isfinite(normalized_timeout) or normalized_timeout <= 0:
        raise VideoCompilationError("timeout_seconds must be a positive number")

    normalized_volume: Optional[float] = None
    if volume is not None:
        try:
            normalized_volume = float(volume)
        except (TypeError, ValueError) as exc:
            raise VideoCompilationError("volume must be a non-negative number") from exc
        if not math.isfinite(normalized_volume) or normalized_volume < 0:
            raise VideoCompilationError("volume must be a non-negative number")
        if normalized_volume == 1.0:
            normalized_volume = None

    resolved_clips: list[Path] = []
    for clip_path in clip_paths:
        try:
            resolved_path = Path(clip_path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise VideoCompilationError(f"Video clip does not exist: {clip_path}") from exc
        if not resolved_path.is_file():
            raise VideoCompilationError(f"Video clip is not a file: {clip_path}")
        _concat_quote(resolved_path)
        resolved_clips.append(resolved_path)

    destination = Path(output_path).expanduser().absolute()
    destination.parent.mkdir(parents=True, exist_ok=True)
    clip_probes = [
        await _probe_clip(clip_path, normalized_timeout)
        for clip_path in resolved_clips
    ]
    expected_duration = sum(probe.duration_seconds for probe in clip_probes)
    expected_audio = any(probe.has_audio for probe in clip_probes)
    audio_topology_matches = len({probe.audio_topology for probe in clip_probes}) == 1
    manifest_path: Optional[Path] = None
    temporary_paths: set[Path] = set()
    operation_failed = False

    try:
        copy_code = -1
        final_staged_path: Optional[Path] = None
        failure_diagnostics: list[str] = []
        if audio_topology_matches:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                prefix=".dreamina-concat-",
                suffix=".ffconcat",
                dir=destination.parent,
                delete=False,
            ) as manifest:
                manifest_path = Path(manifest.name)
                manifest.write("ffconcat version 1.0\n")
                for clip_path in resolved_clips:
                    manifest.write(f"file {_concat_quote(clip_path)}\n")

            copy_output = _reserve_output_path(destination.parent)
            temporary_paths.add(copy_output)
            copy_code, copy_stderr = await _run_ffmpeg(
                _copy_arguments(manifest_path, copy_output),
                normalized_timeout,
            )
            final_staged_path = copy_output
            if copy_code != 0:
                failure_diagnostics.append(_diagnostic(copy_stderr))
            if copy_code == 0 and normalized_volume is not None:
                volume_output = _reserve_output_path(destination.parent)
                temporary_paths.add(volume_output)
                volume_code, volume_stderr = await _run_ffmpeg(
                    _volume_arguments(copy_output, volume_output, normalized_volume),
                    normalized_timeout,
                )
                if volume_code == 0:
                    final_staged_path = volume_output
                else:
                    copy_code = volume_code
                    failure_diagnostics.append(_diagnostic(volume_stderr))

            if copy_code == 0 and final_staged_path is not None:
                try:
                    copied_probe = await _probe_clip(final_staged_path, normalized_timeout)
                    _validate_compiled_probe(
                        copied_probe,
                        expected_duration=expected_duration,
                        expected_audio=expected_audio,
                    )
                except FfmpegUnavailable:
                    raise
                except VideoCompilationError as exc:
                    copy_code = -1
                    failure_diagnostics.append(str(exc))
        else:
            failure_diagnostics.append(
                "Input clips have inconsistent audio stream topology"
            )

        if copy_code != 0:
            fallback_output = _reserve_output_path(destination.parent)
            temporary_paths.add(fallback_output)
            fallback_code, fallback_stderr = await _run_ffmpeg(
                _fallback_arguments(
                    resolved_clips,
                    clip_probes,
                    fallback_output,
                    normalized_volume,
                ),
                normalized_timeout,
            )
            if fallback_code != 0:
                diagnostics = " | ".join(
                    failure_diagnostics + [_diagnostic(fallback_stderr)]
                )
                raise VideoCompilationError(
                    f"ffmpeg could not concatenate the video clips: {diagnostics}"
                )
            final_staged_path = fallback_output
            fallback_probe = await _probe_clip(fallback_output, normalized_timeout)
            _validate_compiled_probe(
                fallback_probe,
                expected_duration=expected_duration,
                expected_audio=expected_audio,
            )

        if (
            final_staged_path is None
            or not final_staged_path.is_file()
            or final_staged_path.stat().st_size == 0
        ):
            raise VideoCompilationError("ffmpeg did not produce a video file")
        os.replace(final_staged_path, destination)
        return destination
    except BaseException:
        operation_failed = True
        raise
    finally:
        cleanup_error: Optional[OSError] = None
        if manifest_path is not None:
            try:
                manifest_path.unlink(missing_ok=True)
            except OSError as exc:
                cleanup_error = exc
        for temporary_path in temporary_paths:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError as exc:
                cleanup_error = cleanup_error or exc
        if cleanup_error is not None and not operation_failed:
            raise cleanup_error


async def compile_video_clips(
    clip_paths: Sequence[Path],
    output_path: Path,
    *,
    volume: Optional[float] = None,
    timeout_seconds: float = 300.0,
) -> Path:
    try:
        return await _compile_video_clips(
            clip_paths,
            output_path,
            volume=volume,
            timeout_seconds=timeout_seconds,
        )
    except asyncio.CancelledError:
        raise
    except VideoCompilationError:
        raise
    except OSError as exc:
        raise VideoCompilationError(f"Video file operation failed: {exc}") from exc

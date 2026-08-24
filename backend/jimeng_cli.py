import asyncio
import inspect
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Optional


logger = logging.getLogger(__name__)


class JimengCliError(RuntimeError):
    pass


class JimengCliConcurrencyLimited(JimengCliError):
    retry_without_attempt_limit = True
    requeue_immediately = True

    def __init__(self, detail: str, retry_delay_seconds: float = 15.0) -> None:
        super().__init__("即梦官方当前并发已满，任务已进入站内排队")
        self.detail = detail.strip()
        self.retry_delay_seconds = max(float(retry_delay_seconds), 0.1)


class JimengCliGenerationFailed(JimengCliError):
    def __init__(
        self,
        *,
        submit_id: Optional[str],
        reason: str,
        result: Any,
    ) -> None:
        normalized_reason = reason.strip() or "即梦官方未提供失败原因"
        normalized_lower = normalized_reason.lower()
        resource_store_failure = any(
            marker in normalized_lower
            for marker in (
                "saveresourceref",
                "resource store",
                "ret=10017",
            )
        )
        if "post-tns check did not pass" in normalized_lower:
            message = "即梦内容安全后检未通过"
        elif "upload phase, no file upload" in normalized_lower:
            message = "即梦参考图上传服务暂时异常"
        elif resource_store_failure:
            message = "即梦参考图资源保存服务暂时异常"
        else:
            message = f"即梦生成失败：{normalized_reason}"
        super().__init__(message)
        self.submit_id = submit_id
        self.reason = normalized_reason
        self.result = result
        self.retry_with_new_submission = any(
            marker in normalized_lower
            for marker in (
                "post-tns check did not pass",
                "upload phase, no file upload",
            )
        )
        # Dreamina can briefly report saveResourceRef as failed and later
        # expose the same submit id as querying again. Verify the existing
        # submission once before creating a replacement to avoid duplicates.
        self.retry_with_same_submission = resource_store_failure
        if "upload phase, no file upload" in normalized_lower:
            self.retry_delay_seconds = 15.0
        elif resource_store_failure:
            self.retry_delay_seconds = 30.0


class JimengCliTaskPending(JimengCliError):
    def __init__(
        self,
        submit_id: str,
        status: Optional[str] = None,
        queue_info: Optional["JimengCliQueueInfo"] = None,
        detail: Optional[str] = None,
    ) -> None:
        message = "即梦任务仍在处理中；将继续查询同一任务"
        if detail:
            message = f"即梦官方状态查询暂时异常，将继续查询原任务：{detail}"
        super().__init__(message)
        self.submit_id = submit_id
        self.status = status or "querying"
        self.queue_info = queue_info
        self.detail = detail
        self.retry_without_attempt_limit = True


class JimengCliSubmissionUncertain(JimengCliError):
    pass


LEGACY_CLI_MODEL_IDS = {
    "seedance2.5": "jimeng-video-seedance-2.5",
    "seedance2.0": "jimeng-video-seedance-2.0",
    "seedance2.0_vip": "jimeng-video-seedance-2.0-vip",
    "seedance2.0fast": "jimeng-video-seedance-2.0-fast",
    "seedance2.0fast_vip": "jimeng-video-seedance-2.0-fast-vip",
    "seedance2.0mini": "jimeng-video-seedance-2.0-mini",
}
REFERENCE_CAPABLE_MODELS = {
    "seedance2.5",
    "seedance2.0",
    "seedance2.0_vip",
    "seedance2.0fast",
    "seedance2.0fast_vip",
    "seedance2.0mini",
}


@dataclass
class JimengCliResult:
    video_url: str
    files: list[str]
    submit_id: Optional[str] = None


@dataclass(frozen=True)
class JimengCliQueueInfo:
    tasks_ahead: Optional[int] = None
    position: Optional[int] = None
    total: Optional[int] = None
    estimated_wait_seconds: Optional[int] = None


@dataclass(frozen=True)
class JimengCliTaskUpdate:
    submit_id: str
    status: str
    queue_info: Optional[JimengCliQueueInfo] = None


def resolve_dreamina_command() -> Optional[list[str]]:
    configured_command = os.getenv("DREAMINA_CLI")
    if configured_command:
        configured_path = Path(configured_command).expanduser()
        if configured_path.is_file():
            return [str(configured_path.resolve())]
        return [configured_command]

    wrapper = shutil.which("dreamina")
    if wrapper:
        return [wrapper]

    fallback_path = Path.home() / ".local" / "bin" / "dreamina"
    if fallback_path.is_file():
        return [str(fallback_path)]

    return None


def resolve_legacy_cli_command() -> Optional[list[str]]:
    node_path = shutil.which("node")
    if not node_path:
        return None

    configured_entry = os.getenv("JIMENG_CLI_ENTRY")
    project_root = Path(__file__).resolve().parent.parent
    candidates = [
        Path(configured_entry) if configured_entry else None,
        project_root / "node_modules" / "jimeng-cli" / "dist" / "cli" / "index.js",
    ]

    wrapper = shutil.which("jimeng.cmd") or shutil.which("jimeng")
    if wrapper:
        wrapper_path = Path(wrapper).resolve()
        if wrapper_path.is_file():
            return [str(wrapper_path)]
        candidates.append(wrapper_path.parent / "node_modules" / "jimeng-cli" / "dist" / "cli" / "index.js")

    for candidate in candidates:
        if candidate and candidate.is_file():
            return [node_path, str(candidate)]
    return None


def official_credentials_file() -> Path:
    data_home = Path(
        os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share")
    ).expanduser()
    return data_home / "dreamina" / "byted_cli_user_token.json"


def cli_public_status() -> dict[str, Any]:
    official_command = resolve_dreamina_command()
    legacy_command = resolve_legacy_cli_command()
    command = official_command or legacy_command
    credentials_file = official_credentials_file()
    try:
        official_credentials_configured = (
            credentials_file.is_file() and credentials_file.stat().st_size > 0
        )
    except OSError:
        official_credentials_configured = False
    token_pool = Path(os.getenv("TOKEN_POOL_FILE", Path.home() / ".jimeng" / "token-pool.json"))
    token_count = 0
    if token_pool.is_file():
        try:
            data = json.loads(token_pool.read_text(encoding="utf-8-sig"))
            tokens = data.get("tokens", []) if isinstance(data, dict) else data
            token_count = len(tokens) if isinstance(tokens, list) else 0
        except (OSError, json.JSONDecodeError):
            token_count = 0

    return {
        "available": bool(command),
        "command": " ".join(command) if command else None,
        "officialCliAvailable": bool(official_command),
        "officialCredentialsConfigured": official_credentials_configured,
        "legacyCliAvailable": bool(legacy_command),
        "tokenPoolConfigured": token_count > 0,
        "tokenCount": token_count,
    }


def parse_json_value(output: str) -> Any:
    decoder = json.JSONDecoder()
    parsed_objects = []
    for index, character in enumerate(output):
        if character not in "{[":
            continue
        try:
            value, end = decoder.raw_decode(output[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, (dict, list)):
            parsed_objects.append((index + end, end, value))

    if not parsed_objects:
        raise JimengCliError("即梦 CLI 未返回可解析的 JSON 结果")
    return max(parsed_objects, key=lambda item: (item[0], item[1]))[2]


def parse_json_output(output: str) -> dict[str, Any]:
    value = parse_json_value(output)
    if not isinstance(value, dict):
        raise JimengCliError("即梦 CLI 未返回 JSON object")
    return value


def cli_error_detail(stdout: str, stderr: str) -> str:
    combined = "\n".join(part.strip() for part in (stdout, stderr) if part.strip())
    try:
        value = parse_json_value(combined)
    except JimengCliError:
        value = None

    if isinstance(value, dict):
        candidates = [
            value.get("data", {}).get("message") if isinstance(value.get("data"), dict) else None,
            value.get("message"),
            value.get("error"),
            value.get("detail"),
        ]
        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()

    meaningful_lines = [
        line.strip()
        for line in combined.splitlines()
        if line.strip() and line.strip() not in {"{", "}", "[", "]"}
    ]
    return meaningful_lines[-1] if meaningful_lines else "未知错误"


def collect_files_recursive(value: Any) -> list[str]:
    files = []
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in {"file", "path", "download_path", "downloaded_path"} and isinstance(nested, str):
                files.append(nested)
            elif key in {"files", "downloaded_files"} and isinstance(nested, list):
                files.extend(str(item) for item in nested if isinstance(item, str))
            else:
                files.extend(collect_files_recursive(nested))
    elif isinstance(value, list):
        for nested in value:
            files.extend(collect_files_recursive(nested))
    return files


def find_first_url(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        for key in ("url", "video_url", "videoUrl"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.startswith(("http://", "https://")):
                return candidate
        for nested in value.values():
            found = find_first_url(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_first_url(nested)
            if found:
                return found
    return None


def collect_files(value: Any) -> list[str]:
    recursive_files = collect_files_recursive(value)
    if recursive_files:
        return recursive_files
    if not isinstance(value, dict):
        return []
    data = value.get("data")
    if isinstance(data, dict) and isinstance(data.get("files"), list):
        return [str(item) for item in data["files"] if isinstance(item, str)]
    if isinstance(value.get("files"), list):
        return [str(item) for item in value["files"] if isinstance(item, str)]
    return []


def has_local_media(files: Iterable[str], output_dir: Path) -> bool:
    for file_name in files:
        file_path = Path(file_name).expanduser()
        if not file_path.is_absolute():
            file_path = output_dir / file_path
        if file_path.is_file() and file_path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}:
            return True
    return False


def find_submit_id(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        for key in ("submit_id", "submitId", "task_id", "taskId"):
            candidate = value.get(key)
            if candidate:
                return str(candidate)
        for nested in value.values():
            found = find_submit_id(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_submit_id(nested)
            if found:
                return found
    return None


def find_generation_status(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        for key in ("gen_status", "status", "task_status"):
            candidate = value.get(key)
            if isinstance(candidate, str):
                return candidate.lower()
            if isinstance(candidate, int):
                return {
                    10: "success",
                    20: "processing",
                    30: "failed",
                    40: "failed",
                    50: "completed",
                }.get(candidate, str(candidate))
        for nested in value.values():
            found = find_generation_status(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_generation_status(nested)
            if found:
                return found
    return None


def find_generation_failure_reason(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        for key in ("fail_reason", "failure_reason", "error_message", "message", "error"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        for nested in value.values():
            found = find_generation_failure_reason(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_generation_failure_reason(nested)
            if found:
                return found
    return None


def _normalized_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _non_negative_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value >= 0:
        return int(value)
    if isinstance(value, str):
        normalized = value.strip().replace(",", "")
        if re.fullmatch(r"\d+(?:\.\d+)?", normalized):
            return int(float(normalized))
    return None


def is_concurrency_limit_message(value: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(value).lower())
    return "exceedconcurrencylimit" in normalized or "ret1310" in normalized


def find_concurrency_limit_detail(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return value.strip() if is_concurrency_limit_message(value) else None
    if isinstance(value, dict):
        code = next(
            (
                nested
                for key, nested in value.items()
                if _normalized_key(key) in {"ret", "code", "errorcode", "errcode"}
            ),
            None,
        )
        try:
            is_code_1310 = int(code) == 1310
        except (TypeError, ValueError):
            is_code_1310 = False
        message = find_generation_failure_reason(value)
        if is_code_1310 or (message and is_concurrency_limit_message(message)):
            return message or f"ret={code}, message=ExceedConcurrencyLimit"
        for nested in value.values():
            detail = find_concurrency_limit_detail(nested)
            if detail:
                return detail
    elif isinstance(value, list):
        for nested in value:
            detail = find_concurrency_limit_detail(nested)
            if detail:
                return detail
    return None


def _find_numeric_field(value: Any, keys: set[str]) -> Optional[int]:
    if isinstance(value, dict):
        for key, nested in value.items():
            if _normalized_key(key) in keys:
                parsed = _non_negative_int(nested)
                if parsed is not None:
                    return parsed
        for nested in value.values():
            found = _find_numeric_field(nested, keys)
            if found is not None:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _find_numeric_field(nested, keys)
            if found is not None:
                return found
    return None


def _collect_text_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        values: list[str] = []
        for nested in value.values():
            values.extend(_collect_text_values(nested))
        return values
    if isinstance(value, list):
        values = []
        for nested in value:
            values.extend(_collect_text_values(nested))
        return values
    return []


def find_official_queue_info(value: Any) -> Optional[JimengCliQueueInfo]:
    tasks_ahead = _find_numeric_field(
        value,
        {
            "queueahead",
            "aheadcount",
            "tasksahead",
            "taskahead",
            "jobsahead",
            "pendingahead",
            "waitcount",
            "waitingcount",
            "queuenum",
        },
    )
    position = _find_numeric_field(
        value,
        {
            "queueposition",
            "positioninqueue",
            "queuerank",
            "waitingposition",
            "queueidx",
            "queueindex",
        },
    )
    total = _find_numeric_field(
        value,
        {
            "queuetotal",
            "totalqueue",
            "queuesize",
            "totalwaiting",
            "waitingtotal",
            "queuelength",
        },
    )
    estimated_wait_seconds = _find_numeric_field(
        value,
        {
            "estimatedwaitseconds",
            "estimatedwaitingseconds",
            "waitseconds",
            "waitingseconds",
            "etaseconds",
            "remainingseconds",
        },
    )

    for text in _collect_text_values(value):
        if tasks_ahead is None:
            matched = re.search(
                r"(?:前方|前面)(?:还有|有)?\s*([\d,]+)\s*(?:个|人|项|条)?(?:任务|队列)?",
                text,
            )
            if matched:
                tasks_ahead = _non_negative_int(matched.group(1))
        if position is None or total is None:
            matched = re.search(r"(?:排队|队列)[^\d]{0,12}([\d,]+)\s*/\s*([\d,]+)", text)
            if matched:
                position = position if position is not None else _non_negative_int(matched.group(1))
                total = total if total is not None else _non_negative_int(matched.group(2))

    if tasks_ahead is None and position is not None:
        tasks_ahead = max(position - 1, 0)
    if position is None and tasks_ahead is not None:
        position = tasks_ahead + 1
    if all(item is None for item in (tasks_ahead, position, total, estimated_wait_seconds)):
        return None
    return JimengCliQueueInfo(
        tasks_ahead=tasks_ahead,
        position=position,
        total=total,
        estimated_wait_seconds=estimated_wait_seconds,
    )


async def notify_task_update(
    value: Any,
    callback: Optional[Callable[[JimengCliTaskUpdate], Any]],
) -> Optional[JimengCliTaskUpdate]:
    submit_id = find_submit_id(value)
    if not submit_id:
        return None
    update = JimengCliTaskUpdate(
        submit_id=submit_id,
        status=find_generation_status(value) or "querying",
        queue_info=find_official_queue_info(value),
    )
    if callback:
        callback_result = callback(update)
        if inspect.isawaitable(callback_result):
            await callback_result
    return update


def file_to_public_url(file_path: Path, public_root: Path, public_url_prefix: str) -> Optional[str]:
    try:
        resolved_file = file_path.resolve()
        resolved_root = public_root.resolve()
        relative_path = resolved_file.relative_to(resolved_root)
    except ValueError:
        return None

    encoded_parts = [quote(part) for part in relative_path.parts]
    return f"{public_url_prefix.rstrip('/')}/{'/'.join(encoded_parts)}"


def normalize_model_version(model: str) -> str:
    normalized = (model or "").strip()
    aliases = {
        "jimeng-video-seedance-2.5": "seedance2.5",
        "jimeng-video-seedance-2.0": "seedance2.0",
        "jimeng-video-seedance-2.0-vip": "seedance2.0_vip",
        "jimeng-video-seedance-2.0-fast": "seedance2.0fast",
        "jimeng-video-seedance-2.0-fast-vip": "seedance2.0fast_vip",
        "jimeng-video-seedance-2.0-mini": "seedance2.0mini",
    }
    return aliases.get(normalized, normalized or "seedance2.0fast")


def legacy_cli_model_id(model: str) -> str:
    normalized = normalize_model_version(model)
    model_id = LEGACY_CLI_MODEL_IDS.get(normalized)
    if not model_id:
        raise JimengCliError(f"当前即梦 CLI 不支持模型：{model or '未指定'}")
    return model_id


def validate_generation_request(model: str, has_references: bool = False) -> None:
    normalized = normalize_model_version(model)
    if normalized not in LEGACY_CLI_MODEL_IDS:
        raise JimengCliError(f"当前平台不支持即梦模型：{model or '未指定'}")
    if has_references and normalized not in REFERENCE_CAPABLE_MODELS:
        raise JimengCliError(
            "当前模型暂不支持参考图生成，请选择平台提供的 Seedance 2.0 或 2.5 模型"
        )


def is_model_capability_cache_miss(message: str) -> bool:
    normalized = (message or "").strip().lower()
    return (
        "region" in normalized
        and (
            "无 token 支持模型" in normalized
            or ("no token" in normalized and "support" in normalized and "model" in normalized)
        )
    )


def friendly_generation_failure_detail(message: str) -> str:
    detail = (message or "").strip() or "未知错误"
    normalized = detail.lower()
    if "4013" in normalized or "疑似存在异常行为" in detail:
        return (
            "即梦官方拒绝了本次生成（错误码 4013）。请管理员先登录即梦官网，"
            "在视频生成页按提示完成“绑定剪映账号”；若已绑定，可能是短时间"
            "连续提交触发风控，请稍后再试"
        )
    return detail


def _bounded_environment_integer(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def reference_image_cache_root() -> Path:
    configured = os.getenv("DREAMINA_REFERENCE_IMAGE_CACHE_DIR")
    root = (
        Path(configured).expanduser()
        if configured
        else Path(tempfile.gettempdir()) / "dreamina-studio-reference-cache"
    )
    root.mkdir(parents=True, exist_ok=True)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root.resolve()


async def prepare_reference_images(
    reference_paths: Iterable[Path],
    staging_dir: Path,
) -> list[Path]:
    """Create smaller private JPEG copies for the official CLI upload phase.

    Dreamina's official CLI uploads all multimodal references during the initial
    submission. Large lossless PNG batches are prone to intermittent per-file
    upload timeouts, so images above the threshold are downscaled and encoded
    as high-quality JPEGs before submission.
    Originals are always retained and used as a safe fallback if conversion
    fails or does not reduce the payload.
    """

    references = [Path(path).resolve() for path in reference_paths]
    if not references:
        return []

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        logger.warning("Reference image optimization skipped because ffmpeg is unavailable.")
        return references

    optimize_above_bytes = _bounded_environment_integer(
        "DREAMINA_REFERENCE_IMAGE_OPTIMIZE_BYTES",
        500_000,
        1,
        100_000_000,
    )
    max_edge = _bounded_environment_integer(
        "DREAMINA_REFERENCE_IMAGE_MAX_EDGE",
        1280,
        720,
        4096,
    )
    staging_dir.mkdir(parents=True, exist_ok=True)
    prepared: list[Path] = []

    for index, source in enumerate(references, start=1):
        try:
            source_size = source.stat().st_size
        except OSError:
            prepared.append(source)
            continue
        if source_size <= optimize_above_bytes:
            prepared.append(source)
            continue

        destination = staging_dir / f"reference-{index:02d}.jpg"
        scale_filter = (
            f"scale='min({max_edge},iw)':'min({max_edge},ih)':"
            "force_original_aspect_ratio=decrease,format=yuvj420p"
        )
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-vf",
            scale_filter,
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(destination),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creation_flags,
        )
        try:
            _stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=45)
        except asyncio.CancelledError:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            destination.unlink(missing_ok=True)
            raise
        except asyncio.TimeoutError:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            destination.unlink(missing_ok=True)
            prepared.append(source)
            logger.warning("Reference image optimization timed out for %s.", source)
            continue

        try:
            destination_size = destination.stat().st_size
        except OSError:
            destination_size = 0
        if process.returncode != 0 or not destination_size or destination_size >= source_size:
            destination.unlink(missing_ok=True)
            prepared.append(source)
            detail = stderr.decode("utf-8", errors="replace").strip().splitlines()
            if process.returncode != 0:
                logger.warning(
                    "Reference image optimization failed for %s: %s",
                    source,
                    detail[-1][:300] if detail else "unknown ffmpeg error",
                )
            continue

        prepared.append(destination.resolve())
        logger.info(
            "Prepared reference image %s for upload (%s -> %s bytes).",
            index,
            source_size,
            destination_size,
        )

    return prepared


def build_process_env(env_overrides: Optional[dict[str, str]] = None) -> dict[str, str]:
    return {**os.environ, **(env_overrides or {}), "NO_COLOR": "1"}


def cli_working_directory() -> Path:
    configured = os.getenv("DREAMINA_CLI_WORKDIR")
    directory = Path(configured).expanduser() if configured else Path.home()
    directory.mkdir(parents=True, exist_ok=True)
    return directory.resolve()


async def run_cli_json(
    command: list[str],
    timeout_seconds: int = 120,
    env_overrides: Optional[dict[str, str]] = None,
) -> Any:
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(cli_working_directory()),
        env=build_process_env(env_overrides),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=creation_flags,
    )

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
            await process.communicate()
        raise
    except asyncio.TimeoutError as exc:
        process.kill()
        await process.communicate()
        raise JimengCliError("即梦 CLI 命令超时") from exc

    stdout_text = stdout.decode("utf-8", errors="replace")
    stderr_text = stderr.decode("utf-8", errors="replace")
    if process.returncode != 0:
        detail = cli_error_detail(stdout_text, stderr_text)
        if is_concurrency_limit_message(detail):
            raise JimengCliConcurrencyLimited(detail)
        raise JimengCliError(f"即梦 CLI 命令失败：{detail[:400]}")

    return parse_json_value(stdout_text)


async def get_account_snapshot(task_limit: int = 10) -> dict[str, Any]:
    command = resolve_dreamina_command()
    status = cli_public_status()
    snapshot: dict[str, Any] = {
        "cli": status,
        "account": None,
        "version": None,
        "tasks": [],
        "summary": {
            "totalTasks": 0,
            "successTasks": 0,
            "failedTasks": 0,
            "recentCreditUsed": 0,
        },
        "error": None,
    }

    if not command:
        snapshot["error"] = "未找到官方 dreamina CLI"
        return snapshot

    try:
        version = await run_cli_json([*command, "version"], timeout_seconds=30)
        account = await run_cli_json([*command, "user_credit"], timeout_seconds=60)
        tasks = await run_cli_json([*command, "list_task", f"--limit={task_limit}"], timeout_seconds=90)
        if not isinstance(tasks, list):
            tasks = []

        snapshot["version"] = version
        snapshot["account"] = account
        normalized_tasks = [task for task in tasks if isinstance(task, dict)]
        snapshot["tasks"] = normalized_tasks
        snapshot["summary"] = {
            "totalTasks": len(normalized_tasks),
            "successTasks": len([task for task in normalized_tasks if task.get("gen_status") == "success"]),
            "failedTasks": len([task for task in normalized_tasks if task.get("gen_status") == "fail"]),
            "recentCreditUsed": sum(
                int(((task.get("commerce_info") or {}).get("credit_count") or 0))
                for task in normalized_tasks
            ),
        }
    except JimengCliError as exc:
        snapshot["error"] = str(exc)

    return snapshot


def result_to_video_url(result: Any, output_dir: Path, public_root: Optional[Path], public_url_prefix: str) -> Optional[str]:
    video_url = find_first_url(result)
    if video_url:
        return video_url
    if not public_root:
        return None

    for file_name in collect_files(result):
        file_path = Path(file_name)
        if not file_path.is_absolute():
            file_path = output_dir / file_path
        if file_path.is_file():
            public_url = file_to_public_url(file_path, public_root, public_url_prefix)
            if public_url:
                return public_url
    return None


async def generate_video_with_dreamina(
    *,
    prompt: str,
    duration: int,
    ratio: str,
    model: str,
    output_dir: Path,
    reference_paths: Iterable[Path],
    public_root: Optional[Path],
    public_url_prefix: str,
    timeout_seconds: int,
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    on_submit: Optional[Callable[[str], Any]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    command = list(command_override) or resolve_dreamina_command()
    if not command:
        raise JimengCliError("未找到官方 dreamina CLI")

    references = [Path(path).resolve() for path in reference_paths]
    missing_references = [str(path) for path in references if not path.is_file()]
    if missing_references:
        raise JimengCliError("参考图片文件不存在，无法提交即梦任务")
    output_dir.mkdir(parents=True, exist_ok=True)
    clipped_duration = str(max(4, min(duration, 15)))
    model_version = normalize_model_version(model)
    reference_cache: Optional[tempfile.TemporaryDirectory] = None

    if references:
        cache_root = reference_image_cache_root()
        reference_cache = tempfile.TemporaryDirectory(prefix="submission-", dir=cache_root)
        try:
            references = await prepare_reference_images(
                references,
                Path(reference_cache.name),
            )
        except Exception:
            reference_cache.cleanup()
            raise

    if references:
        arguments = [
            *command,
            "multimodal2video",
            "--prompt",
            prompt,
            "--duration",
            clipped_duration,
            "--ratio",
            ratio,
            "--video_resolution",
            "720p",
            "--model_version",
            model_version,
            "--poll",
            "0",
        ]
        for reference in references:
            arguments.extend(["--image", str(reference)])
    else:
        arguments = [
            *command,
            "text2video",
            "--prompt",
            prompt,
            "--duration",
            clipped_duration,
            "--ratio",
            ratio,
            "--video_resolution",
            "720p",
            "--model_version",
            model_version,
            "--poll",
            "0",
        ]

    try:
        try:
            result = await run_cli_json(
                arguments,
                timeout_seconds=min(max(timeout_seconds, 30), 120),
                env_overrides=env_overrides,
            )
        except JimengCliError as exc:
            if "命令超时" in str(exc):
                raise JimengCliSubmissionUncertain(
                    "即梦提交响应不确定；为避免重复扣费，已停止自动重试"
                ) from exc
            raise
    finally:
        if reference_cache:
            reference_cache.cleanup()

    concurrency_detail = find_concurrency_limit_detail(result)
    if concurrency_detail:
        raise JimengCliConcurrencyLimited(concurrency_detail)

    submit_id = find_submit_id(result)
    if submit_id and on_submit:
        callback_result = on_submit(submit_id)
        if inspect.isawaitable(callback_result):
            await callback_result
    return await wait_for_dreamina_result(
        command=command,
        initial_result=result,
        output_dir=output_dir,
        public_root=public_root,
        public_url_prefix=public_url_prefix,
        timeout_seconds=timeout_seconds,
        env_overrides=env_overrides,
        on_update=on_update,
    )


async def wait_for_dreamina_result(
    *,
    command: list[str],
    initial_result: Any,
    output_dir: Path,
    public_root: Optional[Path],
    public_url_prefix: str,
    timeout_seconds: int,
    env_overrides: Optional[dict[str, str]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    result = initial_result
    deadline = asyncio.get_running_loop().time() + max(timeout_seconds, 1)
    pending_statuses = {None, "pending", "processing", "querying", "running", "queued", "queueing"}
    success_statuses = {"success", "done", "completed"}
    queried_result = False
    latest_update: Optional[JimengCliTaskUpdate] = None
    while True:
        latest_update = await notify_task_update(result, on_update) or latest_update
        submit_id = find_submit_id(result)
        status = find_generation_status(result)
        video_url = result_to_video_url(result, output_dir, public_root, public_url_prefix)
        files = collect_files(result)
        local_media_ready = has_local_media(files, output_dir)

        if status in {"fail", "failed", "error"}:
            break
        if status in success_statuses and (
            local_media_ready or not submit_id or (queried_result and bool(video_url))
        ):
            break
        if status not in pending_statuses | success_statuses:
            break
        if not submit_id:
            break

        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise JimengCliTaskPending(
                submit_id,
                status,
                latest_update.queue_info if latest_update else None,
            )
        if status in pending_statuses:
            await asyncio.sleep(min(5, remaining))
            remaining = deadline - asyncio.get_running_loop().time()
        query_timeout = max(1, min(60, int(max(remaining, 1))))
        try:
            result = await run_cli_json(
                [
                    *command,
                    "query_result",
                    f"--submit_id={submit_id}",
                    "--download_dir",
                    str(output_dir.resolve()),
                ],
                timeout_seconds=query_timeout,
                env_overrides=env_overrides,
            )
        except JimengCliError as exc:
            raise JimengCliTaskPending(
                submit_id,
                status,
                latest_update.queue_info if latest_update else None,
                detail=str(exc),
            ) from exc
        queried_result = True

    if status in {"fail", "failed", "error"}:
        raise JimengCliGenerationFailed(
            submit_id=submit_id,
            reason=find_generation_failure_reason(result) or "",
            result=result,
        )
    if not video_url:
        raise JimengCliError("即梦 CLI 已结束，但结果中没有视频地址或本地下载文件")

    return JimengCliResult(video_url=video_url, files=files, submit_id=submit_id)


async def resume_dreamina_video(
    *,
    submit_id: str,
    output_dir: Path,
    public_root: Optional[Path],
    public_url_prefix: str = "/api/outputs",
    timeout_seconds: int = 1800,
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    command = list(command_override) or resolve_dreamina_command()
    if not command:
        raise JimengCliTaskPending(submit_id, "cli_unavailable")
    # The official CLI treats a directory it creates itself as temporary and
    # may remove the downloaded media when the process exits. Keep the target
    # directory persistent by creating it before invoking query_result.
    output_dir.mkdir(parents=True, exist_ok=True)
    return await wait_for_dreamina_result(
        command=command,
        initial_result={"submit_id": submit_id, "gen_status": "querying"},
        output_dir=output_dir,
        public_root=public_root,
        public_url_prefix=public_url_prefix,
        timeout_seconds=timeout_seconds,
        env_overrides=env_overrides,
        on_update=on_update,
    )


async def generate_video(
    *,
    prompt: str,
    duration: int,
    ratio: str,
    model: str,
    region: str,
    output_dir: Path,
    reference_paths: Iterable[Path] = (),
    public_root: Optional[Path] = None,
    public_url_prefix: str = "/api/outputs",
    timeout_seconds: int = 1800,
    cli_backend: str = "auto",
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    on_submit: Optional[Callable[[str], Any]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    reference_paths = tuple(reference_paths)
    validate_generation_request(model, bool(reference_paths))
    selected_backend = (cli_backend or "auto").strip().lower()
    configured_command = list(command_override)
    use_dreamina = selected_backend == "dreamina" or (
        selected_backend == "auto" and (configured_command or resolve_dreamina_command())
    )
    if use_dreamina:
        return await generate_video_with_dreamina(
            prompt=prompt,
            duration=duration,
            ratio=ratio,
            model=model,
            output_dir=output_dir,
            reference_paths=reference_paths,
            public_root=public_root,
            public_url_prefix=public_url_prefix,
            timeout_seconds=timeout_seconds,
            command_override=configured_command,
            env_overrides=env_overrides,
            on_submit=on_submit,
            on_update=on_update,
        )

    if selected_backend not in {"auto", "legacy"}:
        raise JimengCliError(f"Unsupported Dreamina CLI backend: {selected_backend}")
    command = configured_command or resolve_legacy_cli_command()
    if not command:
        raise JimengCliError("未找到内置即梦 CLI，请先安装项目依赖")

    references = [Path(path).resolve() for path in reference_paths]
    missing_references = [str(path) for path in references if not path.is_file()]
    if missing_references:
        raise JimengCliError("参考图片文件不存在，无法提交即梦任务")

    validate_generation_request(model, bool(references))
    mode = "omni_reference" if references else "text_to_video"
    output_dir.mkdir(parents=True, exist_ok=True)
    cache_root = reference_image_cache_root()
    with tempfile.TemporaryDirectory(prefix="submission-", dir=cache_root) as cache_name:
        if references:
            references = await prepare_reference_images(references, Path(cache_name))

        arguments = [
            *command,
            "video",
            "generate",
            "--mode",
            mode,
            "--model",
            legacy_cli_model_id(model),
            "--region",
            region,
            "--prompt",
            prompt,
            "--ratio",
            ratio,
            "--resolution",
            "720p",
            "--duration",
            str(max(4, min(duration, 15))),
            "--wait",
            "--json",
            "--output-dir",
            str(output_dir.resolve()),
        ]
        for reference in references:
            arguments.extend(["--image-file", str(reference)])

        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        refreshed_model_cache = False
        while True:
            process = await asyncio.create_subprocess_exec(
                *arguments,
                cwd=str(cli_working_directory()),
                env=build_process_env(env_overrides),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creation_flags,
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout_seconds,
                )
            except asyncio.CancelledError:
                if process.returncode is None:
                    process.kill()
                    await process.communicate()
                raise
            except asyncio.TimeoutError as exc:
                process.kill()
                await process.communicate()
                raise JimengCliError("即梦 CLI 生成超时") from exc

            stdout_text = stdout.decode("utf-8", errors="replace")
            stderr_text = stderr.decode("utf-8", errors="replace")
            if process.returncode == 0:
                break

            detail = cli_error_detail(stdout_text, stderr_text)
            if is_concurrency_limit_message(detail):
                raise JimengCliConcurrencyLimited(detail)
            if not refreshed_model_cache and is_model_capability_cache_miss(detail):
                refreshed_model_cache = True
                try:
                    await run_cli_json(
                        [*command, "models", "refresh", "--json"],
                        timeout_seconds=min(max(timeout_seconds, 30), 90),
                        env_overrides=env_overrides,
                    )
                except JimengCliError as exc:
                    raise JimengCliError(
                        f"即梦账号模型能力刷新失败，请稍后重试：{str(exc)[:300]}"
                    ) from exc
                continue
            friendly_detail = friendly_generation_failure_detail(detail)
            raise JimengCliError(f"即梦 CLI 生成失败：{friendly_detail[:400]}")

        result = parse_json_output(stdout_text)
        submit_id = find_submit_id(result)
        if submit_id and on_submit:
            callback_result = on_submit(submit_id)
            if inspect.isawaitable(callback_result):
                await callback_result
        concurrency_detail = find_concurrency_limit_detail(result)
        if concurrency_detail:
            raise JimengCliConcurrencyLimited(concurrency_detail)
        files = collect_files(result)
        video_url = find_first_url(result)
        if not video_url and public_root:
            for file_name in files:
                file_path = Path(file_name)
                if not file_path.is_absolute():
                    file_path = output_dir / file_path
                if file_path.is_file():
                    video_url = file_to_public_url(file_path, public_root, public_url_prefix)
                    if video_url:
                        break

        if not video_url:
            raise JimengCliError("即梦 CLI 已结束，但结果中没有视频地址")
        return JimengCliResult(video_url=video_url, files=files, submit_id=submit_id)

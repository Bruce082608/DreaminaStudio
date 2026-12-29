"""Strict decoding for paid replies and framing for CLI output."""
import json
import re
from typing import Any, Optional


def generation_receipt(value: Any) -> Optional[str]:
    """Return the one official task ID, or None for a reply without ID fields."""
    receipt = None
    stack = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            for key in ("submit_id", "submitId", "task_id", "taskId"):
                if key not in node:
                    continue
                raw = node[key]
                candidate = str(raw).strip() if type(raw) in (str, int) else ""
                if (
                    not candidate or not candidate.isprintable() or "\ufffd" in candidate
                    or (receipt is not None and candidate != receipt)
                ):
                    raise ValueError("Invalid or conflicting CLI task IDs")
                receipt = candidate
            stack.extend(node.values())
    return receipt


def _unique_fields(pairs: list) -> dict:
    # Even a duplicate parent key can silently overwrite an earlier receipt.
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate CLI JSON key")
    return obj


def _invalid_number(token: str) -> None:
    raise ValueError("Non-JSON numeric literal")


def decode_task_json(body: bytes) -> Any:
    """Decode one HTTP body with the same field checks, without CLI log framing."""
    return json.loads(body, object_pairs_hook=_unique_fields, parse_constant=_invalid_number)


# Common CLI log decorations such as ANSI colors, [INFO] and [1/3] can
# precede a reply. A broken JSON array containing an object is never a label.
_MARKER = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]|[{}\[\]]|"(?:submit_id|submitId|task_id|taskId|threadId|runId)"\s*:')
_LOG_LABEL = re.compile(r'\[[^{}\[\]"\r\n]*\]')
_DECODER = json.JSONDecoder(object_pairs_hook=_unique_fields, parse_constant=_invalid_number)


def generation_objects(output: str) -> list:
    """Decode complete top-level objects/arrays interleaved with CLI log text.

    Never restart the decoder inside an incomplete object. A nested task ID
    or result in a truncated reply cannot identify the submitted task.
    """
    objects = []
    position = 0
    while marker := _MARKER.search(output, position):
        if marker.group().startswith("\x1b"):
            position = marker.end()
            continue
        if marker.group().startswith('"'):
            raise ValueError("CLI task ID outside a JSON object")
        try:
            value, position = _DECODER.raw_decode(output, marker.start())
        except (ValueError, RecursionError):
            label = _LOG_LABEL.match(output, marker.start())
            if not label:
                raise ValueError("Incomplete or invalid CLI JSON") from None
            position = label.end()
            continue
        objects.append(value)
    generation_receipt(objects)
    return objects

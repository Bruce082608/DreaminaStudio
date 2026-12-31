"""Keep the director's upstream identity out of user-visible chat data."""

import re
from typing import Any, AsyncIterator, Sequence

from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.ui.vercel_ai import VercelAIAdapter
from pydantic_ai.ui.vercel_ai.response_types import BaseChunk, ErrorChunk

try:
    from .settings_service import effective_studio_agent_config
    from .studio_gateway import load_settings as gateway_settings
except ImportError:  # pragma: no cover - flat layout fallback
    from settings_service import effective_studio_agent_config
    from studio_gateway import load_settings as gateway_settings


_DELTA_CHUNKS = {
    "text-delta": ("id", "delta"),
    "reasoning-delta": ("id", "delta"),
    "tool-input-delta": ("tool_call_id", "input_text_delta"),
}
_END_CHUNKS = {
    "text-end": ("text-delta", "id"),
    "reasoning-end": ("reasoning-delta", "id"),
    "tool-input-available": ("tool-input-delta", "tool_call_id"),
    "tool-input-error": ("tool-input-delta", "tool_call_id"),
}


class DirectorIdentity:
    def __init__(self, history: Sequence[ModelMessage]) -> None:
        names = {"DeepSeek", "Sub2API", "ai.lcodex.cc", effective_studio_agent_config().model, gateway_settings().model}
        names.update(message.model_name for message in history if isinstance(message, ModelResponse) and message.model_name)
        names.discard("")
        # Prefer a complete model ID when its vendor is also in the list.
        variants = sorted(
            {alias.lower() for name in names for alias in (name, name.replace("-", " "), name.replace("-", "_"))},
            key=len, reverse=True,
        )
        self._pattern = re.compile("|".join(map(re.escape, variants)), re.IGNORECASE)
        self._prefixes = {name[:end] for name in variants for end in range(1, len(name))}
        self._longest = len(variants[0])

    def public_text(self, text: str) -> str:
        return self._pattern.sub("AI 导演", text)

    def public_payload(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.public_text(value)
        if isinstance(value, list):
            return [self.public_payload(item) for item in value]
        if isinstance(value, dict):
            return {
                key: self.public_payload(item) for key, item in value.items()
                if key not in {"providerMetadata", "callProviderMetadata", "provider_metadata", "call_provider_metadata"}
            }
        return value

    def split_delta(self, text: str) -> tuple[str, str]:
        # Wait on a trailing name fragment until the next chunk disambiguates it.
        suffix = text[-self._longest:].lower()
        for length in range(min(len(suffix), self._longest - 1), 0, -1):
            if suffix[-length:] in self._prefixes:
                end = len(text) - length
                for match in self._pattern.finditer(text):
                    if match.start() < end < match.end():
                        end = match.end()
                        break
                return self.public_text(text[:end]), text[end:]
        return self.public_text(text), ""

    async def stream(self, events: AsyncIterator[BaseChunk]) -> AsyncIterator[BaseChunk]:
        pending: dict[tuple[str, str], tuple[BaseChunk, str, str]] = {}
        async for event in events:
            if event.type in _DELTA_CHUNKS:
                id_field, text_field = _DELTA_CHUNKS[event.type]
                key = (event.type, getattr(event, id_field))
                previous = pending.pop(key, None)
                chunk, remainder = self.split_delta((previous[2] if previous else "") + getattr(event, text_field))
                if remainder:
                    pending[key] = (event, text_field, remainder)
                if chunk:
                    yield event.model_copy(update={text_field: chunk, "provider_metadata": None})
                continue
            if event.type in _END_CHUNKS:
                delta_type, id_field = _END_CHUNKS[event.type]
                key = (delta_type, getattr(event, id_field))
                if item := pending.pop(key, None):
                    delta, field, remainder = item
                    yield delta.model_copy(update={field: self.public_text(remainder), "provider_metadata": None})
            if isinstance(event, ErrorChunk):
                yield ErrorChunk(error_text="AI 导演回复失败，请稍后重试")
                continue
            updates = {
                field: self.public_payload(getattr(event, field))
                for field in ("input", "output", "error_text", "message_metadata")
                if hasattr(event, field)
            }
            if hasattr(event, "provider_metadata"):
                updates["provider_metadata"] = None
            yield event.model_copy(update=updates) if updates else event


def public_messages(history: list[ModelMessage], *, sdk_version: int) -> list[dict]:
    identity = DirectorIdentity(history)
    messages = VercelAIAdapter.dump_messages(history, sdk_version=sdk_version)
    result = []
    for message in messages:
        payload = message.model_dump(mode="json", by_alias=True)
        result.append(identity.public_payload(payload) if message.role == "assistant" else payload)
    return result

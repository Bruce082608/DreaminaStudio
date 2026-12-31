"""Shared, conservative context estimates for director requests and the composer."""

import math
from functools import lru_cache

import tiktoken

try:
    from . import process_memory
except ImportError:  # pragma: no cover - flat layout fallback
    import process_memory

# DeepSeek's 1M window includes input, reasoning and the final response.
CONTEXT_WINDOW_TOKENS = 1_048_576
OUTPUT_RESERVE_TOKENS = 131_072
# The gateway catalog does not publish model limits. The larger budget applies
# to the specific route that completed a 1,020,093-token input recall test.
GATEWAY_DEFAULT_WINDOW_TOKENS = 131_072
GATEWAY_VERIFIED_WINDOW_TOKENS = 1_020_000
GATEWAY_OUTPUT_TOKENS = 32_768
REQUEST_RESERVE_TOKENS = 32_768
MAX_CONTEXT_TOKENS = CONTEXT_WINDOW_TOKENS - OUTPUT_RESERVE_TOKENS - REQUEST_RESERVE_TOKENS
IMAGE_RESERVE_TOKENS = 2_048
USER_REASONING_LEVELS = ("low", "high", "max")
DEFAULT_USER_REASONING = "high"

# The local estimate counts Chinese at roughly twice DeepSeek's own rate, so it
# is scaled by what DeepSeek reported for the conversation's recent requests.
CALIBRATION_SAMPLES = 6
# Headroom for content that tokenizes differently from the sampled requests.
CALIBRATION_MARGIN = 1.1
# Bounds keep one odd usage report from shrinking or inflating the budget check.
MIN_CALIBRATION_SCALE = 0.3
MAX_CALIBRATION_SCALE = 1.5


@lru_cache(maxsize=1)
def _encoding():
    try:
        # An estimate, not DeepSeek's tokenizer. Offline installs safely fall
        # back to a UTF-8 byte bound if the tiktoken vocabulary is unavailable.
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def estimator_id() -> str:
    """Which local estimate is in use; calibration samples only pair within one."""
    return "cl100k_base" if _encoding() is not None else "utf8_bytes"


@lru_cache(maxsize=64)
def estimate_text_tokens(text: str) -> int:
    if not text:
        return 0
    _touch_encoding()
    encoding = _encoding()
    if encoding is None:
        return len(text.encode("utf-8"))
    # Leave room for differences between the two model tokenizers.
    return math.ceil(len(encoding.encode(text, disallowed_special=())) * 1.15)


def _release_encoding() -> None:
    """Drop the vocabulary (~32 MB); the next estimate reloads it in a fraction of a second."""
    _encoding.cache_clear()
    estimate_text_tokens.cache_clear()
    tiktoken.registry.ENCODINGS.pop("cl100k_base", None)


_touch_encoding = process_memory.release_when_idle(_release_encoding)

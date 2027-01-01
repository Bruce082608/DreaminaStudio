"""Chat receipts and optimistic concurrency for director tools."""

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field


# Clients keep one random key while they resend an interrupted message. Older
# SDKs send a fixed placeholder such as "m-user", which identifies nothing.
_MESSAGE_KEY = re.compile(r"(?:[\w-]*-)?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|agent-\d{13}-[a-z0-9]{6,}", re.I)


@dataclass(frozen=True)
class DirectorTurn:
    """Session identity for writes. Each retry gets an independent tracking id."""

    request_id: str = field(default_factory=lambda: secrets.token_hex(16))
    conversation_id: str = ""
    conversation_created_at: float | None = None
    execution_mode: str = "confirm"
    # Which message this is (stable across reconnects) and which connection is
    # answering it. One connection may place any number of orders.
    message_digest: str = ""
    attempt_id: str = field(default_factory=lambda: secrets.token_hex(16))

    @classmethod
    def from_chat(cls, message_id: str, text: str, reference_ids: list[str]) -> "DirectorTurn":
        if not _MESSAGE_KEY.fullmatch(message_id or ""):
            return cls()
        identity = json.dumps([message_id.lower(), text.strip().replace("\r\n", "\n"), reference_ids], ensure_ascii=False)
        return cls(message_digest=hashlib.sha256(identity.encode()).hexdigest())


class DirectorConflict(Exception):
    """The user's conversation or authorization changed before commit."""


class DirectorReplay(DirectorConflict):
    """Another connection already placed the orders of this same message."""

    def __init__(self) -> None:
        super().__init__("这条消息已经提交过，未重复下单。请核对原方案。")

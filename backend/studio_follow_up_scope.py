"""Resolve a paid conversion from the current human message and stored work only."""
import json
import re

if __package__:
    from . import studio_actions
    from .dreamina_capabilities import NOVEL_DRAFT_FINAL_MODELS
else:  # pragma: no cover - flat backend layout
    import studio_actions
    from dreamina_capabilities import NOVEL_DRAFT_FINAL_MODELS


_RUN = re.compile(r"(?<![a-zA-Z0-9_-])agent-[a-zA-Z0-9_-]+", re.I)
_LATEST = re.compile(r"最新|最近|刚才|刚刚|上一[条支个部]|最后一[条支个部]")
_SIZE = re.compile(r"(?<![.\d])(\d+)\s*([pk])(?![a-z\d])", re.I)
_MODE = re.compile(
    r"(?:快速|标准|影院)(?=版|模式|档|超分|[\s,，。!！;；]|$)|电影版|(?<![a-z])(?:fast|standard|cinema)(?![a-z])", re.I,
)
_MODES = {"快速": "fast", "标准": "standard", "影院": "cinema", "电影版": "cinema"}
_NEGATIVE = re.compile(r"(?:不要|不用|不选|别|禁止|取消|排除|不是|非)[^，。；,;]{0,10}$")


def _matches_quote(text, kind, quote, original_size):
    """Use the normalized, unquoted user text. Never infer a pricier mode."""
    sizes = set()
    for match in _SIZE.finditer(text):
        if _NEGATIVE.search(text[:match.start()]):
            return False
        value = match[1] + match[2].lower()
        value = {"1440p": "2k", "2160p": "4k"}.get(value, value)
        if value == original_size and re.match(r"\s*的?(?:原片|视频|样片|原视频)", text[match.end():]):
            continue
        sizes.add(value)
    modes = set()
    for match in _MODE.finditer(text):
        if _NEGATIVE.search(text[:match.start()]):
            return False
        modes.add(_MODES.get(match[0], match[0].lower()))
    if kind == "finalize":
        return not modes and (not sizes or sizes == {quote["resolution"]})
    return sizes == {quote["resolution"]} and (modes or {"fast"}) == {quote["mode"]}


def _matches_source(store, *, user_id, conversation_id, run_id, kind, text, ids, requested_at):
    if not user_id or not conversation_id or not requested_at or (ids and ids != {run_id}):
        return False
    latest = bool(_LATEST.search(text))
    with store.connection() as connection:
        row = connection.execute(
            """SELECT idempotency_key FROM agent_runs
               WHERE id = ? AND user_id = ? AND status = 'completed'
                 AND created_at <= ? AND updated_at <= ?
                 AND EXISTS (SELECT 1 FROM studio_agent_conversations
                             WHERE id = ? AND user_id = ? AND execution_mode = 'auto')""",
            (run_id, user_id, requested_at, requested_at, conversation_id, user_id),
        ).fetchone()
        if not row:
            return False
        if ids and not latest:
            return True  # Explicitly named by its owner, even in a different conversation.

        # Do not skip a failed or unfinished latest submission, or substitute a
        # newer video created while the model was responding to this message.
        samples = "样片" in text or (kind == "finalize" and not latest)
        candidates = connection.execute(
            """SELECT id FROM agent_runs
               WHERE user_id = ? AND created_at <= ?
                 AND coalesce(json_extract(payload, '$.mediaType'), 'video') = 'video'
                 AND (? = 0 OR json_extract(payload, '$.jimengModel') IN (SELECT value FROM json_each(?)))
               ORDER BY created_at DESC, id DESC LIMIT 2""",
            (user_id, requested_at, int(samples), json.dumps(list(NOVEL_DRAFT_FINAL_MODELS))),
        ).fetchall()
    if not candidates or (latest and candidates[0]["id"] != run_id):
        return False
    # A model-supplied plan or take from a different chat is never the
    # implicit "this video". Only the current plan's selected video qualifies.
    plan_source = (row["idempotency_key"] or "").startswith(("studio-plan:", "studio-single:", "studio-take:"))
    if plan_source or not latest:
        plans = store.list_studio_actions(
            user_id=user_id, conversation_id=conversation_id, kind=studio_actions.KIND_PLAN, newest_first=True, limit=1,
        )
        if plans:
            current = plans[0]
            videos = studio_actions._video_shots(current["payload"])
            return (
                current["updatedAt"] <= requested_at and current["status"] in {"running", "partial", "completed"}
                and len(videos) == 1 and not videos[0].get("reselectTake")
                and studio_actions._selected_run_id(videos[0]) == run_id
            )
    return not plan_source and candidates[0]["id"] == run_id and (latest or len(candidates) == 1)


def conversion_confirmation(store, *, user_id, conversation_id, source, text, kind, quote, requested_at):
    ids = set(_RUN.findall(text))
    excluded = any(
        _NEGATIVE.search(text[:match.start()]) for pattern in (_RUN, _LATEST) for match in pattern.finditer(text)
    )
    text = _RUN.sub("", text)
    if not excluded and _matches_quote(text, kind, quote, source.resolution) and _matches_source(
        store, user_id=user_id, conversation_id=conversation_id, run_id=source.id, kind=kind,
        text=text, ids=ids, requested_at=requested_at,
    ):
        return None
    if kind == "finalize":
        return "仅报价，尚未扣费。请确认原样片和正片规格，例如「请把最新样片转正片」。也可直接指定任务编号。"
    return "仅报价，尚未扣费。请确认原视频、目标分辨率和版本，例如「请把最新视频超分到1080p，快速版」。也可直接指定任务编号。"

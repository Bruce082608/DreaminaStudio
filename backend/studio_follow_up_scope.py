"""Resolve a paid conversion from the current human message and stored work only."""
import json
import re
import time
from dataclasses import dataclass
from typing import Optional

if __package__:
    from . import studio_actions
    from .dreamina_capabilities import NOVEL_DRAFT_FINAL_MODELS
    from .studio_intent import DirectorIntent
else:  # pragma: no cover - flat backend layout
    import studio_actions
    from dreamina_capabilities import NOVEL_DRAFT_FINAL_MODELS
    from studio_intent import DirectorIntent


_RUN = re.compile(r"(?<![a-zA-Z0-9_-])agent-[a-zA-Z0-9_-]+", re.I)
_TASK = re.compile(r"(?<![a-zA-Z0-9_-])(?:agent|act)-[a-zA-Z0-9_-]+", re.I)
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


@dataclass(frozen=True)
class ConversionScope:
    """One eligible source for this request, independent of subsequent history changes."""

    kind: str
    run_id: str
    created_at: float
    updated_at: float
    check_plan: bool
    plan_revision: Optional[tuple[str, float]]


_CURRENT_PLAN = """ FROM studio_agent_actions
                    WHERE user_id = ? AND conversation_id = ? AND kind = ?
                    ORDER BY created_at DESC, id DESC LIMIT 1"""


def matches_stop_target(text: str, target: str) -> bool:
    """A named stop cannot be widened to a whole conversation by the model."""
    named = set(_TASK.findall(text))
    return not named or named == {target.strip()}


def capture_task_target(store, user_id, conversation_id, text):
    """Freeze the plan or workspace video *before* history, tools or deletion can change the choice."""
    ids = set(_TASK.findall(text))
    selection = DirectorIntent.from_message(text, has_images=False).requested_selection()
    if selection:
        # A video ID in an adoption instruction is a candidate in the plan,
        # not a separate workspace task that can replace the plan as target.
        ids.discard(selection[2])
    if len(ids) > 1:
        return None
    named = next(iter(ids), "")
    latest = bool(_LATEST.search(_TASK.sub("", text)))
    with store.transaction(immediate=False) as db:
        if named and not latest:
            if named.startswith("act-"):
                row = db.execute(
                    """SELECT id, updated_at FROM studio_agent_actions
                       WHERE id=? AND user_id=? AND conversation_id=? AND kind=?""",
                    (named, user_id, conversation_id, studio_actions.KIND_PLAN),
                ).fetchone()
            else:
                row = db.execute(
                    "SELECT id, updated_at, retry_revision FROM agent_runs WHERE id=? AND user_id=?", (named, user_id),
                ).fetchone()
            return tuple(row) if row else None

        # A director chat with plans cannot implicitly enable a retry on
        # an unrelated workspace job chosen by the model.
        choices = db.execute(
            """SELECT id, updated_at FROM studio_agent_actions
               WHERE user_id=? AND conversation_id=? AND kind=?
                 AND status NOT IN (?, ?, ?)
               ORDER BY created_at DESC, id DESC LIMIT 2""",
            (user_id, conversation_id, studio_actions.KIND_PLAN, studio_actions.STATUS_SUPERSEDED,
             studio_actions.STATUS_DISMISSED, studio_actions.STATUS_FAILED),
        ).fetchall()
        if not choices:
            if selection or db.execute(
                "SELECT 1 FROM studio_agent_actions WHERE user_id=? AND conversation_id=? AND kind=? LIMIT 1",
                (user_id, conversation_id, studio_actions.KIND_PLAN),
            ).fetchone():
                return None
            choices = db.execute(
                """SELECT id, updated_at, retry_revision FROM agent_runs
                   WHERE user_id=? AND coalesce(json_extract(payload, '$.mediaType'), 'video')='video'
                   ORDER BY created_at DESC, id DESC LIMIT 2""", (user_id,),
            ).fetchall()
    if not choices or (len(choices) > 1 and not latest) or (named and named != choices[0]["id"]):
        return None
    return tuple(choices[0])


def _select_source(connection, user_id, conversation_id, kind, text, ids, requested_at):
    latest = bool(_LATEST.search(text))
    if ids and not latest:
        # An owner can explicitly name an older source from a different chat.
        return next(iter(ids)), False, None

    # Only the relevant category and at most two ids (one or ambiguous).
    # Include failed and unfinished runs. Never skip to the last successful one.
    samples = "样片" in text or (kind == "finalize" and not latest)
    candidates = connection.execute(
        """SELECT id, idempotency_key FROM agent_runs
           WHERE user_id = ? AND created_at <= ?
             AND coalesce(json_extract(payload, '$.mediaType'), 'video') = 'video'
             AND (? = 0 OR json_extract(payload, '$.jimengModel') IN (SELECT value FROM json_each(?)))
           ORDER BY created_at DESC, id DESC LIMIT 2""",
        (user_id, requested_at, int(samples), json.dumps(list(NOVEL_DRAFT_FINAL_MODELS))),
    ).fetchall()
    if not candidates or (ids and candidates[0]["id"] not in ids):
        return None
    run_id = candidates[0]["id"]
    from_plan = (candidates[0]["idempotency_key"] or "").startswith(("studio-plan:", "studio-single:", "studio-take:"))
    if latest and not from_plan:
        return run_id, False, None

    # An implicit "this video" must match the current plan's single selected
    # take. With no plan, require a sole non-director video in this workspace.
    plan = connection.execute(
        "SELECT id, updated_at, status, payload" + _CURRENT_PLAN,
        (user_id, conversation_id, studio_actions.KIND_PLAN),
    ).fetchone()
    if not plan:
        return (run_id, True, None) if not from_plan and len(candidates) == 1 else None
    if plan["updated_at"] > requested_at or plan["status"] not in {"running", "partial", "completed"}:
        return None
    shots = studio_actions._video_shots(json.loads(plan["payload"]))
    if len(shots) != 1 or shots[0].get("reselectTake"):
        return None
    selected = studio_actions._selected_run_id(shots[0])
    if not selected or (latest and selected != run_id):
        return None
    return selected, True, (plan["id"], plan["updated_at"])


def capture_scope(store, user_id, conversation_id, user_text):
    # Resolve before loading history or waiting on the model. A deletion can
    # otherwise turn yesterday's video into "latest" or make two choices one.
    intent = DirectorIntent.from_message(user_text, has_images=False)
    kinds = [kind for kind in ("upscale", "finalize") if intent.permits_conversion(kind)]
    ids = set(_RUN.findall(intent.text))
    if len(kinds) != 1 or len(ids) > 1 or any(
        _NEGATIVE.search(intent.text[:m.start()]) for pattern in (_RUN, _LATEST) for m in pattern.finditer(intent.text)
    ):
        return None
    kind = kinds[0]
    with store.transaction(immediate=False) as connection:
        requested_at = time.time()
        selection = _select_source(
            connection, user_id, conversation_id, kind, _RUN.sub("", intent.text), ids, requested_at,
        )
        if not selection:
            return None
        run_id, check_plan, revision = selection
        row = connection.execute(
            """SELECT created_at, updated_at FROM agent_runs
               WHERE id = ? AND user_id = ? AND status = 'completed'
                 AND created_at <= ? AND updated_at <= ?""",
            (run_id, user_id, requested_at, requested_at),
        ).fetchone()
        if not row:
            return None
        return ConversionScope(kind, run_id, row["created_at"], row["updated_at"], check_plan, revision)


def matches_scope(connection, scope, user_id, conversation_id, run_id, kind):
    if not scope or scope.run_id != run_id or scope.kind != kind:
        return False
    if not connection.execute(
        """SELECT 1 FROM agent_runs
           WHERE id = ? AND user_id = ? AND status = 'completed' AND created_at = ? AND updated_at = ?
             AND EXISTS (SELECT 1 FROM studio_agent_conversations
                         WHERE id = ? AND user_id = ? AND execution_mode = 'auto')""",
        (run_id, user_id, scope.created_at, scope.updated_at, conversation_id, user_id),
    ).fetchone():
        return False
    if scope.check_plan:
        current = connection.execute(
            "SELECT id, updated_at" + _CURRENT_PLAN, (user_id, conversation_id, studio_actions.KIND_PLAN),
        ).fetchone()
        if (tuple(current) if current else None) != scope.plan_revision:
            return False
    return True


def conversion_confirmation(store, *, user_id, conversation_id, source, text, kind, quote, scope):
    if _matches_quote(_RUN.sub("", text), kind, quote, source.resolution):
        with store.connection() as connection:
            if matches_scope(connection, scope, user_id, conversation_id, source.id, kind):
                return None
    if kind == "finalize":
        return "仅报价，尚未扣费。请确认原样片和正片规格，例如「请把最新样片转正片」。也可直接指定任务编号。"
    return "仅报价，尚未扣费。请确认原视频、目标分辨率和版本，例如「请把最新视频超分到1080p，快速版」。也可直接指定任务编号。"

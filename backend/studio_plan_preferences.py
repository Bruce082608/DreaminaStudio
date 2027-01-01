"""Use account preferences only to fill omitted video parameters."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

try:
    from .dreamina_capabilities import TASK_TYPE_LABELS, task_media_kind, task_models, task_ratios
    from .studio_actions import PlanShotInput
except ImportError:  # flat deployment
    from dreamina_capabilities import TASK_TYPE_LABELS, task_media_kind, task_models, task_ratios
    from studio_actions import PlanShotInput


# Accept legacy tool payloads without treating quoted text as authorization.
class PresetOverride(BaseModel):
    field: Literal["taskType", "model", "ratio", "resolution", "duration"]
    user_quote: str = Field(min_length=1, max_length=200, description="用户明确要求覆盖该项预设的原话")
    shot_number: Optional[int] = Field(default=None, ge=1, description="仅更改某镜时填序号")


class TotalDuration(BaseModel):
    seconds: float = Field(gt=0, allow_inf_nan=False)
    user_quote: str = Field(min_length=1, max_length=200, description="用户明确要求精确整片时长的原话")


def fill_defaults(shots: List[PlanShotInput], defaults: Dict[str, Any]) -> List[PlanShotInput]:
    prepared = []
    for shot in shots:
        kind = shot.task_type
        if kind not in TASK_TYPE_LABELS or task_media_kind(kind) != "video":
            prepared.append(shot)
            continue
        changes = {}
        if not shot.model.strip() and defaults.get("model") in task_models(kind):
            changes["model"] = defaults["model"]
        if not shot.ratio.strip() and defaults.get("ratio") and (kind == "frames2video" or task_ratios(kind)):
            changes["ratio"] = defaults["ratio"]
        if not shot.resolution.strip() and defaults.get("resolution"):
            changes["resolution"] = defaults["resolution"]
        if shot.duration is None and defaults.get("duration") and kind != "multiframe2video":
            changes["duration"] = defaults["duration"]
        prepared.append(shot.model_copy(update=changes))
    return prepared

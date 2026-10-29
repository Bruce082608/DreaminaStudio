"""Durable, site-wide model listing controls, independent of pricing."""
import time
from typing import Dict, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, StrictBool

try:
    from .app_config import get_state_store
    from .dreamina_capabilities import TEXT2IMAGE_RESOLUTIONS, TEXT2VIDEO_MODELS
except ImportError:  # pragma: no cover - flat layout fallback
    from app_config import get_state_store
    from dreamina_capabilities import TEXT2IMAGE_RESOLUTIONS, TEXT2VIDEO_MODELS

MODEL_AVAILABILITY_KEY = "model-availability-v1"
MODEL_IDS = tuple(TEXT2VIDEO_MODELS) + tuple(TEXT2IMAGE_RESOLUTIONS) + (
    "multiframe2video", "image_upscale",
)


class ModelAvailability(BaseModel):
    enabled: Dict[str, StrictBool] = Field(default_factory=lambda: dict.fromkeys(MODEL_IDS, True))
    updatedAt: Optional[float] = None


class ModelAvailabilityUpdate(BaseModel):
    enabled: StrictBool


def _parse_availability(stored) -> ModelAvailability:
    settings = ModelAvailability(**(stored or {}))
    settings.enabled = {model: settings.enabled.get(model, True) for model in MODEL_IDS}
    return settings


def load_model_availability() -> ModelAvailability:
    return _parse_availability(get_state_store().get_metadata(MODEL_AVAILABILITY_KEY))


def set_model_availability(model: str, enabled: bool) -> ModelAvailability:
    if model not in MODEL_IDS:
        raise HTTPException(status_code=404, detail="模型不存在")
    store = get_state_store()
    # Read and modify inside one SQLite transaction so simultaneous switches
    # (including switches from different administrators) cannot lose updates.
    with store.transaction() as connection:
        settings = _parse_availability(store.get_metadata(MODEL_AVAILABILITY_KEY, connection=connection))
        settings.enabled[model] = enabled
        settings.updatedAt = time.time()
        store.set_metadata(MODEL_AVAILABILITY_KEY, jsonable_encoder(settings), connection=connection)
    return settings


def generation_is_available(task_type: str, model: str, settings=None) -> bool:
    key = task_type if task_type in {"multiframe2video", "image_upscale"} else model
    return (settings or load_model_availability()).enabled.get(key, True)


def assert_model_available(task_type: str, model: str) -> None:
    if not generation_is_available(task_type, model):
        raise HTTPException(status_code=409, detail="该模型已下架，请选择其他已上架模型后再提交")

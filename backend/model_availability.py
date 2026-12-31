"""Durable, site-wide model listing controls, independent of pricing."""
import sqlite3
import time
from typing import Callable, Dict, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, StrictBool

try:
    from .app_config import get_state_store
    from .dreamina_capabilities import (
        NOVEL_IMAGE_MODELS,
        NOVEL_VIDEO_MODELS,
        TEXT2IMAGE_RESOLUTIONS,
        TEXT2VIDEO_MODELS,
        ZEXI_VIDEO_MODELS,
        novel_service_models,
    )
    from .generation_errors import MAINTENANCE_MESSAGE
    from .provider_health import RECOVERY_HINT, locked_models
    from .roles import is_admin_role
    from .state_store import StateStore
except ImportError:  # pragma: no cover - flat layout fallback
    from app_config import get_state_store
    from dreamina_capabilities import (
        NOVEL_IMAGE_MODELS,
        NOVEL_VIDEO_MODELS,
        TEXT2IMAGE_RESOLUTIONS,
        TEXT2VIDEO_MODELS,
        ZEXI_VIDEO_MODELS,
        novel_service_models,
    )
    from generation_errors import MAINTENANCE_MESSAGE
    from provider_health import RECOVERY_HINT, locked_models
    from roles import is_admin_role
    from state_store import StateStore

MODEL_AVAILABILITY_KEY = "model-availability-v1"
# Models added from the official catalog (see ``novel_model_catalog.py``).
NOVEL_REGISTRY_KEY = "novel-model-registry-v1"


# The two jimeng-novel follow-up services (样片转正片 / 视频超分) are listed
# and unlisted like models, under their pseudo model ids.
def model_ids() -> tuple:
    return (*TEXT2VIDEO_MODELS, *TEXT2IMAGE_RESOLUTIONS, "multiframe2video", "image_upscale", *novel_service_models())


# Administrators explicitly list jimeng-novel and Zexi models after setup: the
# jimeng-novel prices are provisional, and a provider's public catalogue status
# never enables a model on this site.
def default_unlisted_models() -> frozenset:
    return frozenset((*NOVEL_VIDEO_MODELS, *NOVEL_IMAGE_MODELS, *novel_service_models(), *ZEXI_VIDEO_MODELS))


def _default_enabled() -> Dict[str, bool]:
    unlisted = default_unlisted_models()
    return {model: model not in unlisted for model in model_ids()}


class ModelAvailability(BaseModel):
    enabled: Dict[str, StrictBool] = Field(default_factory=_default_enabled)
    updatedAt: Optional[float] = None
    # When an administrator last added a model from the official catalog; open
    # pages reload the creation contract when it changes.
    catalogUpdatedAt: Optional[float] = None
    # Models that cannot be used right now, with the real reason. Computed on
    # every read, never stored, and reworded before it reaches regular users.
    locked: Dict[str, str] = Field(default_factory=dict)


class ModelAvailabilityUpdate(BaseModel):
    enabled: StrictBool


def _parse_availability(stored) -> ModelAvailability:
    settings = ModelAvailability(**(stored or {}))
    defaults = _default_enabled()
    settings.enabled = {model: settings.enabled.get(model, defaults[model]) for model in defaults}
    return settings


def _with_live_state(settings: ModelAvailability) -> ModelAvailability:
    settings.locked = locked_models(settings.enabled)
    settings.catalogUpdatedAt = (get_state_store().get_metadata(NOVEL_REGISTRY_KEY) or {}).get("updatedAt")
    return settings


def load_model_availability() -> ModelAvailability:
    return _with_live_state(_parse_availability(get_state_store().get_metadata(MODEL_AVAILABILITY_KEY)))


def set_model_availability(
    model: str, enabled: bool, *,
    authorize: Optional[Callable[[StateStore, sqlite3.Connection], object]] = None,
) -> ModelAvailability:
    if model not in model_ids():
        raise HTTPException(status_code=404, detail="模型不存在")
    store = get_state_store()
    # Read and modify inside one SQLite transaction so simultaneous switches
    # (including switches from different administrators) cannot lose updates.
    with store.transaction() as connection:
        if authorize is not None:
            authorize(store, connection)
        settings = _parse_availability(store.get_metadata(MODEL_AVAILABILITY_KEY, connection=connection))
        settings.enabled[model] = enabled
        settings.updatedAt = time.time()
        store.set_metadata(MODEL_AVAILABILITY_KEY, jsonable_encoder(settings, exclude={"locked", "catalogUpdatedAt"}), connection=connection)
    return _with_live_state(settings)


def _model_id(task_type: str, model: str) -> str:
    return task_type if task_type in {"multiframe2video", "image_upscale"} else model


def generation_is_available(task_type: str, model: str, settings=None) -> bool:
    settings = settings or load_model_availability()
    key = _model_id(task_type, model)
    return settings.enabled.get(key, key not in default_unlisted_models()) and key not in settings.locked


def assert_model_available(task_type: str, model: str, user=None) -> None:
    settings = load_model_availability()
    key = _model_id(task_type, model)
    if not settings.enabled.get(key, key not in default_unlisted_models()):
        raise HTTPException(status_code=409, detail="该模型已下架，请选择其他已上架模型后再提交")
    if key in settings.locked:
        is_admin = is_admin_role(getattr(user, "role", ""))
        raise HTTPException(status_code=503, detail=(
            f"模型已锁定：{settings.locked[key]}。{RECOVERY_HINT}" if is_admin else MAINTENANCE_MESSAGE
        ))

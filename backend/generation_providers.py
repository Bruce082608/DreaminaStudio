"""Provider-level submission checks shared by the HTTP API and the AI director.

Jimeng models run on the CLI account pool. Ark Seedance 2.0 models call the
Volcengine Ark HTTP API, and the local Wan2.2 model is executed by the
administrator's home-PC ComfyUI worker. These helpers keep the gating rules
for the external providers in one place.
"""
import time
from typing import Any, Dict, Optional

from fastapi import HTTPException

try:
    from .dreamina_capabilities import (
        ARK_PROVIDER,
        ZEXI_PROVIDER,
        COMFYUI_PROVIDER,
        JIMENG_PROVIDER,
        MINIMAX_PROVIDER,
        NOVEL_PROVIDER,
        is_admin_only_model,
        provider_for_model,
    )
    from .generation_errors import MAINTENANCE_MESSAGE
    from .roles import is_admin_role
    from . import zexi_settings
except ImportError:  # pragma: no cover - flat layout fallback
    from dreamina_capabilities import (
        ARK_PROVIDER,
        ZEXI_PROVIDER,
        COMFYUI_PROVIDER,
        JIMENG_PROVIDER,
        MINIMAX_PROVIDER,
        NOVEL_PROVIDER,
        is_admin_only_model,
        provider_for_model,
    )
    from generation_errors import MAINTENANCE_MESSAGE
    from roles import is_admin_role
    import zexi_settings

PROVIDER_LABELS = {
    JIMENG_PROVIDER: "即梦",
    MINIMAX_PROVIDER: "MiniMax",
    ARK_PROVIDER: "火山方舟",
    ZEXI_PROVIDER: "泽西童学",
    COMFYUI_PROVIDER: "本地 ComfyUI",
    NOVEL_PROVIDER: "即梦",
}

# jimeng-novel is still Jimeng to the user: it reuses the Jimeng stage names
# (and their labels in the front end) instead of introducing its own.
PROVIDER_QUEUED_STAGES = {
    JIMENG_PROVIDER: "jimeng_queued",
    MINIMAX_PROVIDER: "minimax_queued",
    ARK_PROVIDER: "ark_queued",
    ZEXI_PROVIDER: "zexi_queued",
    COMFYUI_PROVIDER: "local_waiting_worker",
    NOVEL_PROVIDER: "jimeng_queued",
}
PROVIDER_GENERATING_STAGES = {
    JIMENG_PROVIDER: "jimeng_generating",
    MINIMAX_PROVIDER: "minimax_generating",
    ARK_PROVIDER: "ark_generating",
    ZEXI_PROVIDER: "zexi_generating",
    COMFYUI_PROVIDER: "local_generating",
    NOVEL_PROVIDER: "jimeng_generating",
}

MODEL_NOTES = {
    **{model: f"泽西童学 · {spec['label']}（{zexi_settings.GROUPS[spec['group']]}，按条计价）"
       for model, spec in zexi_settings.ZEXI_MODELS.items()},
    "minimax_h3": "MiniMax 官方 API，画质优先，768P / 2K，按条计价（输出秒数 + 参考视频秒数 + 超过 5 张的参考图）",
    "minimax_h3_highspeed": "MiniMax 官方 API，兼顾质量与速度，480P / 768P，按条计价",
    "minimax_h3_lite": "MiniMax 官方 API，成本最低，480P / 768P，按条计价",
    "minimax_h3_max": "MiniMax 官方 API，极速版，480P / 768P，5-15 秒，按条计价（超过 2 张参考图另计）",
    "ark_seedance2.0": "火山方舟官方 API，按条计价（价格取决于分辨率、时长与参考视频时长），不支持含真人人脸的参考图/视频",
    "ark_seedance2.0_fast": "火山方舟官方 API，按条计价，速度更快、成本更低，不支持含真人人脸的参考图/视频",
    "ark_seedance2.0_mini": "火山方舟官方 API，按条计价，成本最低，不支持含真人人脸的参考图/视频",
    "local_wan2.2": "管理员本机 ComfyUI Wan2.2，480p 固定 5 秒，单路排队，电脑离线时不可用",
    "5.5": "即梦短剧 CLI 通道，1.5K / 2K，仅支持按比例出图（不支持自定义宽高），一次最多 4 张",
    "novel_seedance2.5": "即梦短剧 CLI 通道，480p-4K，4-30 秒，支持首尾帧与全能参考",
    "novel_seedance2.5_flash": "即梦短剧 CLI 通道，Seedance 2.5 极速版，480p / 720p，4-30 秒",
    "novel_seedance2.5_draft": "即梦短剧 CLI 通道，480p 样片：先低价确认效果，7 天内可一键转为 1080p 正片",
    "novel_seedance2.0_vip": "即梦短剧 CLI 通道，480p-4K，4-15 秒",
    "novel_seedance2.0fast_vip": "即梦短剧 CLI 通道，480p / 720p，4-15 秒，速度快、成本低",
    "novel_seedance2.0mini": "即梦短剧 CLI 通道，480p / 720p，仅支持文生视频与全能参考",
    "novel_wan3.0": "即梦短剧 CLI 通道，Wan 3.0，480p-1080p，4-30 秒，不支持参考音频",
    "novel_happyhorse1.1": "即梦短剧 CLI 通道，HappyHorse 1.1，720p / 1080p，3-15 秒，仅支持文生视频与图片参考",
    "novel_happywan": "即梦短剧 CLI 通道，阿里 HappyWan，480p-1080p，4-45 秒，全能参考最多 50 图 + 10 视频 + 10 音频",
    "novel_happywan_prime": "即梦短剧 CLI 通道，HappyWan Prime，480p-1080p，4-45 秒，价格高于标准版",
    "novel_kling4.5": "即梦短剧 CLI 通道，可灵 4.5 Preview，仅 1080p，3-45 秒，支持首尾帧，不支持多素材参考",
    "novel_kling4.5_draft": "即梦短剧 CLI 通道，可灵 4.5 的 480p 样片：先低价确认效果，再转为 1080p 正片",
    "novel_kling4.0": "即梦短剧 CLI 通道，可灵 4.0，720p / 1080p，3-30 秒，支持首尾帧与图片、视频参考",
    "novel_pixverse_v7": "即梦短剧 CLI 通道，PixVerse V7，480p-2K，4-30 秒，支持图片、视频、音频参考",
}


def is_user_admin(user: Any) -> bool:
    return is_admin_role(getattr(user, "role", ""))


def model_visible_to_user(model: Optional[str], user: Any) -> bool:
    return not is_admin_only_model(model) or is_user_admin(user)


def assert_model_allowed_for_user(model: Optional[str], user: Any) -> None:
    if not model_visible_to_user(model, user):
        raise HTTPException(status_code=403, detail="本地 Wan2.2 通道仅管理员可用")


def provider_configured(model: Optional[str]) -> bool:
    """False for per-video API models whose provider has no API key yet."""
    provider = provider_for_model(model)
    if provider == ZEXI_PROVIDER:
        return zexi_settings.model_configured(model)
    if provider == ARK_PROVIDER:
        try:
            from . import ark_provider
        except ImportError:  # pragma: no cover
            import ark_provider
        return bool(ark_provider.effective_ark_api_key()[0])
    if provider == MINIMAX_PROVIDER:
        try:
            from . import minimax_provider
        except ImportError:  # pragma: no cover
            import minimax_provider
        return bool(minimax_provider.effective_minimax_api_key()[0])
    if provider == NOVEL_PROVIDER:
        try:
            from . import novel_provider
        except ImportError:  # pragma: no cover
            import novel_provider
        return novel_provider.has_ready_account()
    return True


def assert_provider_ready(model: Optional[str], user: Any = None) -> None:
    """Refuse submission before charging when the provider cannot run it.

    Only administrators read why; everybody else is told about maintenance.
    """
    try:
        _assert_provider_ready(model)
    except HTTPException as exc:
        if exc.status_code != 503 or is_user_admin(user):
            raise
        raise HTTPException(status_code=503, detail=MAINTENANCE_MESSAGE, headers=exc.headers) from exc


def _assert_provider_ready(model: Optional[str]) -> None:
    provider = provider_for_model(model)
    if provider == ZEXI_PROVIDER:
        return zexi_settings.assert_ready(model)
    if provider == MINIMAX_PROVIDER:
        try:
            from . import minimax_provider
        except ImportError:  # pragma: no cover
            import minimax_provider
        status = minimax_provider.minimax_lane_status()
        if not status["configured"]:
            raise HTTPException(status_code=503, detail="MiniMax 通道尚未配置 API Key，请联系管理员")
        paused_for = float(status.get("pausedUntil") or 0) - time.time()
        if paused_for > 0:
            raise HTTPException(
                status_code=503,
                detail="MiniMax 通道暂时暂停（账户余额或授权异常），请稍后再试或改用其他模型",
                headers={"Retry-After": str(max(int(paused_for), 1))},
            )
    elif provider == ARK_PROVIDER:
        try:
            from . import ark_provider
        except ImportError:  # pragma: no cover
            import ark_provider
        status = ark_provider.ark_lane_status()
        if not status["configured"]:
            raise HTTPException(status_code=503, detail="方舟通道尚未配置 API Key，请联系管理员")
        paused_for = float(status.get("pausedUntil") or 0) - time.time()
        if paused_for > 0:
            raise HTTPException(
                status_code=503,
                detail="方舟通道暂时暂停（账户余额或额度异常），请稍后再试或改用其他模型",
                headers={"Retry-After": str(max(int(paused_for), 1))},
            )
    elif provider == COMFYUI_PROVIDER:
        try:
            from . import comfy_provider
        except ImportError:  # pragma: no cover
            import comfy_provider
        if not comfy_provider.worker_online():
            raise HTTPException(status_code=409, detail="本地 ComfyUI 通道离线，请先启动本机 Worker 后再提交")
    elif provider == NOVEL_PROVIDER:
        try:
            from . import novel_provider
        except ImportError:  # pragma: no cover
            import novel_provider
        status = novel_provider.novel_lane_status()
        if not status["cliAvailable"]:
            raise HTTPException(status_code=503, detail="服务器未安装即梦短剧 CLI（jimeng-novel），请联系管理员")
        if not status["configured"]:
            raise HTTPException(
                status_code=503,
                detail="当前没有完成「短剧 CLI 授权」的即梦账号，请管理员在后台【即梦账号】页授权后再提交",
            )
        paused_for = float(status.get("pausedUntil") or 0) - time.time()
        if status["paused"] and paused_for > 0:
            raise HTTPException(
                status_code=503,
                detail="即梦短剧 CLI 通道暂时暂停（生成账号积分或权益异常），请稍后再试或改用其他模型",
                headers={"Retry-After": str(max(int(paused_for), 1))},
            )


def provider_status_summary() -> Dict[str, Any]:
    try:
        from . import ark_provider, comfy_provider, minimax_provider, novel_provider
    except ImportError:  # pragma: no cover
        import ark_provider
        import comfy_provider
        import minimax_provider
        import novel_provider
    return {
        "minimax": minimax_provider.minimax_lane_status(),
        "ark": ark_provider.ark_lane_status(),
        "zexi": zexi_settings.zexi_lane_status(),
        "comfyui": comfy_provider.worker_status(),
        "novel": novel_provider.novel_lane_status(),
    }

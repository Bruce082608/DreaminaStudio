"""Authenticated routes for the workspace's video research panel."""

from fastapi import APIRouter, Depends, HTTPException, Query

try:
    from .. import studio_inspiration as inspiration
    from ..deps import get_current_user
    from ..schemas import UserRecord
    from ..security_utils import BoundedFailureLimiter
except ImportError:  # pragma: no cover - flat layout fallback
    import studio_inspiration as inspiration
    from deps import get_current_user
    from schemas import UserRecord
    from security_utils import BoundedFailureLimiter


router = APIRouter(prefix="/inspiration", tags=["inspiration"])
search_limiter = BoundedFailureLimiter(window_seconds=3600, max_attempts=30)


@router.get("/config")
def config(_: UserRecord = Depends(get_current_user)):
    search_provider, analysis_provider = inspiration.available_providers()
    return {"searchAvailable": bool(search_provider), "searchProvider": search_provider,
            "analysisAvailable": bool(analysis_provider), "analysisProvider": analysis_provider,
            "linkAvailable": inspiration.link_input_available(analysis_provider),
            "bilibiliDownloadAvailable": inspiration.bilibili_download_available(),
            "videoAvailable": inspiration.media_tools_available(), "maxVideoSeconds": inspiration.MAX_SECONDS,
            "maxVideoBytes": inspiration.MAX_BYTES}


@router.get("/search")
async def search(q: str = Query(default="新角色", max_length=100), user: UserRecord = Depends(get_current_user)):
    allowed, retry_after = search_limiter.is_allowed(user.id)
    if not allowed:
        raise HTTPException(429, "搜索太频繁，请稍后再试", headers={"Retry-After": str(retry_after)})
    search_limiter.record_failure(user.id)
    return await inspiration.search_candidates(q.strip() or "新角色")


@router.post("/reports", status_code=202)
def create_report(payload: inspiration.AnalysisInput, user: UserRecord = Depends(get_current_user)):
    return inspiration.create_report(user.id, payload)


@router.get("/reports")
def list_reports(user: UserRecord = Depends(get_current_user)):
    return inspiration.user_reports(user.id)


@router.get("/reports/{identifier}")
def get_report(identifier: str, user: UserRecord = Depends(get_current_user)):
    return inspiration.user_reports(user.id, identifier)

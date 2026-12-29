from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from goclip.core.http import require
from goclip.db import cfg

from . import repository

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("")
def jobs(
    user=Depends(require),
    state: Literal["queued", "running", "done", "failed"] | None = None,
    limit: int = Query(50, ge=1, le=100),
):
    return {
        "items": repository.owned(user, state=state, limit=limit),
        "index_enabled": all(
            cfg(k) for k in ("QDRANT_URL", "EMBED_MODEL", "EMBED_URL")
        ),
    }


@router.get("/{vid}")
def detail(vid: str, user=Depends(require)):
    found = repository.owned(user, vid)
    if not found:
        raise HTTPException(404, "任务不存在")
    return found[0]


@router.post("/{vid}/retry", status_code=202)
def retry(vid: str, kind: Literal["video", "index"] = "video", user=Depends(require)):
    detail(vid, user)
    if not repository.retry(user, vid, kind == "index"):
        raise HTTPException(409, "只能重试失败的任务")
    return {"video_id": vid, "kind": kind, "accepted": True}

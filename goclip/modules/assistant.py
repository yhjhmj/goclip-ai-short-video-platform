from fastapi import APIRouter, Depends, HTTPException

from goclip import agent, ai, feed
from goclip.core.http import field, require
from goclip.modules.videos.service import detail
from goclip.prompts import PROMPTS

router = APIRouter()


@router.post("/api/v1/assistant")
def assistant(body: dict, user=Depends(require)):
    question = field(body, "text")
    items = feed.recommend(user, limit=8)
    return {
        "items": items,
        "answer": ai.chat(
            PROMPTS["recommend"],
            [question, [v["title"] for v in items]],
            "根据你的近期互动，推荐这些视频。",
        )
        if items
        else "暂无新视频",
    }


@router.post("/api/v1/videos/{vid}/ask")
def ask(vid: str, body: dict, user=Depends(require)):
    question = field(body, "question")
    if detail(vid)["status"] != "PUBLISHED":
        raise HTTPException(404, "Video unavailable")
    events = list(agent.run(user, question, quick=True, vid=vid))
    info = next(item for item in events if "sources" in item)
    return {**info, "answer": "".join(item.get("delta", "") for item in events)}

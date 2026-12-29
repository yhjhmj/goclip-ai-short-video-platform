from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from goclip import hot
from goclip.core.http import field, require
from goclip.db import (
    first,
    rows,
    sqlite,
    uid,
    write,
)

router = APIRouter()


@router.post("/api/v1/interactions", status_code=201)
def interact(body: dict, user=Depends(require)):
    vid = field(body, "video_id")
    kind = field(body, "type")
    if kind not in hot.WEIGHTS:
        raise HTTPException(400, "无效互动")
    return hot.submit(dict(id=uid("event"), user_id=user, video_id=vid, type=kind))


@router.get("/api/v1/comments/{vid}")
def comments(vid: str):
    return rows(
        "SELECT c.id,u.name AS author,c.body FROM comments c JOIN users u ON u.id=c.author JOIN videos v ON v.id=c.video_id WHERE v.status='PUBLISHED' AND c.video_id=:v ORDER BY c.id DESC LIMIT 50",
        v=vid,
    )


@router.post("/api/v1/comments/{vid}")
def comment(vid: str, body: dict, user=Depends(require)):
    with write() as c:
        if not c.execute(
            text(
                "UPDATE videos SET comment_count=comment_count+1 WHERE id=:v AND status='PUBLISHED'"
            ),
            {"v": vid},
        ).rowcount:
            raise HTTPException(404, "视频不存在")
        c.execute(
            text("INSERT INTO comments(video_id,author,body) VALUES(:v,:u,:t)"),
            dict(v=vid, u=user, t=field(body, "text")),
        )
    return comments(vid)


@router.post("/api/v1/follow")
def follow(body: dict, user=Depends(require)):
    creator = field(body, "creator")
    on = body.get("on")
    if (
        creator == user
        or not isinstance(on, bool)
        or not first("SELECT id FROM users WHERE id=:u", u=creator)
    ):
        raise HTTPException(400, "无效关注")
    insert = "INSERT INTO follows(viewer,creator) VALUES(:u,:a) " + (
        "ON CONFLICT DO NOTHING"
        if sqlite
        else "ON DUPLICATE KEY UPDATE viewer=VALUES(viewer)"
    )
    with write() as c:
        c.execute(
            text(
                insert if on else "DELETE FROM follows WHERE viewer=:u AND creator=:a"
            ),
            dict(u=user, a=creator),
        )
    return {"following": on}


@router.get("/api/v1/me")
def me(user=Depends(require)):
    stats = first(
        "SELECT COUNT(*) AS Videos, SUM(play_count) AS Views,SUM(like_count) AS Likes,SUM(comment_count) AS Comments,SUM(favorite_count) AS Favorites,(SELECT COUNT(*) FROM follows WHERE creator=:u) AS Followers FROM videos WHERE author_id=:u AND status='PUBLISHED'",
        u=user,
    )
    return {
        "stats": {k: int(v or 0) for k, v in stats.items()},
        "following": [
            x["creator"]
            for x in rows("SELECT creator FROM follows WHERE viewer=:u", u=user)
        ],
    }

import json

from fastapi import Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from . import agent, memory, retrieval
from .db import rows, unpack


def event(**data):
    return "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"


def install(app, require, field):
    memory.install(app, require, field)

    @app.post("/api/v1/assistant/stream")
    def assistant(body: dict, user=Depends(require)):
        question = field(body, "text")
        history = body.get("history", [])
        if (
            not isinstance(history, list)
            or len(history) > 3
            or not all(isinstance(x, str) and len(x) <= 500 for x in history)
        ):
            raise HTTPException(400, "历史问题格式有误")
        mode = body.get("mode", "auto")
        scope = body.get("scope", "all")
        if mode not in ("auto", "quick", "analysis"):
            raise HTTPException(400, "Invalid mode or scope")
        sid = body.get("session_id")
        allowed, goal, history = memory.context(user, sid, scope, question, history)
        query = retrieval.rewrite(goal, history)
        watched = scope == "watched"
        deep = mode == "analysis" or (mode == "auto" and agent.complex_goal(question))
        events = agent.run(
            user, query, watched, quick=not deep, allowed=allowed, resume=True
        )
        events = memory.record(user, sid, scope, question, events)
        return StreamingResponse(
            (event(**item) for item in events),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/v1/library/{section}")
    def library(
        section: str, cursor: str = Query("", max_length=120), user=Depends(require)
    ):
        args = {"u": user}
        base = "SELECT v.* FROM videos v WHERE v.status='PUBLISHED' AND COALESCE(v.risk_level,'')!='HIGH' "
        order = "v.created_at"
        if section == "following":
            base += "AND EXISTS(SELECT 1 FROM follows WHERE viewer=:u AND creator=v.author_id) "
        elif section == "mine":
            base += "AND v.author_id=:u "
        elif section in ("like", "favorite", "history"):
            args["kind"] = "view" if section == "history" else section
            base = base.replace(
                "SELECT v.* FROM videos v",
                "SELECT v.*,i.last_seen FROM (SELECT video_id,MAX(created_at) last_seen FROM interactions WHERE user_id=:u AND type=:kind GROUP BY video_id) i JOIN videos v ON v.id=i.video_id",
            )
            order = "i.last_seen"
        elif section != "discover":
            raise HTTPException(404, "栏目不存在")
        if cursor:
            stamp, sep, vid = cursor.partition("|")
            from datetime import datetime

            try:
                datetime.fromisoformat(stamp)
            except ValueError:
                raise HTTPException(400, "无效游标")
            if not sep or not vid:
                raise HTTPException(400, "无效游标")
            args.update(stamp=stamp, vid=vid)
            base += f"AND ({order}<:stamp OR ({order}=:stamp AND v.id<:vid)) "
        data = rows(base + f"ORDER BY {order} DESC,v.id DESC LIMIT 21", **args)
        items = [unpack(v) for v in data[:20]]
        more = (
            str(items[-1].get("last_seen", items[-1]["created_at"]))
            + "|"
            + items[-1]["id"]
            if len(data) > 20
            else None
        )
        return {"items": items, "cursor": more}

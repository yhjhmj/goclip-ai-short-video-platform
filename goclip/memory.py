"""User-owned collections and durable conversation references."""

import json
import re
import time

from fastapi import Depends, HTTPException
from sqlalchemy import text

from .db import first, rows, sqlite, uid, write


def owned(user, sid):
    if not first(
        "SELECT id FROM knowledge_sets WHERE id=:s AND actor=:u", s=sid, u=user
    ):
        raise HTTPException(404, "集合不存在")


def scope_ids(user, scope):
    if scope == "all":
        return None
    if scope in ("watched", "like", "favorite"):
        data = rows(
            """SELECT video_id,MAX(created_at) seen FROM interactions WHERE user_id=:u AND type=:k
        GROUP BY video_id ORDER BY seen DESC, video_id LIMIT 60""",
            u=user,
            k="view" if scope == "watched" else scope,
        )
    elif scope == "mine":
        data = rows(
            "SELECT id video_id FROM videos WHERE author_id=:u AND status='PUBLISHED' ORDER BY created_at DESC LIMIT 60",
            u=user,
        )
    elif isinstance(scope, str) and scope.startswith("set_"):
        owned(user, scope)
        data = rows(
            "SELECT video_id FROM knowledge_items WHERE set_id=:s ORDER BY video_id",
            s=scope,
        )
    else:
        raise HTTPException(400, "无效的检索范围")
    return [x["video_id"] for x in data]


def session(user, sid):
    if not isinstance(sid, str):
        raise HTTPException(400, "无效的对话")
    row = first("SELECT * FROM ai_sessions WHERE actor=:u AND id=:s", u=user, s=sid)
    if not row:
        raise HTTPException(404, "对话不存在")
    return row


def context(user, sid, scope, question, history):
    allowed = scope_ids(user, scope)
    if sid:
        if session(user, sid)["scope"] != scope:
            raise HTTPException(400, "切换范围后请新建对话")
        turns = rows(
            "SELECT question,refs FROM ai_turns WHERE session_id=:s ORDER BY created DESC LIMIT 3",
            s=sid,
        )
        history = [t["question"] for t in reversed(turns)]
        match = re.search(r"第([一二三四五六1-6])(?:个|条|部|段)", question)
        if match and turns:
            n = (
                "一二三四五六".find(match[1])
                if not match[1].isdigit()
                else int(match[1]) - 1
            )
            ids = list(
                dict.fromkeys(s["video_id"] for s in json.loads(turns[0]["refs"]))
            )
            allowed = (
                [ids[n]]
                if n < len(ids) and (allowed is None or ids[n] in allowed)
                else []
            )
            question = history[-1] + " " + question
            history = []
    return allowed, question, history


def record(user, sid, scope, question, events):
    # Store only completed responses; no unverified draft is part of the conversation.
    sid = sid or uid("chat")
    final = []
    for item in events:
        if "stage" in item:
            yield item
        else:
            final.append(item)
    info = final[0]
    refs = [
        {k: s[k] for k in ("video_id", "segment_id", "start", "end", "title")}
        for s in info["sources"]
    ]
    now = time.time_ns() // 1000
    with write() as c:
        if not c.execute(
            text("UPDATE ai_sessions SET updated=:t WHERE id=:s AND actor=:u"),
            {"s": sid, "u": user, "t": now},
        ).rowcount:
            c.execute(
                text(
                    "INSERT INTO ai_sessions(id,actor,scope,title,updated) VALUES(:s,:u,:scope,:title,:t)"
                ),
                dict(s=sid, u=user, scope=scope, title=question[:160], t=now),
            )
        c.execute(
            text(
                "INSERT INTO ai_turns(id,session_id,question,answer,refs,created) VALUES(:id,:s,:q,:a,:r,:t)"
            ),
            dict(
                id=uid("turn"),
                s=sid,
                q=question,
                a="".join(x.get("delta", "") for x in final),
                r=json.dumps(refs, ensure_ascii=False),
                t=now,
            ),
        )
    info["session_id"] = sid
    yield from final


def install(app, require, field):
    @app.get("/api/v1/knowledge")
    def dashboard(user=Depends(require)):
        return {
            "sets": rows(
                "SELECT id,title FROM knowledge_sets WHERE actor=:u ORDER BY title",
                u=user,
            ),
            "sessions": rows(
                "SELECT id,title,scope FROM ai_sessions WHERE actor=:u ORDER BY updated DESC LIMIT 30",
                u=user,
            ),
        }

    @app.post("/api/v1/knowledge")
    def create(body: dict, user=Depends(require)):
        sid = uid("set")
        with write() as c:
            c.execute(
                text("INSERT INTO knowledge_sets(id,actor,title) VALUES(:s,:u,:t)"),
                dict(s=sid, u=user, t=field(body, "title", 120)),
            )
        return {"id": sid}

    @app.get("/api/v1/knowledge/{sid}")
    def members(sid: str, user=Depends(require)):
        owned(user, sid)
        return {
            "items": rows(
                "SELECT v.id,v.title FROM knowledge_items i JOIN videos v ON i.video_id=v.id WHERE i.set_id=:s AND v.status='PUBLISHED' AND COALESCE(v.risk_level,'')!='HIGH'",
                s=sid,
            )
        }

    @app.put("/api/v1/knowledge/{sid}/{vid}")
    def change(sid: str, vid: str, body: dict, user=Depends(require)):
        owned(user, sid)
        with write() as c:
            if body.get("remove") is True:
                c.execute(
                    text("DELETE FROM knowledge_items WHERE set_id=:s AND video_id=:v"),
                    dict(s=sid, v=vid),
                )
            else:
                c.execute(
                    text(
                        "SELECT id FROM knowledge_sets WHERE id=:s"
                        + ("" if sqlite else " FOR UPDATE")
                    ),
                    {"s": sid},
                ).scalar_one()
                if (
                    c.execute(
                        text("SELECT COUNT(*) FROM knowledge_items WHERE set_id=:s"),
                        {"s": sid},
                    ).scalar()
                    >= 60
                ):
                    raise HTTPException(409, "每个集合最多 60 条")
                if not c.execute(
                    text(
                        "SELECT id FROM videos WHERE id=:v AND status='PUBLISHED' AND COALESCE(risk_level,'')!='HIGH'"
                    ),
                    {"v": vid},
                ).scalar():
                    raise HTTPException(404, "视频不可用")
                verb = "INSERT OR IGNORE" if sqlite else "INSERT IGNORE"
                c.execute(
                    text(verb + " INTO knowledge_items(set_id,video_id) VALUES(:s,:v)"),
                    dict(s=sid, v=vid),
                )
        return {"ok": True}

    @app.get("/api/v1/conversations/{sid}")
    def read(sid: str, user=Depends(require)):
        scope = session(user, sid)["scope"]
        turns = rows(
            "SELECT question,answer,refs FROM ai_turns WHERE session_id=:s ORDER BY created DESC LIMIT 30",
            s=sid,
        )
        for t in turns:
            t["refs"] = json.loads(t["refs"])
        return {"scope": scope, "turns": turns[::-1]}

    @app.delete("/api/v1/conversations/{sid}")
    def delete(sid: str, user=Depends(require)):
        session(user, sid)
        with write() as c:
            c.execute(text("DELETE FROM ai_turns WHERE session_id=:s"), {"s": sid})
            c.execute(
                text("DELETE FROM ai_sessions WHERE id=:s AND actor=:u"),
                {"s": sid, "u": user},
            )
        return {"ok": True}

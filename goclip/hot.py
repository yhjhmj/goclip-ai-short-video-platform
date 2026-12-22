"""Coalesce same-video writes without acknowledging any uncommitted event."""

import threading
import time
from collections import Counter
from concurrent.futures import Future

from fastapi import HTTPException
from sqlalchemy import bindparam, text

from .db import sqlite, write
from .feed import remember

_guard = threading.Lock()
_pending = {}
WEIGHTS = {"view": 1, "like": 3, "favorite": 4, "finish_watch": 2, "skip": -1}


def submit(event):
    vid = event["video_id"]
    promise = Future()
    with _guard:
        group = _pending.setdefault(vid, [])
        group.append((event, promise))
        leader = len(group) == 1
    if leader:
        time.sleep(0.005)
        with _guard:
            batch = _pending.pop(vid)
        try:
            answers = commit(vid, [e for e, _ in batch])
        except Exception as exc:
            for _, p in batch:
                p.set_exception(exc)
        else:
            for (_, p), result in zip(batch, answers, strict=True):
                p.set_result(result)
    return promise.result()


def commit(vid, events):
    accepted = []
    answers = []
    prior = {}
    with write() as c:
        sql = (
            "SELECT completion_rate FROM videos WHERE id=:v AND status='PUBLISHED'"
            + ("" if sqlite else " FOR UPDATE")
        )
        row = c.execute(text(sql), {"v": vid}).first()
        if not row:
            raise HTTPException(404, "视频不存在")
        completion = row[0]
        actors = {e["user_id"] for e in events if e["type"] in ("like", "favorite")}
        if actors:
            sql = text(
                "SELECT * FROM interactions WHERE video_id=:v AND type IN ('like','favorite') AND user_id IN :users"
            ).bindparams(bindparam("users", expanding=True))
            for item in c.execute(sql, {"v": vid, "users": list(actors)}).mappings():
                prior[item["user_id"], item["type"]] = dict(item)
        for event in events:
            kind = event["type"]
            key = (event["user_id"], kind)
            if kind in ("like", "favorite"):
                if key in prior:
                    answers.append(prior[key])
                    continue
                prior[key] = event
            if kind in ("finish_watch", "skip"):
                completion = (completion + int(kind == "finish_watch")) / 2
            answers.append(event)
            accepted.append(event)
        if accepted:
            counts = Counter(x["type"] for x in accepted)
            c.execute(
                text(
                    "INSERT INTO interactions(id,user_id,video_id,type,created_at) VALUES(:id,:user_id,:video_id,:type,CURRENT_TIMESTAMP)"
                ),
                accepted,
            )
            c.execute(
                text(
                    "UPDATE videos SET play_count=play_count+:views,like_count=like_count+:likes,favorite_count=favorite_count+:favorites,completion_rate=:rate WHERE id=:v"
                ),
                dict(
                    views=counts["view"],
                    likes=counts["like"],
                    favorites=counts["favorite"],
                    rate=completion,
                    v=vid,
                ),
            )
    delta = sum(WEIGHTS[e["type"]] for e in accepted)
    if delta:
        remember(vid, delta)
    return answers

import logging
import threading
import time
from collections import Counter
from functools import lru_cache

import redis
from sqlalchemy import bindparam, text

from . import ai
from .db import cfg, engine, init, rows, sqlite, unpack, write

cache = (
    redis.Redis.from_url(
        "redis://" + cfg("REDIS_ADDR"), socket_connect_timeout=0.1, socket_timeout=0.1
    )
    if cfg("REDIS_ADDR")
    else None
)


def remember(vid, delta):
    if cache:
        try:
            cache.zincrby("goclip:py:popular", delta, vid)
        except redis.RedisError:
            logging.warning("redis unavailable")


def index_terms(c, vid, content, created):
    values = sorted(t for t in ai.terms(content) if len(t) <= 64)
    if values:
        verb = "INSERT OR IGNORE" if sqlite else "INSERT IGNORE"
        for offset in range(0, len(values), 500):
            c.execute(
                text(
                    verb
                    + " INTO video_terms(term,video_id,created_at) VALUES(:term,:id,:created)"
                ),
                [
                    dict(term=t, id=vid, created=created)
                    for t in values[offset : offset + 500]
                ],
            )


def backfill():
    last = ""
    while batch := rows(
        "SELECT * FROM videos WHERE status='PUBLISHED' AND id>:last ORDER BY id LIMIT 500",
        last=last,
    ):
        with write() as c:
            for v in batch:
                tags = unpack(v)["tags"] or []
                index_terms(
                    c,
                    v["id"],
                    " ".join(
                        [v["title"], v["description"] or "", v["summary"] or "", *tags]
                    ),
                    v["created_at"],
                )
        last = batch[-1]["id"]


def lookup(terms):
    if not terms:
        return []
    query = text("""SELECT video_id, COUNT(*) hits FROM video_terms
        WHERE term IN :terms GROUP BY video_id
        ORDER BY hits DESC, MAX(created_at) DESC, video_id LIMIT 60""").bindparams(
        bindparam("terms", expanding=True)
    )
    with engine.connect() as c:
        return list(
            c.execute(
                query, {"terms": sorted(terms, key=lambda t: (-len(t), t))[:64]}
            ).scalars()
        )


_stripes = [threading.Lock() for _ in range(32)]


@lru_cache(maxsize=48)
def candidates(q, tags, bucket):
    ids = set()
    if cache and not q:
        try:
            ids.update(x.decode() for x in cache.zrevrange("goclip:py:popular", 0, 99))
        except redis.RedisError:
            pass
    base = "SELECT * FROM videos WHERE status='PUBLISHED' AND COALESCE(risk_level,'')!='HIGH' "
    pool = []
    if q:
        ids.update(lookup(ai.terms(q)))
        # Keep substring matches for recent or legacy clips without a full scan.
        pool = rows(base + "ORDER BY created_at DESC,id DESC LIMIT 50")
    else:
        pool = rows(base + "ORDER BY created_at DESC,id DESC LIMIT 60")
        pool += rows(base + "ORDER BY popularity DESC,id DESC LIMIT 60")
        if tags:
            ids.update(lookup(ai.terms(" ".join(tags))))
    if ids:
        with engine.connect() as c:
            pool.extend(
                dict(r)
                for r in c.execute(
                    text(base + "AND id IN :ids").bindparams(
                        bindparam("ids", expanding=True)
                    ),
                    {"ids": list(ids)},
                ).mappings()
            )
    return {v["id"]: unpack(v) for v in pool}, ids


def recommend(user="", q="", limit=20):
    interest = Counter()
    seen = set()
    followed = set()
    if user and not q:
        followed = {
            x["creator"]
            for x in rows("SELECT creator FROM follows WHERE viewer=:u", u=user)
        }
        for h in rows(
            "SELECT i.type,i.video_id,v.tags FROM interactions i JOIN videos v ON i.video_id=v.id WHERE i.user_id=:u ORDER BY i.created_at DESC LIMIT 100",
            u=user,
        ):
            if h["type"] in ["view", "finish_watch", "skip"]:
                seen.add(h["video_id"])
            for tag in unpack(h)["tags"] or []:
                interest[tag] += {
                    "favorite": 5,
                    "like": 3,
                    "finish_watch": 2,
                    "skip": -2,
                }.get(h["type"], 0)
    tags = [k for k, n in interest.most_common(5) if n > 0]
    hits = ai.nearest(q) if q else ai.nearest(" ".join(tags), metadata=True)
    sim = {}
    for h in hits:
        sim.setdefault(h["payload"]["video"], h["score"])
    key = (q.lower(), tuple(tags))
    with _stripes[hash(key) % len(_stripes)]:
        shared, matched = candidates(*key, int(time.monotonic() / 3))
    pool = shared.copy()
    missing = set(sim) - pool.keys()
    if missing:
        with engine.connect() as c:
            stmt = text(
                "SELECT * FROM videos WHERE status='PUBLISHED' AND COALESCE(risk_level,'')!='HIGH' AND id IN :ids"
            ).bindparams(bindparam("ids", expanding=True))
            for row in c.execute(stmt, {"ids": list(missing)}).mappings():
                pool[row["id"]] = unpack(dict(row))
    result = []
    terms = ai.terms(q)
    for vid, v in pool.items():
        if vid in seen:
            continue
        tags = v["tags"] or []
        if q:
            desc = " ".join(
                [v["title"], v["description"] or "", v["summary"] or "", *tags]
            ).lower()
            score = (
                10 * sim.get(vid, 0)
                + (vid in matched)
                + len(terms & ai.terms(desc))
                + 5 * (q.lower() in desc)
            )
            if not score:
                continue
        else:
            score = (
                v["like_count"] * 3
                + v["favorite_count"] * 4
                + v["play_count"]
                + v["comment_count"] * 2
                + 10 * v["completion_rate"]
                + sum(interest[t] for t in tags)
                + 10 * sim.get(vid, 0)
                + 8 * (v["author_id"] in followed)
            )
        result.append((score, v))
    return [v for _, v in sorted(result, key=lambda x: -x[0])[:limit]]


if __name__ == "__main__":
    init()
    backfill()

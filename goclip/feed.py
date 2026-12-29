import logging
import threading
import time
from collections import Counter
from functools import lru_cache

import redis
from sqlalchemy import bindparam, text

from . import ai
from .db import cfg, connect, engine, init, rows, sqlite, unpack, write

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
    if len(terms) == 1:
        # (term, video_id) is unique: hits is always one, MAX(created_at) is the row itself.
        return [
            r["video_id"]
            for r in rows(
                "SELECT video_id FROM video_terms WHERE term=:term ORDER BY created_at DESC,video_id ASC LIMIT 60",
                term=next(iter(terms)),
            )
        ]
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
_base_lock = threading.Lock()
_BASE = (
    "SELECT * FROM videos WHERE status='PUBLISHED' AND COALESCE(risk_level,'')!='HIGH' "
)


def _by_id(ids):
    if not ids:
        return []
    stmt = text(_BASE + "AND id IN :ids").bindparams(bindparam("ids", expanding=True))
    with connect() as c:
        return [
            unpack(dict(r)) for r in c.execute(stmt, {"ids": sorted(ids)}).mappings()
        ]


@lru_cache(maxsize=4)
def _common(search, bucket):
    count = 50 if search else 60
    pool = rows(_BASE + f"ORDER BY created_at DESC,id DESC LIMIT {count}")
    if not search:
        pool += rows(_BASE + "ORDER BY popularity DESC,id DESC LIMIT 60")
        if cache:
            try:
                ids = {v.decode() for v in cache.zrevrange("goclip:py:popular", 0, 99)}
                pool += _by_id(ids - {r["id"] for r in pool})
            except redis.RedisError:
                pass
    return {r["id"]: unpack(r) for r in pool}


@lru_cache(maxsize=128)
def candidates(q, tags, bucket):
    with _base_lock:
        pool = _common(bool(q), bucket).copy()
    matched = set(lookup(ai.terms(q or " ".join(tags)))) if q or tags else set()
    for row in _by_id(matched - pool.keys()):
        pool[row["id"]] = row
    return pool, matched


def clear_candidates():
    _common.cache_clear()
    candidates.cache_clear()


@lru_cache(maxsize=1024)
def _terms(description):
    return frozenset(ai.terms(description))


def recommend(user="", q="", limit=20):
    interest = Counter()
    seen = set()
    followed = set()
    if user and not q:
        # One consistent snapshot, one checkout and one round trip per profile.
        profile = rows(
            """SELECT 'follow' AS type,creator AS video_id,NULL AS tags FROM follows WHERE viewer=:u
            UNION ALL SELECT recent.type,recent.video_id,recent.tags FROM
            (SELECT i.type,i.video_id,v.tags FROM interactions i JOIN videos v ON i.video_id=v.id WHERE i.user_id=:u ORDER BY i.created_at DESC,i.id DESC LIMIT 100) recent""",
            u=user,
        )
        for h in profile:
            if h["type"] == "follow":
                followed.add(h["video_id"])
                continue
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
    key = (q.lower(), tuple(sorted(tags)))
    with _stripes[hash(key) % len(_stripes)]:
        shared, matched = candidates(*key, int(time.monotonic() / 3))
    pool = shared.copy()
    missing = set(sim) - pool.keys()
    for row in _by_id(missing):
        pool[row["id"]] = row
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
                + len(terms & _terms(desc))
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

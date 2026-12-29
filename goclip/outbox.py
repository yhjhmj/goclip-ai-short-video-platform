"""Transactional vector jobs, resumable batches and periodic reconciliation."""

import logging
import time

import httpx
from sqlalchemy import text

from . import ai
from .checkpoints import digest
from .db import cfg, first, sqlite, uid, video, write
from .telemetry import events, span

log = logging.getLogger(__name__)


def model():
    return digest(cfg("EMBED_MODEL"))


def enqueue(c, vid):
    verb = "INSERT OR IGNORE" if sqlite else "INSERT IGNORE"
    c.execute(
        text(
            verb
            + " INTO vector_outbox(video_id,model,state,due) VALUES(:v,:m,'pending',0)"
        ),
        {"v": vid, "m": model()},
    )


def reconcile(*, enabled=True):
    with write() as c:
        c.execute(
            text("DELETE FROM ai_steps WHERE expires<:now"), {"now": int(time.time())}
        )
        if not enabled:
            return
        verb = "INSERT OR IGNORE" if sqlite else "INSERT IGNORE"
        c.execute(
            text(
                verb
                + """ INTO vector_outbox(video_id,model,state,due)
          SELECT id,:m,'pending',0 FROM videos v WHERE status='PUBLISHED' AND NOT EXISTS
          (SELECT 1 FROM vector_outbox o WHERE o.video_id=v.id AND o.model=:m) LIMIT 500"""
            ),
            {"m": model()},
        )


def process(transcript):
    now = int(time.time())
    job = first(
        """SELECT o.*,t.parent FROM vector_outbox o LEFT JOIN job_traces t ON t.video_id=o.video_id
      WHERE o.model=:m AND o.due<=:now AND o.state IN ('pending','running','ready','failed') ORDER BY o.due LIMIT 1""",
        m=model(),
        now=now,
    )
    if not job:
        return False
    vid = job["video_id"]
    args = dict(v=vid, m=job["model"], owner=uid("index"))
    with write() as c:
        if not c.execute(
            text(
                "UPDATE vector_outbox SET owner=:owner,state='running',due=:lease WHERE video_id=:v AND model=:m AND due<=:now"
            ),
            {**args, "lease": now + 120, "now": now},
        ).rowcount:
            return True

    def update(**values):
        with write() as c:
            fields = ",".join(f"{k}=:{k}" for k in values)
            if not c.execute(
                text(
                    "UPDATE vector_outbox SET "
                    + fields
                    + " WHERE video_id=:v AND model=:m AND owner=:owner"
                ),
                {**args, **values},
            ).rowcount:
                raise RuntimeError("lease lost")

    filt = {"must": [{"key": "video", "match": {"value": vid}}]}
    try:
        with span("vector.sync", job["parent"]):
            v = video(vid)
            if not v or v["status"] != "PUBLISHED" or v["risk_level"] == "HIGH":
                try:
                    ai.qdrant("POST", "/points/delete?wait=true", {"filter": filt})
                except httpx.HTTPStatusError as e:
                    if e.response.status_code != 404:
                        raise
                if v:
                    update(
                        state="ready",
                        expected=0,
                        offset_idx=0,
                        due=now + 3600,
                        attempts=0,
                        error=None,
                    )
                else:
                    update(state="removed")
                return True

            def count():
                try:
                    return ai.qdrant(
                        "POST", "/points/count", {"filter": filt, "exact": True}
                    )["count"]
                except httpx.HTTPStatusError as e:
                    if e.response.status_code == 404:
                        return 0
                    raise

            offset = job["offset_idx"]
            expected = job["expected"]
            if expected and offset == expected and count() == expected:
                update(state="ready", attempts=0, due=now + 3600, error=None)
                return True
            if offset and count() != offset:
                offset = 0
            parts = transcript(vid)
            expected = len(parts) + 1
            if offset >= expected:
                offset = 0
            if not offset and count() > expected:
                ai.qdrant("POST", "/points/delete?wait=true", {"filter": filt})
            description = " ".join(
                [
                    v["title"],
                    v["description"] or "",
                    v["summary"] or "",
                    *(v["tags"] or []),
                ]
            )

            def commit(n):
                update(offset_idx=n, expected=expected, due=int(time.time()) + 120)

            ai.index(vid, description, parts, offset, commit)
            if count() != expected:
                update(offset_idx=0)
                raise ValueError("incomplete index")
            update(state="ready", due=int(time.time()) + 3600, attempts=0, error=None)
            events.labels("index_complete").inc()
    except Exception as exc:
        attempts = job["attempts"] + 1
        events.labels("index_retry").inc()
        update(
            state="failed" if attempts >= 5 else "pending",
            attempts=attempts,
            error=type(exc).__name__,
            due=int(time.time()) + min(3600, 2 ** min(12, attempts)),
        )
        log.warning("vector retry %s: %s", vid, type(exc).__name__)
    return True


def loop(stop, transcript):
    maintenance = 0
    while not stop.is_set():
        try:
            enabled = all(cfg(x) for x in ("QDRANT_URL", "EMBED_URL", "EMBED_MODEL"))
            if time.monotonic() >= maintenance:
                reconcile(enabled=enabled)
                maintenance = time.monotonic() + 60
            if not enabled or not process(transcript):
                stop.wait(1)
        except Exception:
            log.exception("index worker")
            stop.wait(3)

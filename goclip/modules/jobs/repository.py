from sqlalchemy import text

from goclip.db import rows, write
from goclip.outbox import model


def owned(user, vid=None, state=None, limit=50):
    query = """SELECT j.video_id, v.title, v.status AS video_status, j.state, j.stage,
       j.attempts, j.error_code, j.started_at, j.finished_at,
       o.state AS index_state, o.attempts AS index_attempts, o.error AS index_error,
       o.offset_idx AS indexed, o.expected
       FROM videos v JOIN python_jobs j ON j.video_id=v.id
       LEFT JOIN vector_outbox o ON o.video_id=v.id AND o.model=:model
       WHERE v.author_id=:actor"""
    if vid is not None:
        query += " AND v.id=:vid"
    if state:
        query += " AND j.state=:state"
    return rows(
        query + " ORDER BY v.created_at DESC,v.id DESC LIMIT :n",
        actor=user,
        model=model(),
        vid=vid,
        state=state,
        n=limit,
    )


def retry(user, vid, index):
    with write() as c:
        args = {"v": vid, "actor": user, "m": model()}
        if index:
            return c.execute(
                text("""UPDATE vector_outbox SET state='pending',attempts=0,due=0,owner=NULL,error=NULL
            WHERE video_id=:v AND model=:m AND state='failed' AND EXISTS
            (SELECT 1 FROM videos WHERE id=:v AND author_id=:actor AND status='PUBLISHED')"""),
                args,
            ).rowcount
        if not c.execute(
            text("""UPDATE python_jobs SET state='queued',owner=NULL,available=0,lease=0,
            attempts=0,stage=NULL,error_code=NULL,started_at=NULL,finished_at=NULL
            WHERE video_id=:v AND state='failed' AND EXISTS
            (SELECT 1 FROM videos WHERE id=:v AND author_id=:actor AND status='FAILED')"""),
            args,
        ).rowcount:
            return False
        if not c.execute(
            text(
                "UPDATE videos SET status='UPLOADED',review_reason='',updated_at=CURRENT_TIMESTAMP WHERE id=:v AND status='FAILED' AND author_id=:actor"
            ),
            args,
        ).rowcount:
            raise RuntimeError("concurrent video state change")
        return True

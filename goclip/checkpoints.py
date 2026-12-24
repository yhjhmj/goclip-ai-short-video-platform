"""Versioned intermediate results. Only complete stages are reusable."""

import hashlib
import json
import time

from sqlalchemy import text

from .db import first, sqlite, write
from .telemetry import events, span


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def step(job, stage, inputs, compute, *, ttl=86400):
    version = digest(inputs)
    args = dict(job=job, stage=stage, version=version)
    if job:
        row = first(
            "SELECT payload FROM ai_steps WHERE job=:job AND stage=:stage AND version=:version AND expires>:now",
            **args,
            now=int(time.time()),
        )
        if row:
            events.labels("checkpoint_hit").inc()
            return json.loads(row["payload"])
    with span(stage.split(":")[0]):
        result = compute()
    if job and result:
        with write() as c:
            verb = "INSERT OR REPLACE" if sqlite else "REPLACE"
            c.execute(
                text(
                    verb
                    + " INTO ai_steps(job,stage,version,payload,expires) VALUES(:job,:stage,:version,:payload,:expires)"
                ),
                dict(
                    **args,
                    payload=json.dumps(result, ensure_ascii=False),
                    expires=int(time.time()) + ttl,
                ),
            )
    return result

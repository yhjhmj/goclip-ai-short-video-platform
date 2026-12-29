"""Bounded Planner → Executor → Critic for evidence-based analysis."""

import hashlib
import json
import re
import time
from collections import OrderedDict
from threading import Lock

from . import ai, budget, evidence, retrieval, telemetry
from .checkpoints import digest, step
from .db import cfg
from .prompts import PROMPT_ID, PROMPTS


def complex_goal(text):
    return bool(
        re.search(
            r"对比|比较|异同|区别|学习笔记|总结|归纳|分析|提纲|梳理|compare|summari[sz]e",
            text,
            re.IGNORECASE,
        )
    )


def structured(instruction, data, deadline):
    remaining = deadline - time.monotonic()
    if remaining < 1 or not cfg("QA_URL"):
        return {}
    response = ai.model(
        "QA",
        timeout=min(remaining, 15),
        json={
            "model": cfg("QA_MODEL"),
            "max_tokens": 1200,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": instruction + PROMPTS["guard"],
                },
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
            ],
        },
    )
    try:
        obj = json.loads(response["choices"][0]["message"]["content"])
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError, KeyError, IndexError):
        return {}


def plan(goal, deadline):
    result = structured(
        PROMPTS["plan"],
        goal,
        deadline,
    )
    queries = result.get("queries")
    if isinstance(queries, list):
        valid = [
            q.strip()
            for q in queries
            if isinstance(q, str) and 0 < len(q.strip()) <= 120
        ]
        if valid:
            return list(dict.fromkeys(valid))[:3]
    return [goal]


def execute(goal, queries, sources, deadline):
    return structured(
        PROMPTS["execute"],
        {"goal": goal, "queries": queries, "sources": sources},
        deadline,
    ).get("claims")


def critique(goal, claims, sources, deadline, single=False):
    by_id = {s["segment_id"]: s for s in sources}
    checked = evidence.check(claims, by_id)
    if not checked:
        return [], False, ""
    verdict = structured(
        PROMPTS["critique"],
        {
            "goal": goal,
            "claims": checked,
            "context": {c["id"]: by_id[c["id"]] for c in checked},
        },
        deadline,
    )
    accepted = verdict.get("accepted")
    if not isinstance(accepted, list):
        return [], False, ""
    valid = [
        c
        for i, c in enumerate(checked)
        if any(type(k) is int and k == i for k in accepted)
    ]
    enough = bool(valid) and verdict.get("covered") is True
    if (
        not single
        and re.search("对比|比较|异同|区别|compare", goal, re.IGNORECASE)
        and len({by_id[c["id"]]["video_id"] for c in valid}) < 2
    ):
        enough = False
    missing = verdict.get("missing")
    return valid, enough, missing[:120] if isinstance(missing, str) else ""


_cache = OrderedDict()
_cache_lock = Lock()


def run(
    user, goal, watched=False, *, quick=False, vid=None, allowed=None, resume=False
):
    started = time.monotonic()
    deadline = started + 55
    job = (
        "agent_"
        + digest(
            [PROMPT_ID, user, goal, watched, allowed, cfg("QA_MODEL"), cfg("QA_URL")]
        )
        if resume and not quick and cfg("QA_URL")
        else None
    )
    queries = (
        [goal]
        if quick
        else step(job, "plan", goal, lambda: plan(goal, deadline), ttl=900)
    )
    if not quick:
        yield {"stage": "plan"}
    found, valid = {}, []
    covered = False
    for attempt in range(2):
        if not quick or attempt:
            yield {"stage": "execute", "round": attempt + 1}
        for q in queries:
            if time.monotonic() >= deadline:
                break
            with telemetry.span("rag.retrieve"):
                groups = retrieval.retrieve(
                    user,
                    q,
                    watched=watched,
                    vid=vid,
                    limit=6 if quick and not vid else 4,
                    allowed=allowed,
                )
            for s in evidence.originals(groups, vid):
                found.setdefault(s["segment_id"], s)
        sources = list(found.values())
        if not cfg("QA_URL") or time.monotonic() >= deadline:
            break
        if not sources and (quick or queries == [goal]):
            break
        if quick and not attempt:
            key = hashlib.sha256(
                json.dumps(
                    [
                        PROMPT_ID,
                        user,
                        vid,
                        watched,
                        cfg("QA_URL"),
                        cfg("QA_MODEL"),
                        goal,
                        sources,
                    ]
                ).encode()
            ).digest()
            with _cache_lock:
                expires, cached = _cache.get(key, (0, []))
            if expires > time.monotonic():
                budget.bump("cache_hits")
                valid, covered = cached, True
                break
        draft = (
            step(
                job,
                f"execute:{attempt}",
                [queries, sources],
                lambda: execute(goal, queries, sources, deadline),
                ttl=900,
            )
            if sources
            else []
        )
        yield {"stage": "critic", "round": attempt + 1}
        with telemetry.span("critic"):
            approved, covered, missing = critique(
                goal, draft, sources, deadline, single=bool(vid)
            )
        if approved:
            valid = approved
        if covered and quick and not attempt:
            with _cache_lock:
                _cache[key] = (time.monotonic() + 300, valid)
                if len(_cache) > 256:
                    _cache.popitem(last=False)
        if (
            covered
            or time.monotonic() >= deadline
            or (quick and not draft and not missing)
        ):
            break
        queries = [missing.strip() or goal]
    info, lines = evidence.render(found, valid, covered)
    telemetry.events.labels(info["verification"]).inc()
    info["provenance"] = {
        "prompt": PROMPT_ID,
        "model": cfg("QA_MODEL"),
        "embedding": cfg("EMBED_MODEL"),
        "reranker": cfg("RERANK_MODEL"),
        "retrieval_limit": 6 if quick and not vid else 4,
    }
    if info.get("sources"):
        telemetry.timing.labels("rag.first_evidence", "ok").observe(
            time.monotonic() - started
        )
    yield info
    for i, line in enumerate(lines):
        yield {"delta": ("\n" if i else "") + line}

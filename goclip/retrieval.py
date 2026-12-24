"""Two-stage retrieval shared by the player, video library and analysis agent."""

import math
import re
from collections import Counter

from . import ai, feed, worker
from .db import rows, video


def rewrite(question, history):
    # Keep a new topic independent of previous questions.
    if history and re.search(
        r"它|这个|那个|上述|刚才|继续|其中|前者|后者|呢[？?]?$", question
    ):
        return history[-1] + " " + question
    return question


def tokens(text):
    return [
        m[1] or m[0] for m in re.finditer(r"[a-z0-9]+|(?=([一-鿿]{2}))", text.lower())
    ]


def bm25(terms, documents):
    counts = {key: Counter(tokens(s["text"])) for key, s in documents.items()}
    df = Counter(t for counts_i in counts.values() for t in counts_i if t in terms)
    n = len(counts)
    avg = sum(c.total() for c in counts.values()) / max(1, n) or 1
    scores = {}
    for key, c in counts.items():
        norm = 1.2 * (0.25 + 0.75 * c.total() / avg)
        scores[key] = sum(
            math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) * c[t] * 2.2 / (c[t] + norm)
            for t in terms.intersection(c)
        )
    return scores


def rank(query, docs, vectors, *, rerank=True):
    terms = ai.terms(query)
    lexical = bm25(terms, docs)
    fused = Counter()
    for scores in (lexical, vectors):
        for i, key in enumerate(
            sorted(
                (k for k in scores if k in docs and scores[k] > 0),
                key=scores.get,
                reverse=True,
            ),
            1,
        ):
            fused[key] += 1 / (60 + i)

    # Lightweight reranker: exact phrases and query coverage favour specific answers.
    def relevance(key):
        text = docs[key]["text"]
        coverage = len(terms & ai.terms(text)) / max(1, len(terms))
        return fused[key] + 0.012 * coverage + 0.02 * (query.lower() in text.lower())

    if not rerank:
        return fused.most_common(80)
    return sorted(fused.most_common(80), key=lambda item: -relevance(item[0]))


def retrieve(user, query, *, vid=None, watched=False, limit=6, allowed=None):
    filters = {"metadata": False}
    if vid:
        filters["video"] = vid
    hits = ai.nearest(query, **filters)
    vectors = {(h["payload"]["video"], h["payload"]["part"]): h["score"] for h in hits}
    if allowed is not None:
        ids = allowed
    elif vid:
        ids = [vid]
    else:
        recent = [
            r["video_id"]
            for r in rows(
                """SELECT video_id,MAX(created_at) seen FROM interactions
            WHERE user_id=:u AND type='view' GROUP BY video_id ORDER BY seen DESC LIMIT 60""",
                u=user,
            )
        ]
        if watched:
            ids = recent
        else:
            candidates = (
                list(dict.fromkeys(v for v, _ in vectors))[:12]
                + feed.lookup(ai.terms(query))[:16]
            )
            ids = candidates + recent[:5]
            if not candidates:
                ids.extend(
                    r["id"]
                    for r in rows(
                        "SELECT id FROM videos WHERE status='PUBLISHED' ORDER BY created_at DESC LIMIT 12"
                    )
                )
    docs = {}
    for v_id in dict.fromkeys(ids):
        v = video(v_id)
        if not v or v["status"] != "PUBLISHED" or v["risk_level"] == "HIGH":
            continue
        for i, s in enumerate(worker.transcript(v_id)):
            if (
                not isinstance(s, dict)
                or not isinstance(s.get("text"), str)
                or not s["text"].strip()
            ):
                continue
            start, end = s.get("start"), s.get("end")
            if not all(
                type(t) in (int, float) and math.isfinite(t) for t in (start, end)
            ):
                continue
            if not 0 <= start < end or (
                v.get("duration_sec") and end > v["duration_sec"]
            ):
                continue
            docs[v_id, i] = {
                "video_id": v_id,
                "title": v["title"],
                "segment_id": f"{v_id}:{i}",
                "start": s["start"],
                "end": s["end"],
                "source": s.get("source", "asr"),
                "approximate": bool(s.get("approximate")),
                "text": s["text"],
            }
    results, used, counts = [], set(), Counter()
    ranked = ai.rerank(query, rank(query, docs, vectors), docs)
    matches = {k for k, _ in ranked}
    for (v_id, i), _ in ranked:
        if (v_id, i) in used or counts[v_id] >= (limit if vid else 2):
            continue
        source = docs[v_id, i].copy()
        used.add((v_id, i))
        # Join adjacent hits, preserving each original segment ID and seek time.
        members = [(v_id, i)]
        for j in (i - 1, i + 1):
            key = (v_id, j)
            if key not in docs or key in used:
                continue
            other = docs[key]
            aligned = (
                source["source"] != other["source"]
                and source["start"] < other["end"]
                and other["start"] < source["end"]
            )
            if key not in matches and not aligned:
                continue
            if (
                other["start"] <= source["end"] + 2
                and other["end"] >= source["start"] - 2
                and max(source["end"], other["end"])
                - min(source["start"], other["start"])
                <= 30
            ):
                members.append(key)
                used.add(key)
        chunks = [docs[k] for k in sorted(members)]
        source.update(
            start=min(x["start"] for x in chunks),
            end=max(x["end"] for x in chunks),
            text=" · ".join(x["text"] for x in chunks)[:1800],
            source="+".join(dict.fromkeys(x["source"] for x in chunks)),
            segment_ids=[x["segment_id"] for x in chunks],
            segments=chunks,
        )
        results.append(source)
        counts[v_id] += 1
        if len(results) == limit:
            break
    return results

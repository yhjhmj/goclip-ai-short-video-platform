"""Offline ablations using the production scorer; no network unless --live is set."""

import argparse
import json
import math
import statistics
import time
from pathlib import Path

from goclip import agent, ai, retrieval
from goclip.db import cfg
from goclip.prompts import PROMPT_ID


def evaluate(dataset, live=False):
    docs = dataset["documents"]
    cases = dataset["cases"]
    if not cases or not docs:
        raise ValueError("empty benchmark")
    if live and not cfg("QA_URL"):
        raise ValueError("configure QA_URL for --live")
    queries = [c["question"] for c in cases]
    if live:
        texts = [d["text"] for d in docs.values()] + queries
        vectors = []
        for start in range(0, len(texts), 16):
            vectors.extend(ai.vectors(texts[start : start + 16]))
        if len(vectors) != len(texts):
            raise ValueError("configure EMBED and QDRANT_URL for --live")

        def cosine(a, b):
            return sum(x * y for x, y in zip(a, b, strict=True)) / (
                math.hypot(*a) * math.hypot(*b)
            )

    report = {
        "mode": "live models, in-memory corpus"
        if live
        else "offline, fixture similarity scores",
        "cases": len(cases),
        "prompt": PROMPT_ID,
        "models": {kind: cfg(kind + "_MODEL") for kind in ("QA", "EMBED")}
        if live
        else {},
        "results": {},
    }
    for variant in ["bm25", "vector", "rrf", "rerank", "rerank+ocr"]:
        samples = []
        for i, case in enumerate(cases):
            q = case["question"]
            truth = set(case["relevant"])
            if not truth.issubset(docs):
                raise ValueError("unknown label")
            corpus = {
                k: v
                for k, v in docs.items()
                if variant == "rerank+ocr" or v["source"] != "ocr"
            }
            start = time.perf_counter()
            scores = (
                {
                    k: cosine(vectors[j], vectors[len(docs) + i])
                    for j, k in enumerate(docs)
                }
                if live
                else case["scores"]
            )
            scores = {k: v for k, v in scores.items() if k in corpus and v >= 0.35}
            if variant in ("bm25", "vector"):
                route = (
                    retrieval.bm25(ai.terms(q), corpus) if variant == "bm25" else scores
                )
                order = sorted(
                    (k for k in route if route[k] > 0), key=route.get, reverse=True
                )
            else:
                order = [
                    k
                    for k, _ in retrieval.rank(
                        q, corpus, scores, rerank=variant != "rrf"
                    )
                ]
            ms = (time.perf_counter() - start) * 1000
            hits = len(truth.intersection(order[:5]))
            dcg = sum(
                1 / math.log2(j + 2) for j, k in enumerate(order[:10]) if k in truth
            )
            ideal = sum(1 / math.log2(j + 2) for j in range(min(10, len(truth))))
            row = {"question": q, "top": order[:10], "rank_ms": ms}
            if truth:
                row.update(
                    recall5=hits / len(truth),
                    precision5=hits / 5,
                    mrr=next(
                        (1 / (j + 1) for j, k in enumerate(order) if k in truth), 0
                    ),
                    ndcg10=dcg / ideal,
                )
            else:
                row["empty_correct"] = int(not order)
            if live and variant == "rerank+ocr":
                sources = [dict(corpus[k], segment_id=k) for k in order[:5]]
                deadline = time.monotonic() + 55
                before = ai.counts.copy()
                generation = time.perf_counter()
                draft = agent.execute(q, [q], sources, deadline) if sources else []
                valid, covered, _ = agent.critique(q, draft, sources, deadline)
                if sources and draft is None:
                    raise RuntimeError(
                        "QA unavailable or invalid response; cannot score refusal"
                    )
                row.update(
                    draft=draft,
                    accepted=valid,
                    covered=covered,
                    qa_ms=(time.perf_counter() - generation) * 1000,
                    tokens=ai.counts["tokens"] - before["tokens"],
                    cost_usd=(ai.counts["cost_microusd"] - before["cost_microusd"])
                    / 1e6,
                )
                if not truth:
                    row["correct_refusal"] = int(not valid)
                if valid:
                    row["citation_relevance"] = sum(
                        c["id"] in truth for c in valid
                    ) / len(valid)
                if truth:
                    row["answered"] = int(bool(valid))
            samples.append(row)
        metrics = {
            key: round(statistics.mean(values), 4)
            for key in (
                "recall5",
                "precision5",
                "mrr",
                "ndcg10",
                "empty_correct",
                "answered",
                "correct_refusal",
                "citation_relevance",
                "tokens",
                "cost_usd",
                "qa_ms",
            )
            if (values := [r[key] for r in samples if key in r])
        }
        metrics["rank_p95_ms"] = round(
            sorted(r["rank_ms"] for r in samples)[math.ceil(0.95 * len(samples)) - 1], 4
        )
        report["results"][variant] = {"metrics": metrics, "samples": samples}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=Path("docs/eval-sample.json"))
    parser.add_argument("--output", type=Path, default=Path(".goclip/evaluation"))
    parser.add_argument("--live", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Enforce regression thresholds after writing the report",
    )
    args = parser.parse_args()
    report = evaluate(json.loads(args.dataset.read_text("utf-8-sig")), args.live)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), "utf8"
    )
    keys = ["recall5", "precision5", "mrr", "ndcg10", "empty_correct", "rank_p95_ms"]
    if args.live:
        keys += [
            "answered",
            "correct_refusal",
            "citation_relevance",
            "tokens",
            "cost_usd",
            "qa_ms",
        ]
    lines = [
        "# GoClip · retrieval ablation",
        "",
        report["mode"] + f" · {report['cases']} questions",
        "",
        "|variant|" + "|".join(keys) + "|",
        "|---|" + "---|" * len(keys),
    ]
    for name, item in report["results"].items():
        lines.append(
            "|"
            + name
            + "|"
            + "|".join(str(item["metrics"].get(k, "–")) for k in keys)
            + "|"
        )
    args.output.with_suffix(".md").write_text("\n".join(lines) + "\n", "utf8")
    print("\n".join(lines))
    if args.check:
        metrics = report["results"]["rerank+ocr"]["metrics"]
        thresholds = (
            {
                "recall5": 0.85,
                "citation_relevance": 0.9,
                "correct_refusal": 0.9,
                "answered": 0.8,
            }
            if args.live
            else {"recall5": 1, "mrr": 1, "empty_correct": 1}
        )
        failed = [name for name, v in thresholds.items() if metrics.get(name, -1) < v]
        if failed:
            raise SystemExit("Regression: " + ", ".join(failed))

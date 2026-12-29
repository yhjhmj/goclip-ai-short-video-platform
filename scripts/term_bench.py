"""Read-only paired timings on the disposable seeded MySQL lab."""

import json
import statistics
from time import perf_counter
from lab import lab
from goclip.db import engine

old = "SELECT video_id, COUNT(*) hits FROM video_terms WHERE term IN (%s) GROUP BY video_id ORDER BY hits DESC,MAX(created_at) DESC,video_id LIMIT 60"
new = "SELECT video_id FROM video_terms WHERE term=%s ORDER BY created_at DESC,video_id ASC LIMIT 60"


def main():
    report = {}
    with engine.connect() as conn:
        for term in ["redis", "python", "旅行"]:
            plans = [
                dict(conn.exec_driver_sql("EXPLAIN " + q, (term,)).mappings().one())
                for q in [old, new]
            ]
            timings = [[], []]
            for i in range(12):
                result = {}
                for j in [i % 2, 1 - i % 2]:
                    start = perf_counter()
                    result[j] = list(
                        conn.exec_driver_sql([old, new][j], (term,)).scalars()
                    )
                    if i >= 2:
                        timings[j].append(round((perf_counter() - start) * 1000, 3))
                if len(result[0]) != 60 or result[0] != result[1]:
                    raise RuntimeError("ranking or seed mismatch")
            report[term] = dict(
                median_ms=[statistics.median(t) for t in timings],
                samples=timings,
                plans=plans,
            )
    (lab / "term.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str), "utf8"
    )
    for k, v in report.items():
        print(k, v["median_ms"])


if __name__ == "__main__":
    main()

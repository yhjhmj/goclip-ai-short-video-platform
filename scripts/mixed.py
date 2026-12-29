"""Closed-loop mixed load on the isolated lab. Run seed.py first."""

import argparse
import asyncio
import json
import math
import random
import subprocess
import sys
import time
from collections import Counter, defaultdict
from contextlib import AsyncExitStack
from pathlib import Path

import httpx
import jwt
import psutil
from lab import api, init, lab, process
from sqlalchemy.exc import SQLAlchemyError

from goclip.db import first, rows, secret
from goclip.worker import ff


def stats(values):
    values.sort()
    return dict(
        n=len(values),
        **{
            f"p{i}": round(values[math.ceil(len(values) * i / 100) - 1], 1)
            for i in (50, 95, 99)
        },
    )


def sample():
    jobs = rows("SELECT state,COUNT(*) AS n FROM python_jobs GROUP BY state")
    locks = rows("SHOW GLOBAL STATUS LIKE 'Innodb_row_lock%'")
    return {
        **{j["state"]: j["n"] for j in jobs},
        **{x["Variable_name"]: int(x["Value"]) for x in locks},
    }


async def run(count, seconds, clip, monitor):
    base = str(monitor.base_url).rstrip("/")
    totals = defaultdict(list)
    errors = Counter()
    samples = []
    key = secret()
    start = time.monotonic()

    async def watch():
        while True:
            current = {}
            try:
                current = await asyncio.to_thread(sample)
                resp = await monitor.get("/metrics")
                resp.raise_for_status()
                current.update(
                    {
                        k: float(v)
                        for fields in (line.split() for line in resp.text.splitlines())
                        if len(fields) == 2
                        for k, v in [fields]
                        if k
                        in (
                            "goclip_pool_busy",
                            "goclip_active",
                            "goclip_slow_acquires",
                            "goclip_acquire_seconds",
                            "goclip_acquisitions",
                        )
                    }
                )
            except (SQLAlchemyError, httpx.HTTPError) as exc:
                current["sample_error"] = type(exc).__name__
            current.update(
                elapsed=round(time.monotonic() - start, 2),
                host_cpu=psutil.cpu_percent(),
                host_ram=psutil.virtual_memory().percent,
            )
            samples.append(current)
            if time.monotonic() - start >= seconds:
                break
            await asyncio.sleep(2)

    async def actor(i, client):
        rng = random.Random(i)
        user = "su" + str(i * 137 % 100000)
        token = jwt.encode(
            {"sub": user, "exp": int(time.time()) + seconds + 600},
            key,
            algorithm="HS256",
        )
        auth = {"Authorization": "Bearer " + token}
        while time.monotonic() - start < seconds:
            kind = rng.choices(
                ["feed", "search", "like", "comment", "upload"], [45, 25, 20, 9, 1]
            )[0]
            vid = "sv" + str(0 if rng.random() < 0.6 else rng.randrange(100000))
            t = time.monotonic()
            try:
                if kind == "feed":
                    r = await client.get("feed", params={"user_id": user}, headers=auth)
                elif kind == "search":
                    r = await client.get(
                        "search", params={"q": rng.choice(["旅行", "Python", "Redis"])}
                    )
                elif kind == "like":
                    r = await client.post(
                        "interactions",
                        headers=auth,
                        json={"video_id": vid, "type": "like"},
                    )
                elif kind == "comment":
                    r = await client.post(
                        "comments/" + vid, headers=auth, json={"text": "lab"}
                    )
                else:
                    r = await client.post(
                        "videos",
                        headers=auth,
                        data={"title": "lab clip"},
                        files={"video": ("lab.mp4", clip, "video/mp4")},
                    )
                if not r.is_success:
                    errors[f"{kind}:{r.status_code}"] += 1
                elif kind in ("feed", "search") and not r.json()["items"]:
                    errors[kind + ":empty"] += 1
            except httpx.HTTPError as e:
                errors[kind + ":" + type(e).__name__] += 1
            totals[kind].append((time.monotonic() - t) * 1000)

    # Bound HTTPX connection-pool scans and avoid serialising every actor behind one lock.
    async with AsyncExitStack() as stack:
        clients = [
            await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url=base + "/api/v1/", trust_env=False, timeout=30
                )
            )
            for _ in range(math.ceil(count / 8))
        ]
        start = time.monotonic()
        task = asyncio.create_task(watch())
        await asyncio.gather(*(actor(i, clients[i // 8]) for i in range(count)))
        elapsed = time.monotonic() - start
        await task
    n = sum(map(len, totals.values()))
    report = dict(
        clients=count,
        window=seconds,
        elapsed=round(elapsed, 2),
        requests=n,
        qps=round(n / elapsed, 2),
        errors=errors,
        error_rate=round(sum(errors.values()) / n, 5),
        ms={k: stats(v) for k, v in totals.items()},
    )
    print(json.dumps(report), flush=True)
    report["samples"] = samples
    return report


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=360)
    parser.add_argument(
        "--steps", nargs="+", type=int, default=[50, 100, 200, 300, 500]
    )
    parser.add_argument(
        "--output",
        choices=["mixed", "optimized", "soak", "remaining", "verified"],
        default="mixed",
    )
    parser.add_argument("--before", action="store_true")
    args = parser.parse_args()
    if args.seconds <= 0 or not all(1 <= n <= 500 for n in args.steps):
        parser.error("invalid duration or concurrency")
    init()
    assert first("SELECT id FROM interactions WHERE id='se9_99999'"), (
        "run seed.py first"
    )
    path = lab / "mixed.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x240:d=2", "-c:v", "libx264", path)
    reports = []
    with (
        api(dynamic=True) as readiness,
        process("mixed-worker", "goclip.worker") as worker,
    ):
        async with httpx.AsyncClient(
            base_url=readiness.base_url, trust_env=False, timeout=60
        ) as monitor:
            for count in args.steps:
                reports.append(
                    await run(count, args.seconds, path.read_bytes(), monitor)
                )
                report = lab / (args.output + ".json")
                report.write_text(json.dumps(reports, indent=2))
                subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).with_name("report.py")),
                        str(report),
                    ],
                    check=True,
                )
                if worker.poll() is not None:
                    raise RuntimeError("lab worker stopped")


if __name__ == "__main__":
    asyncio.run(main())

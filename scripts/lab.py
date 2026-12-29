"""Loopback-only workload for deployments/lab.yml. No shared service configuration."""

import concurrent.futures as futures
import contextlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx

root = Path(__file__).resolve().parents[1]
lab = root / ".goclip" / "bench"
lab.mkdir(exist_ok=True, parents=True)
source = root / ".goclip" / "baseline" if "--before" in sys.argv else root
sys.path.insert(0, str(source))
if source != root and not (source / "goclip/main.py").is_file():
    raise SystemExit("Missing .goclip/baseline: supply the baseline source tree first")
ffmpeg = os.getenv("GOCLIP_FFMPEG")
if not ffmpeg:
    import shutil

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
os.environ.pop("SILICONFLOW_API_KEY", None)
for k in list(os.environ):
    if k.startswith("GOCLIP_"):
        del os.environ[k]
os.environ.update(
    GOCLIP_DATABASE_URL="mysql+pymysql://root:labonly@127.0.0.1:15433/lab?charset=utf8mb4",
    GOCLIP_REDIS_ADDR="127.0.0.1:15434",
    GOCLIP_RABBITMQ_URL="amqp://lab:labonly@127.0.0.1:15435/%2F",
    GOCLIP_DATA_DIR=str(lab),
    GOCLIP_LEASE_SECONDS="6",
    GOCLIP_FFMPEG=ffmpeg,
    GOCLIP_LOAD_ENV="0",
    GOCLIP_AUTO_MIGRATE="1",
)
from goclip import feed
from goclip.db import init

base = "http://127.0.0.1:18571"


@contextlib.contextmanager
def process(name, *args):
    with (lab / (name + ".log")).open("ab") as log:
        p = subprocess.Popen(
            [sys.executable, "-m", *args], cwd=source, stdout=log, stderr=log
        )
        try:
            yield p
        finally:
            if p.poll() is None:
                p.terminate()
            p.wait(10)


def wait(fn, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            x = fn()
            if x:
                return x
        except httpx.ConnectError:
            pass
        time.sleep(0.15)
    raise TimeoutError(str(fn))


@contextlib.contextmanager
def api(*, dynamic=False):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0 if dynamic else 18571))
        port = probe.getsockname()[1]
    with (
        process(
            "api", "uvicorn", "goclip.main:app", "--port", str(port), "--no-access-log"
        ) as api_process,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}", timeout=30, trust_env=False
        ) as c,
    ):
        wait(lambda: c.get("/healthz").is_success)
        assert api_process.poll() is None
        yield c
        if api_process.poll() is not None:
            raise RuntimeError("lab api stopped")


def benchmark():
    init()
    run = uuid.uuid4().hex[:9]
    clients = 32
    total = 640
    with api() as c, process("worker", "goclip.worker"):

        def signup(i):
            r = (
                c.post(
                    "/api/v1/auth/register",
                    json={"name": run + str(i), "password": "localtest"},
                )
                .raise_for_status()
                .json()
            )
            return {"Authorization": "Bearer " + r["token"]}

        with futures.ThreadPoolExecutor(3) as pool:
            headers = list(pool.map(signup, range(clients)))
        vid = (
            c.post(
                "/api/v1/videos",
                headers=headers[0],
                json={"title": "bench", "object_key": "lab.mp4"},
            )
            .raise_for_status()
            .json()["id"]
        )
        wait(lambda: c.get("/api/v1/videos/" + vid).json()["status"] == "PUBLISHED")

        def request(i):
            start = time.perf_counter()
            r = c.post(
                "/api/v1/interactions",
                headers=headers[i % clients],
                json={"video_id": vid, "type": "view" if i % 5 else "like"},
            )
            return (time.perf_counter() - start) * 1000, r.status_code

        with futures.ThreadPoolExecutor(clients) as pool:
            start = time.perf_counter()
            results = list(pool.map(request, range(total)))
            elapsed = time.perf_counter() - start
        ms = sorted(r[0] for r in results)
        v = c.get("/api/v1/videos/" + vid).json()
        score = feed.cache.zscore("goclip:py:popular", vid)
        result = dict(
            client_count=clients,
            requests=total,
            qps=round(total / elapsed, 2),
            p95=round(ms[int(0.95 * total) - 1], 2),
            p99=round(ms[int(0.99 * total) - 1], 2),
            errors=sum(code != 201 for _, code in results),
            views=v["play_count"],
            likes=v["like_count"],
            redis_score=score,
        )
        print(result, flush=True)
        assert (result["errors"], v["play_count"], v["like_count"], score) == (
            0,
            512,
            32,
            608,
        )
        (lab / ("before.json" if source != root else "after.json")).write_text(
            json.dumps(result, indent=2)
        )


if __name__ == "__main__":
    benchmark()

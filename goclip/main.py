import contextlib
import threading

from fastapi import FastAPI, HTTPException
from fastapi.responses import (
    JSONResponse,
    PlainTextResponse,
)
from fastapi.staticfiles import StaticFiles
from prometheus_client import generate_latest

from goclip import ai, chunks, library, outbox, telemetry, worker
from goclip.db import (
    ROOT,
    cfg,
    engine,
    first,
    init,
    pool_metrics,
    rows,
    secret,
)

from .core.http import field, metrics, require
from .modules import assistant, discovery, interactions, users
from .modules.jobs import router as jobs
from .modules.videos import router as videos


@contextlib.asynccontextmanager
async def lifespan(app):
    init()
    chunks.cleanup()
    app.state.key = secret()
    stop = threading.Event()
    t = threading.Thread(
        target=worker.broker if cfg("RABBITMQ_URL") else worker.work,
        args=(stop,),
        daemon=True,
    )
    t.start()
    indexer = threading.Thread(
        target=outbox.loop, args=(stop, worker.transcript), daemon=True
    )
    indexer.start()
    try:
        yield
    finally:
        stop.set()
        t.join(2)
        indexer.join(3)
        if cfg("QDRANT_URL") == "local" and not indexer.is_alive():
            from .local_vectors import close

            close()


app = FastAPI(title="GoClip", lifespan=lifespan)
app.add_middleware(telemetry.Requests, metrics=metrics)


@app.exception_handler(HTTPException)
async def failure(req, e):
    return JSONResponse(
        {"error": e.detail}, status_code=e.status_code, headers=e.headers
    )


@app.get("/metrics")
def stats():
    jobs = rows(
        "SELECT state,COUNT(*) AS n FROM vector_outbox WHERE model=:m GROUP BY state",
        m=outbox.model(),
    )
    backlog = "".join(
        'goclip_index_jobs{state="' + r["state"] + '"} ' + str(r["n"]) + "\n"
        for r in jobs
    )
    return PlainTextResponse(
        generate_latest().decode()
        + backlog
        + "".join(
            'goclip_video_jobs{state="' + r["state"] + '"} ' + str(r["n"]) + "\n"
            for r in rows("SELECT state,COUNT(*) n FROM python_jobs GROUP BY state")
        )
        + "".join(
            f"goclip_{k} {v}\n"
            for k, v in {
                **metrics,
                **pool_metrics,
                "pool_busy": engine.pool.checkedout(),
                "pool_capacity": 20,
                **{"model_" + k + "_total": v for k, v in ai.counts.items()},
            }.items()
        )
    )


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/readyz")
def ready():
    from sqlalchemy.exc import SQLAlchemyError

    try:
        first("SELECT video_id,stage FROM python_jobs LIMIT 1")
    except SQLAlchemyError:
        raise HTTPException(503, "数据库尚未就绪")
    return {"status": "ready"}


for module in (users, videos, discovery, interactions, assistant, jobs):
    app.include_router(module.router)
library.install(app, require, field)

app.mount("/", StaticFiles(directory=ROOT / "internal/httpapi/web", html=True))

import contextlib
import hashlib
import hmac
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from prometheus_client import generate_latest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from . import agent, ai, chunks, feed, hot, library, outbox, telemetry, worker
from .db import (
    DATA,
    ROOT,
    cfg,
    engine,
    first,
    init,
    pool_metrics,
    rows,
    secret,
    sqlite,
    uid,
    video,
    write,
)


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
passwords = PasswordHasher()
uploads = threading.BoundedSemaphore(4)
metrics = {
    "requests_total": 0,
    "active": 0,
    "request_seconds_sum": 0.0,
    "uploads_active": 0,
}


@app.middleware("http")
async def observe(req, call):
    start = time.monotonic()
    metrics["active"] += 1
    try:
        return await call(req)
    finally:
        metrics["active"] -= 1
        metrics["requests_total"] += 1
        metrics["request_seconds_sum"] += time.monotonic() - start


app.add_middleware(telemetry.Requests)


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


def require(req: Request):
    scheme, _, token = req.headers.get("authorization", "").partition(" ")
    try:
        if scheme.lower() == "bearer":
            return jwt.decode(
                token,
                app.state.key,
                algorithms=["HS256"],
                options={"require": ["exp", "sub"]},
            )["sub"]
    except jwt.InvalidTokenError:
        pass
    raise HTTPException(401, "请重新登录")


def field(body, key, size=500, required=True):
    value = body.get(key, "")
    if (
        not isinstance(value, str)
        or len(value) > size
        or (required and not value.strip())
    ):
        raise HTTPException(400, "请检查 " + key)
    return value if key == "password" else value.strip()


def session(user):
    user.pop("password_hash", None)
    now = int(time.time())
    return {
        "user": user,
        "token": jwt.encode(
            {
                "sub": user["id"],
                "name": user["name"],
                "role": user["role"],
                "iat": now,
                "exp": now + 86400,
            },
            app.state.key,
            algorithm="HS256",
        ),
    }


def create_user(name, password):
    user = {"id": uid("user"), "name": name, "role": "creator"}
    try:
        hashed = passwords.hash(password) if password else ""
        with write() as c:
            c.execute(
                text(
                    "INSERT INTO users(id,name,role,password_hash,created_at) VALUES(:id,:name,:role,:hash,CURRENT_TIMESTAMP)"
                ),
                dict(**user, hash=hashed),
            )
    except IntegrityError:
        raise HTTPException(409, "昵称已使用")
    return user


@app.post("/api/v1/users", status_code=201)
def users(body: dict):
    return create_user(field(body, "name", 255), "")


@app.post("/api/v1/auth/register", status_code=201)
def register(body: dict):
    return session(create_user(field(body, "name", 255), field(body, "password")))


@app.post("/api/v1/auth/login")
def login(body: dict):
    u = first("SELECT * FROM users WHERE name=:name", name=field(body, "name", 255))
    pw = field(body, "password")
    if u:
        hashed = u["password_hash"]
        try:
            if hashed.startswith("$argon2") and passwords.verify(hashed, pw):
                return session(u)
            if ":" in hashed:
                salt, digest = hashed.split(":", 1)
                if hmac.compare_digest(
                    hashlib.sha256(bytes.fromhex(salt) + pw.encode()).hexdigest(),
                    digest,
                ):
                    return session(u)
        except (ValueError, VerificationError, InvalidHashError):
            pass
    raise HTTPException(401, "昵称或密码错误")


def create_video(author, title, description, key, file=None):
    vid = uid("video")
    url = ""
    if file:
        key = "videos/" + vid + "/source/original.mp4"
        url = "/api/v1/media/" + key
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            path = Path(tmp) / "source.mp4"
            with path.open("wb") as f:
                shutil.copyfileobj(file, f, 1024 * 1024)
            worker.put(key, path)
    with write() as c:
        insert_video(c, vid, author, title, description, key, url)
    return video(vid)


def insert_video(c, vid, author, title, description, key, url):
    c.execute(
        text(
            "INSERT INTO videos(id,author_id,title,description,object_key,media_url,status,tags,created_at,updated_at) VALUES(:id,:author,:title,:description,:key,:url,'UPLOADED','[]',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
        ),
        dict(
            id=vid,
            author=author,
            title=title,
            description=description,
            key=key,
            url=url,
        ),
    )
    c.execute(
        text("INSERT INTO job_traces(video_id,parent) VALUES(:v,:p)"),
        {"v": vid, "p": telemetry.parent()},
    )
    c.execute(
        text("INSERT INTO python_jobs(video_id,state) VALUES(:id,'queued')"),
        {"id": vid},
    )


chunks.install(app, require, field, insert_video, uploads, metrics)


@app.post("/api/v1/videos", status_code=202)
async def upload(req: Request, user=Depends(require)):
    if not uploads.acquire(False):
        raise HTTPException(429, "上传繁忙，请稍后重试")
    metrics["uploads_active"] += 1
    try:
        if req.headers.get("content-type", "").startswith("multipart/form-data"):
            if int(req.headers.get("content-length", 0)) > 512 << 20:
                raise HTTPException(413, "文件过大")
            async with req.form(max_files=1, max_fields=6) as form:
                f = form.get("video")
                if not getattr(f, "size", 0) or f.size > 512 << 20:
                    raise HTTPException(400, "请选择视频")
                return await run_in_threadpool(
                    create_video,
                    user,
                    field(form, "title", 255, False),
                    field(form, "description", 5000, False),
                    "",
                    f.file,
                )
        data = await req.json()
        if not isinstance(data, dict):
            raise HTTPException(400, "请求格式错误")
        if data.get("author_id", user) != user:
            raise HTTPException(403, "作者不匹配")
        return await run_in_threadpool(
            create_video,
            user,
            field(data, "title", 255),
            field(data, "description", 5000, False),
            field(data, "object_key", 512),
        )
    except ValueError:
        raise HTTPException(400, "请求格式错误")
    finally:
        metrics["uploads_active"] -= 1
        uploads.release()


@app.get("/api/v1/videos/{vid}")
def detail(vid: str):
    v = video(vid)
    if not v:
        raise HTTPException(404, "视频不存在")
    return v


@app.post("/api/v1/videos/{vid}/publish")
def publish(vid: str, user=Depends(require)):
    v = detail(vid)
    if v["author_id"] != user:
        raise HTTPException(403, "作者不匹配")
    if v["status"] != "PUBLISHED":
        raise HTTPException(409, "视频尚不可发布")
    return v


@app.api_route("/api/v1/media/{key:path}", methods=["GET", "HEAD"])
def media(key: str, req: Request):
    match = re.fullmatch(
        r"videos/([A-Za-z0-9_-]+)/(?:task_[a-f0-9]+/)?(play\.mp4|(?:cover|preview)\.(?:jpg|png)|(?:master|low|high)\.m3u8|(?:low|high)\d{6}\.ts)",
        key,
    )
    if not match:
        raise HTTPException(404, "媒体不存在")
    v = detail(match[1])
    path = "/api/v1/media/" + key
    allowed = path in (v["media_url"], v["cover_url"], v["preview_url"])
    if key.endswith((".ts", ".m3u8")):
        allowed = v["hls_url"] == path.rsplit("/", 1)[0] + "/master.m3u8"
    if v["status"] != "PUBLISHED" or not allowed:
        raise HTTPException(404, "媒体不存在")
    store = worker.storage()
    if not store:
        file = worker.BASE / key
        if not file.is_file():
            raise HTTPException(404, "媒体不存在")
        return FileResponse(file, media_type=worker.mime(key))
    from minio.error import S3Error

    try:
        size = store.stat_object(worker.BUCKET, key).size
    except S3Error as exc:
        if exc.code == "NoSuchKey":
            raise HTTPException(404, "媒体不存在")
        raise
    start, end = 0, size - 1
    headers = {"Accept-Ranges": "bytes", "Content-Type": worker.mime(key)}
    code = 200
    if span := req.headers.get("range"):
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", span)
        if not m or not any(m.groups()):
            raise HTTPException(416, "无效范围")
        start = int(m[1]) if m[1] else max(0, size - int(m[2]))
        end = min(end, int(m[2])) if m[1] and m[2] else end
        if start > end:
            raise HTTPException(
                416, "无效范围", headers={"Content-Range": f"bytes */{size}"}
            )
        code = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)
    if req.method == "HEAD":
        return Response(headers=headers, status_code=code)

    def content():
        obj = store.get_object(worker.BUCKET, key, offset=start, length=end - start + 1)
        try:
            yield from obj.stream(256 * 1024)
        finally:
            obj.close()
            obj.release_conn()

    return StreamingResponse(content(), status_code=code, headers=headers)


@app.get("/api/v1/feed")
def home(user_id: str = "", limit: int = 20):
    return {"items": feed.recommend(user_id, limit=limit if 1 <= limit <= 50 else 20)}


@app.get("/api/v1/search")
def search(q: str = Query(min_length=1, max_length=300)):
    return {"items": feed.recommend(q=q.strip())}


@app.post("/api/v1/interactions", status_code=201)
def interact(body: dict, user=Depends(require)):
    vid = field(body, "video_id")
    kind = field(body, "type")
    if kind not in hot.WEIGHTS:
        raise HTTPException(400, "无效互动")
    return hot.submit(dict(id=uid("event"), user_id=user, video_id=vid, type=kind))


@app.get("/api/v1/comments/{vid}")
def comments(vid: str):
    return rows(
        "SELECT c.id,u.name AS author,c.body FROM comments c JOIN users u ON u.id=c.author JOIN videos v ON v.id=c.video_id WHERE v.status='PUBLISHED' AND c.video_id=:v ORDER BY c.id DESC LIMIT 50",
        v=vid,
    )


@app.post("/api/v1/comments/{vid}")
def comment(vid: str, body: dict, user=Depends(require)):
    with write() as c:
        if not c.execute(
            text(
                "UPDATE videos SET comment_count=comment_count+1 WHERE id=:v AND status='PUBLISHED'"
            ),
            {"v": vid},
        ).rowcount:
            raise HTTPException(404, "视频不存在")
        c.execute(
            text("INSERT INTO comments(video_id,author,body) VALUES(:v,:u,:t)"),
            dict(v=vid, u=user, t=field(body, "text")),
        )
    return comments(vid)


@app.post("/api/v1/follow")
def follow(body: dict, user=Depends(require)):
    creator = field(body, "creator")
    on = body.get("on")
    if (
        creator == user
        or not isinstance(on, bool)
        or not first("SELECT id FROM users WHERE id=:u", u=creator)
    ):
        raise HTTPException(400, "无效关注")
    insert = "INSERT INTO follows(viewer,creator) VALUES(:u,:a) " + (
        "ON CONFLICT DO NOTHING"
        if sqlite
        else "ON DUPLICATE KEY UPDATE viewer=VALUES(viewer)"
    )
    with write() as c:
        c.execute(
            text(
                insert if on else "DELETE FROM follows WHERE viewer=:u AND creator=:a"
            ),
            dict(u=user, a=creator),
        )
    return {"following": on}


@app.get("/api/v1/me")
def me(user=Depends(require)):
    stats = first(
        "SELECT COUNT(*) AS Videos, SUM(play_count) AS Views,SUM(like_count) AS Likes,SUM(comment_count) AS Comments,SUM(favorite_count) AS Favorites,(SELECT COUNT(*) FROM follows WHERE creator=:u) AS Followers FROM videos WHERE author_id=:u AND status='PUBLISHED'",
        u=user,
    )
    return {
        "stats": {k: int(v or 0) for k, v in stats.items()},
        "following": [
            x["creator"]
            for x in rows("SELECT creator FROM follows WHERE viewer=:u", u=user)
        ],
    }


@app.post("/api/v1/assistant")
def assistant(body: dict, user=Depends(require)):
    question = field(body, "text")
    items = feed.recommend(user, limit=8)
    return {
        "items": items,
        "answer": ai.chat(
            "从候选标题中按用户要求选择并说明理由。",
            [question, [v["title"] for v in items]],
            "根据你的近期互动，推荐这些视频。",
        )
        if items
        else "暂无新视频",
    }


@app.post("/api/v1/videos/{vid}/ask")
def ask(vid: str, body: dict, user=Depends(require)):
    question = field(body, "question")
    if detail(vid)["status"] != "PUBLISHED":
        raise HTTPException(404, "Video unavailable")
    events = list(agent.run(user, question, quick=True, vid=vid))
    info = next(item for item in events if "sources" in item)
    return {**info, "answer": "".join(item.get("delta", "") for item in events)}


library.install(app, require, field)

app.mount("/", StaticFiles(directory=ROOT / "internal/httpapi/web", html=True))

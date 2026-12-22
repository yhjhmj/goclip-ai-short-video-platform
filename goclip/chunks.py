"""Resumable fixed-size chunks. Sealed manifests prevent mixing two source files."""

import contextlib
import hashlib
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text

from . import worker
from .db import DATA, first, uid, video, write

CHUNK = 8 * 1024 * 1024
ROOT = DATA / "chunks"
ROOT.mkdir(exist_ok=True)
locks = [threading.Lock() for _ in range(64)]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def lookup(sid, user):
    if not re.fullmatch("up_[a-f0-9]{24}", sid):
        raise HTTPException(404, "上传不存在")
    row = first(
        "SELECT * FROM chunk_sessions WHERE id=:id AND author=:user", id=sid, user=user
    )
    if not row:
        raise HTTPException(404, "上传不存在")
    if row["expires"] < time.time():
        raise HTTPException(410, "上传已过期，请重新选择文件")
    return row


def status(sid, user):
    row = lookup(sid, user)
    folder = ROOT / sid
    parts = {int(p.stem): digest(p) for p in folder.glob("*.part")}
    return {
        "id": sid,
        "chunk_size": CHUNK,
        "parts": parts,
        "video_id": row["published"],
    }


def install(app, require, field, insert, uploads, metrics):
    router = APIRouter(prefix="/api/v1/uploads")

    @router.post("")
    def start(body: dict, user=Depends(require)):
        n = body.get("size")
        sid = uid("up")
        if type(n) != int or not 0 < n <= 512 * 1024 * 1024:
            raise HTTPException(413, "视频大小须在 512 MiB 内")
        with write() as c:
            c.execute(
                text(
                    "INSERT INTO chunk_sessions(id,author,bytes_total,expires) VALUES(:id,:author,:n,:expires)"
                ),
                dict(id=sid, author=user, n=n, expires=int(time.time()) + 86400),
            )
        return status(sid, user)

    @router.get("/{sid}")
    def resume(sid: str, user=Depends(require)):
        return status(sid, user)

    @router.put("/{sid}/{index}")
    async def part(sid: str, index: int, req: Request, user=Depends(require)):
        if not uploads.acquire(False):
            raise HTTPException(429, "请稍后重试")
        metrics["uploads_active"] += 1
        try:
            row = await run_in_threadpool(lookup, sid, user)
            expected = min(CHUNK, row["bytes_total"] - index * CHUNK)
            if index < 0 or expected <= 0:
                raise HTTPException(400, "无效分片")
            sha = hashlib.sha256()
            data = bytearray()
            async for piece in req.stream():
                if len(data) + len(piece) > expected:
                    raise HTTPException(413, "分片过大")
                data.extend(piece)
                sha.update(piece)
            if len(data) != expected or sha.hexdigest() != req.headers.get(
                "x-part-sha256"
            ):
                raise HTTPException(422, "分片校验失败")

            def persist():
                with locks[hash(sid) % len(locks)]:
                    if lookup(sid, user)["published"]:
                        raise HTTPException(409, "已提交")
                    folder = ROOT / sid
                    folder.mkdir(exist_ok=True)
                    target = folder / f"{index}.part"
                    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
                        f.write(data)
                    try:
                        try:
                            os.link(f.name, target)
                        except FileExistsError:
                            if digest(target) != sha.hexdigest():
                                raise HTTPException(409, "文件内容已改变")
                    finally:
                        Path(f.name).unlink(missing_ok=True)

            await run_in_threadpool(persist)
            return {"part": index}
        finally:
            metrics["uploads_active"] -= 1
            uploads.release()

    @router.post("/{sid}/complete")
    def finish(sid: str, body: dict, user=Depends(require)):
        if not uploads.acquire(False):
            raise HTTPException(429, "请稍后重试")
        try:
            with locks[hash(sid) % len(locks)]:
                row = lookup(sid, user)
                if row["published"]:
                    return video(row["published"])
                title = field(body, "title", 255, False)
                desc = field(body, "description", 5000, False)
                folder = ROOT / sid
                count = (row["bytes_total"] + CHUNK - 1) // CHUNK
                checks = body.get("hashes")
                if not isinstance(checks, list) or len(checks) != count:
                    raise HTTPException(409, "分片清单不完整")
                vid = uid("video")
                key = "videos/" + vid + "/source/original.mp4"
                with tempfile.TemporaryDirectory(dir=DATA) as tmp:
                    path = Path(tmp) / "original.mp4"
                    with path.open("wb") as out:
                        for i, h in enumerate(checks):
                            part = folder / f"{i}.part"
                            if not part.is_file() or digest(part) != h:
                                raise HTTPException(409, "请续传缺少的分片")
                            with part.open("rb") as f:
                                shutil.copyfileobj(f, out, 1024 * 1024)
                    if path.stat().st_size != row["bytes_total"]:
                        raise HTTPException(409, "合并长度错误")
                    worker.put(key, path)
                with write() as c:
                    claimed = c.execute(
                        text(
                            "UPDATE chunk_sessions SET published=:vid WHERE id=:id AND published IS NULL"
                        ),
                        dict(vid=vid, id=sid),
                    ).rowcount
                    if claimed:
                        insert(c, vid, user, title, desc, key, "/api/v1/media/" + key)
                if claimed:
                    for i in range(count):
                        (folder / f"{i}.part").unlink(missing_ok=True)
                    with contextlib.suppress(OSError):
                        folder.rmdir()
                return video(vid if claimed else lookup(sid, user)["published"])
        finally:
            uploads.release()

    app.include_router(router)


def cleanup():
    for folder in ROOT.glob("up_*"):
        if not re.fullmatch("up_[0-9a-f]{24}", folder.name) or folder.is_symlink():
            continue
        row = first("SELECT expires FROM chunk_sessions WHERE id=:id", id=folder.name)
        if row and row["expires"] < time.time():
            for file in folder.glob("*.part"):
                file.unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                folder.rmdir()
    with write() as c:
        c.execute(
            text("DELETE FROM chunk_sessions WHERE expires<:now"),
            {"now": int(time.time())},
        )

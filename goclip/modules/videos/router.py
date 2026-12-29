import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    FileResponse,
    Response,
    StreamingResponse,
)

from goclip import chunks, worker
from goclip.core.http import field, metrics, require, uploads
from goclip.modules.videos.repository import insert_video
from goclip.modules.videos.service import create_video, detail

router = APIRouter()
chunks.install(router, require, field, insert_video, uploads, metrics)


@router.post("/api/v1/videos", status_code=202)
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


router.add_api_route("/api/v1/videos/{vid}", detail, methods=["GET"])


@router.post("/api/v1/videos/{vid}/publish")
def publish(vid: str, user=Depends(require)):
    v = detail(vid)
    if v["author_id"] != user:
        raise HTTPException(403, "作者不匹配")
    if v["status"] != "PUBLISHED":
        raise HTTPException(409, "视频尚不可发布")
    return v


@router.api_route("/api/v1/media/{key:path}", methods=["GET", "HEAD"])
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

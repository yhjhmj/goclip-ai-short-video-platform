import shutil
import tempfile
from pathlib import Path

from fastapi import HTTPException

from goclip import worker
from goclip.db import (
    DATA,
    uid,
    video,
    write,
)

from .repository import insert_video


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


def detail(vid: str):
    v = video(vid)
    if not v:
        raise HTTPException(404, "视频不存在")
    return v

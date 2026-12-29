"""Run only against the disposable Docker lab; interrupt our own worker while it owns a job."""

import hashlib
import os
import subprocess
import time
import uuid

from lab import api, init, lab, process, wait

from goclip.db import first

init()
clip = lab / "resume.mp4"
subprocess.run(
    [
        os.environ["GOCLIP_FFMPEG"],
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=960x540:rate=25:duration=14",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "10",
        str(clip),
    ],
    check=True,
)
with api(dynamic=True) as c:
    name = uuid.uuid4().hex
    token = (
        c.post("/api/v1/auth/register", json={"name": name, "password": "test"})
        .raise_for_status()
        .json()["token"]
    )
    c.headers["Authorization"] = "Bearer " + token
    size = clip.stat().st_size
    s = c.post("/api/v1/uploads", json={"size": size}).raise_for_status().json()
    url = "/api/v1/uploads/" + s["id"]
    n = s["chunk_size"]
    assert size > n
    part = clip.read_bytes()[:n]
    h = hashlib.sha256(part).hexdigest()
    assert (
        c.put(url + "/0", headers={"X-Part-SHA256": "bad"}, content=part).status_code
        == 422
    )
    c.put(url + "/0", headers={"X-Part-SHA256": h}, content=part).raise_for_status()
    assert c.post(url + "/complete", json={"hashes": [h]}).status_code == 409
with api(dynamic=True) as c:
    c.headers["Authorization"] = "Bearer " + token
    assert c.get(url).raise_for_status().json()["parts"] == {"0": h}
    hashes = [h]
    with clip.open("rb") as f:
        f.seek(n)
        while chunk := f.read(n):
            sha = hashlib.sha256(chunk).hexdigest()
            c.put(
                url + "/" + str(len(hashes)),
                headers={"X-Part-SHA256": sha},
                content=chunk,
            ).raise_for_status()
            hashes.append(sha)
    data = {"title": "recovery", "hashes": hashes}
    vid = c.post(url + "/complete", json=data).raise_for_status().json()["id"]
    assert vid == c.post(url + "/complete", json=data).raise_for_status().json()["id"]

    def job():
        return first("SELECT * FROM python_jobs WHERE video_id=:id", id=vid)

    with process("killed", "goclip.worker") as p:
        wait(lambda: job()["state"] == "running")
        start = time.monotonic()
        p.kill()
        p.wait(5)
    with process("replacement", "goclip.worker"):
        wait(lambda: job()["state"] == "done", 45)
        v = c.get("/api/v1/videos/" + vid).json()
        assert v["status"] == "PUBLISHED" and job()["attempts"] == 2
        assert c.get(v["media_url"], headers={"Range": "bytes=0-7"}).status_code == 206
        print(
            "recovered",
            round(time.monotonic() - start, 2),
            "s",
            size,
            "bytes",
            len(hashes),
            "chunks",
            job()["attempts"],
            "attempts",
        )


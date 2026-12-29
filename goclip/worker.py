import json
import logging
import mimetypes
import shutil
import subprocess
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path

from sqlalchemy import text

from . import ai, feed, outbox, telemetry, timeline
from .checkpoints import step
from .prompts import PROMPT_ID
from .db import DATA, ROOT, cfg, first, init, uid, video, write

log = logging.getLogger(__name__)


def ffmpeg_binary():
    if cfg("FFMPEG"):
        return cfg("FFMPEG")
    if path := shutil.which("ffmpeg"):
        return path
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        return get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return str(
            next(
                ROOT.glob(".local-media/imageio_ffmpeg/binaries/ffmpeg*.exe"), "ffmpeg"
            )
        )


FFMPEG = ffmpeg_binary()
BUCKET = cfg("MINIO_BUCKET", "goclip-media")
BASE = DATA / "media"
BASE.mkdir(exist_ok=True)


@lru_cache
def storage():
    if not cfg("MINIO_ENDPOINT"):
        return None
    from minio import Minio
    from minio.error import S3Error

    store = Minio(
        cfg("MINIO_ENDPOINT"),
        access_key=cfg("MINIO_ACCESS_KEY"),
        secret_key=cfg("MINIO_SECRET_KEY"),
        secure=cfg("MINIO_USE_SSL", "false").lower() == "true",
    )
    if not store.bucket_exists(BUCKET):
        try:
            store.make_bucket(BUCKET)
        except S3Error:
            if not store.bucket_exists(BUCKET):
                raise
    return store


def mime(key):
    return (
        {".m3u8": "application/vnd.apple.mpegurl", ".ts": "video/mp2t"}.get(
            Path(key).suffix
        )
        or mimetypes.guess_type(key)[0]
        or "application/octet-stream"
    )


def put(key, path):
    if storage():
        storage().fput_object(
            BUCKET,
            key,
            str(path),
            content_type=mime(key),
        )
    else:
        dest = BASE / key
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(path, dest)


def transcript(vid):
    v = video(vid)
    if not v or v["status"] != "PUBLISHED":
        return []
    key = f"videos/{vid}/transcript.json"
    if v.get("media_url") and v["media_url"].endswith("/play.mp4"):
        version = (
            v["media_url"].removeprefix("/api/v1/media/").removesuffix("play.mp4")
            + "transcript.json"
        )
        if not storage() and (BASE / version).is_file():
            key = version
        elif storage():
            from minio.error import S3Error

            try:
                storage().stat_object(BUCKET, version)
                key = version
            except S3Error as exc:
                if exc.code != "NoSuchKey":
                    raise
    if not storage():
        return json.loads((BASE / key).read_bytes()) if (BASE / key).exists() else []
    from minio.error import S3Error

    try:
        r = storage().get_object(BUCKET, key)
        try:
            return json.loads(r.read())
        finally:
            r.close()
            r.release_conn()
    except S3Error as e:
        if e.code == "NoSuchKey":
            return []
        raise


def ff(*args):
    return subprocess.run(
        [FFMPEG, "-nostdin", "-loglevel", "error", "-y", *args],
        capture_output=True,
        check=True,
        timeout=300,
    ).stdout.decode()


def media_duration(play, progress):
    # Multi-output FFmpeg progress can report a still image's clock rather
    # than the final MP4 duration. Probe only the locally encoded output.
    probe = shutil.which("ffprobe")
    if probe:
        try:
            value = subprocess.check_output(
                [
                    probe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=nw=1:nk=1",
                    str(play),
                ],
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            return max(1, round(float(value)))
        except (OSError, subprocess.SubprocessError, ValueError, OverflowError):
            log.warning("Unable to read MP4 duration; using encoder progress")
    # Standalone imageio-ffmpeg distributions do not include ffprobe.
    return max(
        [1]
        + [
            round(int(line.partition("=")[2]) / 1e6)
            for line in progress.splitlines()
            if line.startswith("out_time_us=") and line.partition("=")[2].isdigit()
        ]
    )


def hls(play, prefix):
    root = play.parent / "hls"
    root.mkdir()
    master = ["#EXTM3U", "#EXT-X-VERSION:3"]
    for name, edge, rate in [("low", 640, 650), ("high", 1280, 2100)]:
        ff(
            "-i",
            play,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            f"scale=min({edge}\\,iw):min({edge}\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-b:v",
            f"{rate}k",
            "-maxrate",
            f"{rate}k",
            "-bufsize",
            f"{rate * 2}k",
            "-force_key_frames",
            "expr:gte(t,n_forced*4)",
            "-flags",
            "+cgop",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-f",
            "hls",
            "-hls_time",
            "4",
            "-hls_playlist_type",
            "vod",
            "-hls_segment_filename",
            root / (name + "%06d.ts"),
            root / (name + ".m3u8"),
        )
        master.extend(
            [f"#EXT-X-STREAM-INF:BANDWIDTH={(rate + 200) * 1000}", name + ".m3u8"]
        )
    (root / "master.m3u8").write_text("\n".join(master) + "\n", encoding="ascii")
    for path in root.iterdir():
        put(prefix + path.name, path)
    return "/api/v1/media/" + prefix + "master.m3u8"


def stage(vid, owner, name):
    with write() as c:
        if not c.execute(
            text(
                "UPDATE python_jobs SET stage=:stage WHERE video_id=:v AND owner=:owner AND state='running'"
            ),
            dict(v=vid, owner=owner, stage=name),
        ).rowcount:
            raise RuntimeError("lease lost")


def process(vid, owner):
    v = video(vid)
    if v["status"] not in ("UPLOADED", "TRANSCODING", "AI_REVIEWING"):
        return
    prefix = f"videos/{vid}/{owner}/"
    urls = ["", "", ""]
    playlist = None
    duration = 0
    images = []
    parts = []
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        root = Path(tmp)
        if v["media_url"]:
            play = root / "play.mp4"
            images = [root / "cover.jpg", root / "preview.jpg"]

            def transcode():
                source = root / "input"
                if storage():
                    storage().fget_object(BUCKET, v["object_key"], str(source))
                else:
                    source = BASE / v["object_key"]
                progress = ff(
                    "-protocol_whitelist",
                    "file",
                    "-i",
                    source,
                    "-progress",
                    "pipe:1",
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0?",
                    "-vf",
                    "scale=min(1280\\,iw):min(1280\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "2",
                    "-preset",
                    "veryfast",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-movflags",
                    "+faststart",
                    play,
                    "-vf",
                    "scale=480:-2",
                    "-frames:v",
                    "1",
                    images[0],
                    "-vf",
                    "thumbnail=30,scale=480:-2",
                    "-frames:v",
                    "1",
                    images[1],
                )
                duration = media_duration(play, progress)
                for i, path in enumerate([play, *images]):
                    put(prefix + path.name, path)
                    urls[i] = "/api/v1/media/" + prefix + path.name
                return [duration, prefix]

            duration, stored = step(
                vid, "transcode", [v["object_key"], "v2"], transcode
            )
            if stored != prefix:
                for i, path in enumerate([play, *images]):
                    if storage():
                        storage().fget_object(BUCKET, stored + path.name, str(path))
                    else:
                        shutil.copyfile(BASE / (stored + path.name), path)
                    put(prefix + path.name, path)
                    urls[i] = "/api/v1/media/" + prefix + path.name
            with write() as c:
                c.execute(
                    text(
                        "UPDATE videos SET status='AI_REVIEWING' WHERE id=:id AND status='TRANSCODING'"
                    ),
                    {"id": vid},
                )
            if cfg("HLS", "1") == "1":
                try:
                    playlist = hls(play, prefix)
                except Exception:
                    log.exception("HLS unavailable, publishing MP4 for %s", vid)
            stage(vid, owner, "timeline")
            parts = timeline.build(play, duration, ff, FFMPEG, vid)
            if parts:
                path = root / "transcript.json"
                path.write_text(json.dumps(parts), encoding="utf8")
                put(prefix + "transcript.json", path)
        stage(vid, owner, "review")
        title, summary, tags = step(
            vid,
            "metadata",
            [v["object_key"], cfg("VISION_MODEL"), PROMPT_ID],
            lambda: ai.metadata(v, images),
        )
        content = " ".join([title, v["description"] or "", summary, *tags])
        rejected = any(
            w in content.lower()
            for w in ["nsfw", "violence", "spam", "赌博", "色情", "暴力"]
        )
        stage(vid, owner, "publish")
        with write() as c:
            changed = c.execute(
                text(
                    """UPDATE videos SET title=:title,summary=:summary,tags=:tags,status=:status,risk_level=:risk,review_reason=:reason,hls_url=:playlist,media_url=:url,cover_url=:cover,preview_url=:preview,duration_sec=:seconds,updated_at=CURRENT_TIMESTAMP WHERE id=:id AND status IN ('TRANSCODING','AI_REVIEWING') AND EXISTS(SELECT 1 FROM python_jobs WHERE video_id=:id AND owner=:owner)"""
                ),
                dict(
                    id=vid,
                    owner=owner,
                    title=title,
                    summary=summary,
                    tags=json.dumps(tags),
                    status="REVIEW_REJECTED" if rejected else "PUBLISHED",
                    risk="HIGH" if rejected else "LOW",
                    reason="内容未通过审核" if rejected else "",
                    playlist=playlist,
                    url=urls[0],
                    cover=urls[1],
                    preview=urls[2],
                    seconds=duration,
                ),
            ).rowcount
            if changed and not rejected:
                outbox.enqueue(c, vid)
                feed.index_terms(
                    c,
                    vid,
                    content + " " + " ".join(p["text"] for p in parts),
                    v["created_at"],
                )
        if changed and not rejected:
            feed.clear_candidates()


LEASE = max(6, int(cfg("LEASE_SECONDS", "45")))


def renew(stop, vid, owner):
    while not stop.wait(LEASE / 3):
        try:
            with write() as c:
                if not c.execute(
                    text(
                        "UPDATE python_jobs SET lease=:due WHERE video_id=:id AND owner=:owner AND state='running'"
                    ),
                    dict(due=int(time.time()) + LEASE, id=vid, owner=owner),
                ).rowcount:
                    return
        except Exception:
            log.exception("lease renewal failed %s", vid)


def run_one(vid, delivered=False):
    now = int(time.time())
    owner = uid("task")
    with write() as c:
        claimed = c.execute(
            text(
                "UPDATE python_jobs SET owner=:owner,state='running',stage='transcode',started_at=:now,finished_at=NULL,error_code=NULL,lease=:lease,available=0,attempts=attempts+1 WHERE video_id=:id AND state IN ('queued','running') AND lease<:now AND (available<=:now OR :delivered=1)"
            ),
            dict(
                id=vid,
                owner=owner,
                now=now,
                lease=now + LEASE,
                delivered=int(delivered),
            ),
        ).rowcount
        if not claimed:
            return
        c.execute(
            text(
                "UPDATE videos SET status='TRANSCODING' WHERE id=:id AND status='UPLOADED'"
            ),
            {"id": vid},
        )
        attempts = c.execute(
            text("SELECT attempts FROM python_jobs WHERE video_id=:id"), {"id": vid}
        ).scalar()
    if attempts > 4:
        with write() as c:
            if c.execute(
                text(
                    "UPDATE python_jobs SET state='failed',error_code='RecoveryLimit',finished_at=:end,lease=0 WHERE video_id=:id AND owner=:owner"
                ),
                dict(id=vid, owner=owner, end=int(time.time())),
            ).rowcount:
                c.execute(
                    text(
                        "UPDATE videos SET status='FAILED',review_reason='超过恢复次数' WHERE id=:id AND status IN ('TRANSCODING','AI_REVIEWING')"
                    ),
                    dict(id=vid),
                )
        return
    stop = threading.Event()
    heartbeat = threading.Thread(target=renew, args=(stop, vid, owner), daemon=True)
    heartbeat.start()
    error = None
    state = "done"
    try:
        link = first("SELECT parent FROM job_traces WHERE video_id=:v", v=vid)
        with telemetry.span("video.process", link["parent"] if link else None):
            process(vid, owner)
    except Exception as exc:
        error = type(exc).__name__[:80]
        log.exception("pipeline failed %s", vid)
        state = "failed" if attempts >= 4 else "queued"
    finally:
        stop.set()
        heartbeat.join(2)
    with write() as c:
        ok = c.execute(
            text(
                "UPDATE python_jobs SET state=:state,available=:due,lease=0,error_code=:err,finished_at=:end WHERE video_id=:id AND owner=:owner"
            ),
            dict(
                state=state,
                err=error,
                end=int(time.time()) if state != "queued" else None,
                due=int(time.time()) + min(60, 2**attempts),
                id=vid,
                owner=owner,
            ),
        ).rowcount
        if ok and state == "failed":
            c.execute(
                text(
                    "UPDATE videos SET status='FAILED',review_reason='视频处理失败，请检查文件或服务配置' WHERE id=:id AND status IN ('TRANSCODING','AI_REVIEWING')"
                ),
                {"id": vid},
            )


def next_job():
    return first(
        "SELECT video_id FROM python_jobs WHERE state IN ('queued','running') AND lease<:now AND available<=:now ORDER BY available LIMIT 1",
        now=int(time.time()),
    )


def work(stop):
    while not stop.is_set():
        try:
            job = next_job()
            if job:
                run_one(job["video_id"])
            else:
                stop.wait(0.25)
        except Exception:
            log.exception("worker retry")
            stop.wait(2)


def broker(stop, consumer=False):
    import pika

    queue = "goclip.python.videos"
    while not stop.is_set():
        try:
            params = pika.URLParameters(cfg("RABBITMQ_URL"))
            params.heartbeat = 1800
            params.blocked_connection_timeout = 15
            with pika.BlockingConnection(params) as conn:
                ch = conn.channel()
                ch.confirm_delivery()
                for name in (queue, queue + ".dead"):
                    ch.queue_declare(queue=name, durable=True)

                def send(key, vid):
                    ch.basic_publish(
                        "",
                        key,
                        vid.encode(),
                        properties=pika.BasicProperties(delivery_mode=2),
                        mandatory=True,
                    )

                while not stop.is_set():
                    if consumer:
                        tag, _, body = ch.basic_get(queue)
                        if tag:
                            vid = body.decode()
                            run_one(vid, True)
                            if first(
                                "SELECT video_id FROM python_jobs WHERE video_id=:id AND state='failed'",
                                id=vid,
                            ):
                                send(queue + ".dead", vid)
                            ch.basic_ack(tag.delivery_tag)
                            continue
                    else:
                        job = next_job()
                        if job:
                            vid = job["video_id"]
                            with write() as c:
                                reserved = c.execute(
                                    text(
                                        "UPDATE python_jobs SET available=:due WHERE video_id=:id AND available<=:now AND lease<:now"
                                    ),
                                    dict(
                                        id=vid,
                                        now=int(time.time()),
                                        due=int(time.time()) + 60,
                                    ),
                                ).rowcount
                            if reserved:
                                send(queue, vid)
                            continue
                    conn.sleep(0.25)
        except Exception:
            log.exception("broker disconnected")
            stop.wait(3)


if __name__ == "__main__":
    init()
    from prometheus_client import start_http_server

    start_http_server(int(cfg("WORKER_METRICS_PORT", "9091")))
    broker(threading.Event(), True)

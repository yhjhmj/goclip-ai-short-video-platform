"""Build a searchable timeline from independent speech and screen tracks."""

import logging
import math
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from . import ai
from .checkpoints import step
from .db import cfg

log = logging.getLogger(__name__)
_lock = threading.Lock()
_reader = None


def speech(play, duration, ff, job=None):
    if not cfg("ASR_URL"):
        return []
    parts = []
    sensevoice = cfg("ASR_MODEL").lower().endswith("sensevoicesmall")
    window = 15 if sensevoice else 600
    for offset in range(0, math.ceil(duration), window):
        audio = play.parent / "audio.mp3"
        try:
            ff(
                "-ss",
                str(offset),
                "-i",
                play,
                "-t",
                str(window),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-b:a",
                "48k",
                audio,
            )
        except subprocess.CalledProcessError:
            log.info("No audio at %ss", offset)
            continue

        def request_asr():
            with audio.open("rb") as f:
                return ai.model(
                    "ASR",
                    data={"model": cfg("ASR_MODEL")}
                    if sensevoice
                    else {
                        "response_format": "verbose_json",
                        "model": cfg("ASR_MODEL") or "whisper-1",
                        "timestamp_granularities[]": "segment",
                    },
                    files={"file": ("audio.mp3", f, "audio/mpeg")},
                )

        def transcribe():
            # Retry only this window; never cache an unavailable response.
            for attempt in range(2):
                data = request_asr()
                if data:
                    return data
                if not attempt:
                    from time import sleep

                    sleep(0.25)
            from .telemetry import events

            events.labels("asr_window_missing").inc()
            return {}

        data = step(
            job, f"asr:{offset}", [cfg("ASR_MODEL"), duration, window], transcribe
        )
        if sensevoice and not data.get("segments"):
            raw = data.get("text")
            if isinstance(raw, str) and raw.strip():
                parts.append(
                    {
                        "start": offset,
                        "end": min(duration, offset + window),
                        "text": raw.strip(),
                        "source": "asr",
                        "approximate": True,
                    }
                )
            continue
        for s in data.get("segments") or []:
            try:
                a, b = float(s["start"]), float(s["end"])
                text = s["text"].strip()
                if (
                    0 <= a < window
                    and a < b <= window + 1
                    and offset + a < duration
                    and text
                ):
                    parts.append(
                        {
                            "start": offset + a,
                            "end": min(offset + b, offset + window, duration),
                            "text": text,
                            "source": "asr",
                        }
                    )
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
    return parts


def recognize(path):
    from rapidocr_onnxruntime import RapidOCR

    global _reader
    with _lock:
        if _reader is None:
            _reader = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        result, _ = _reader(str(path))
    return " ".join(line[1] for line in result or [] if float(line[2]) >= 0.55)[:1200]


def fingerprint(path):
    # Compare neighbouring pixels in a low resolution greyscale image (dHash).
    from PIL import Image

    with Image.open(path) as im:
        pixels = im.convert("L").resize((17, 16)).tobytes()
    return sum((pixels[i] > pixels[i + 1]) << i for i in range(271) if i % 17 != 16)


def screen(play, duration, ff):
    if cfg("OCR", "auto") == "0":
        return []
    from importlib.util import find_spec

    if not find_spec("rapidocr_onnxruntime"):
        if cfg("OCR") == "1":
            log.warning("Install requirements-ocr.txt for local OCR")
        return []
    limit = max(1, min(100, int(cfg("OCR_FRAMES", "20"))))
    gap = max(2, duration / limit)
    # Preserve actual presentation timestamps even for variable frame rate input.
    info = subprocess.run(
        [
            ff,
            "-nostdin",
            "-loglevel",
            "info",
            "-i",
            play,
            "-an",
            "-vf",
            (
                f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{gap})+"
                f"gt(scene,0.28)*gte(t-prev_selected_t,{gap / 2})',"
                "scale='min(iw,1080)':-2,showinfo"
            ),
            "-fps_mode",
            "vfr",
            "-frames:v",
            str(limit),
            play.parent / "ocr-%03d.jpg",
        ],
        capture_output=True,
        timeout=180,
        check=True,
    ).stderr
    stamps = re.findall(rb"showinfo[^\n]*?\bpts_time:([0-9.e+-]+)", info)
    frames = sorted(play.parent.glob("ocr-*.jpg"))
    parts, previous, active = [], None, None
    for path, stamp in zip(frames, stamps):
        start = float(stamp)
        if start >= duration:
            break
        key = fingerprint(path)
        if previous is not None and (key ^ previous).bit_count() <= 2:
            if active:
                active["end"] = min(duration, start + gap)
            continue
        previous = key
        if active:
            active["end"] = min(active["end"], start)
            active = None
        text = recognize(path).strip()
        if text:
            parts.append(
                {
                    "start": start,
                    "end": min(duration, start + gap),
                    "text": text,
                    "source": "ocr",
                    "frame_ms": round(start * 1000),
                }
            )
            active = parts[-1]
    return parts


def sentences(parts):
    """Join incomplete ASR fragments before embedding; never bridge a long pause."""
    grouped = []
    for s in parts:
        last = grouped[-1] if grouped else None
        if (
            last
            and 0 <= s["start"] - last["end"] <= 1.5
            and s["end"] - last["start"] <= 24
            and len(last["text"]) + len(s["text"]) < 400
            and not re.search(r"[。！？.!?]$", last["text"])
        ):
            last["text"] += " " + s["text"]
            last["end"] = s["end"]
        else:
            grouped.append(s.copy())
    return grouped


def build(play, duration, ff, binary, job=None):
    parts = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        tracks = {
            "asr": pool.submit(copy_context().run, speech, play, duration, ff, job),
            "ocr": pool.submit(
                copy_context().run,
                step,
                job,
                "ocr",
                [cfg("OCR"), cfg("OCR_FRAMES"), duration],
                lambda: screen(play, duration, binary),
            ),
        }
        for kind, job in tracks.items():
            try:
                parts.extend(sentences(job.result()) if kind == "asr" else job.result())
            except Exception:
                log.exception("Unavailable %s track", kind)
    return sorted(parts, key=lambda p: (p["start"], p["source"]))

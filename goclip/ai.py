import base64
import hashlib
import json
import logging
import re

import httpx

from . import budget
from .db import cfg

log = logging.getLogger(__name__)
counts = budget.counts
client = httpx.Client(timeout=40)


def model(kind, **kwargs):
    url = cfg(kind + "_URL")
    if not url:
        return {}
    try:
        with budget.permit(kind) as ok:
            if not ok:
                return {}
            key = cfg(kind + "_KEY")
            result = client.post(
                url, headers={"Authorization": "Bearer " + key} if key else {}, **kwargs
            )
            result.raise_for_status()
            data = result.json()
            if not isinstance(data, dict):
                raise ValueError("bad provider response")
            budget.usage(kind, data)
            return data
    except (httpx.HTTPError, ValueError):
        log.warning("%s provider failed", kind)
        return {}


def chat(prompt, data, fallback):
    response = model(
        "QA",
        json={
            "model": cfg("QA_MODEL"),
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
            ],
        },
    )
    try:
        return response["choices"][0]["message"]["content"] or fallback
    except (KeyError, IndexError, TypeError):
        return fallback


def metadata(v, images):
    title = v["title"] or "未命名短片"
    desc = v["description"] or ""
    tags = [
        t
        for t in ["Go", "Python", "Redis", "AI", "MySQL", "推荐", "后端", "旅行"]
        if t.lower() in (title + " " + desc).lower()
    ] or ["短视频"]
    if images and cfg("VISION_URL"):
        content = [
            {
                "type": "text",
                "text": "根据画面生成 JSON：title、summary、tags 字符串数组。用户描述："
                + title
                + " "
                + desc,
            }
        ]
        for path in images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/jpeg;base64,"
                        + base64.b64encode(path.read_bytes()).decode()
                    },
                }
            )
        response = model(
            "VISION",
            json={
                "model": cfg("VISION_MODEL"),
                "messages": [{"role": "user", "content": content}],
                "response_format": {"type": "json_object"},
            },
        )
        try:
            obj = json.loads(response["choices"][0]["message"]["content"])
            if (
                isinstance(obj["tags"], list)
                and all(isinstance(x, str) for x in obj["tags"])
                and isinstance(obj["summary"], str)
                and isinstance(obj["title"], str)
            ):
                return (
                    v["title"] or obj["title"][:255],
                    obj["summary"][:4000],
                    obj["tags"][:20],
                )
        except (KeyError, IndexError, TypeError, ValueError):
            pass
    return title, desc, tags


def terms(text):
    s = text.lower()
    return set(re.findall("[a-z0-9]+", s) + re.findall(r"(?=([一-鿿]{2}))", s))


def qdrant(method, path, body):
    suffix = hashlib.sha256(cfg("EMBED_MODEL").encode()).hexdigest()
    url = cfg("QDRANT_URL").rstrip("/") + "/collections/goclip_" + suffix + path
    res = client.request(
        method,
        url,
        json=body,
        headers={"api-key": cfg("QDRANT_KEY")} if cfg("QDRANT_KEY") else {},
        timeout=2,
    )
    if res.status_code == 409 and not path:
        return None
    res.raise_for_status()
    return res.json()["result"]


def vectors(texts):
    if not cfg("QDRANT_URL") or not cfg("EMBED_MODEL"):
        return []
    data = model(
        "EMBED",
        json={"model": cfg("EMBED_MODEL"), "input": [x[:1500] for x in texts]},
        timeout=2,
    ).get("data", [])
    return (
        [x["embedding"] for x in sorted(data, key=lambda x: x["index"])]
        if len(data) == len(texts)
        else []
    )


def index(vid, description, parts):
    values = [description] + [s["text"] for s in parts]
    for start in range(0, len(values), 16):
        batch = vectors(values[start : start + 16])
        if not batch:
            return
        if not start:
            qdrant(
                "PUT", "", {"vectors": {"size": len(batch[0]), "distance": "Cosine"}}
            )
        points = []
        for i, vec in enumerate(batch, start):
            key = hashlib.sha256(f"{vid}:{i}".encode()).hexdigest()[:32]
            points.append(
                {
                    "id": key,
                    "vector": vec,
                    "payload": {"video": vid, "part": i - 1, "metadata": i == 0},
                }
            )
        qdrant("PUT", "/points?wait=true", {"points": points})


def nearest(query, **filters):
    if not query:
        return []
    try:
        vector = vectors([query])
        if not vector:
            return []
        return qdrant(
            "POST",
            "/points/search",
            {
                "vector": vector[0],
                "with_payload": True,
                "limit": 40,
                "score_threshold": 0.35,
                "filter": {
                    "must": [
                        {"key": k, "match": {"value": v}} for k, v in filters.items()
                    ]
                },
            },
        )
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return []

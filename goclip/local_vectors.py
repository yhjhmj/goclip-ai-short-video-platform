"""Single-process Qdrant for the desktop launcher."""

import threading

from .db import DATA

_lock = threading.Lock()
_client = None


def request(collection, path, body):
    from qdrant_client import QdrantClient, models

    global _client
    with _lock:
        if _client is None:
            _client = QdrantClient(
                path=str(DATA / "qdrant"), force_disable_check_same_thread=True
            )
        exists = _client.collection_exists(collection)
        if not path:
            if not exists:
                _client.create_collection(
                    collection, vectors_config=models.VectorParams(**body["vectors"])
                )
            return
        if path == "/points?wait=true":
            _client.upsert(
                collection, points=[models.PointStruct(**p) for p in body["points"]]
            )
            return
        selector = models.Filter(**body["filter"])
        if path == "/points/count":
            return {
                "count": _client.count(collection, count_filter=selector).count
                if exists
                else 0
            }
        if path == "/points/delete?wait=true":
            if exists:
                _client.delete(collection, points_selector=selector)
            return
        if path == "/points/search":
            if not exists:
                return []
            points = _client.query_points(
                collection,
                query=body["vector"],
                query_filter=selector,
                score_threshold=body["score_threshold"],
                limit=body["limit"],
                with_payload=True,
            ).points
            return [{"payload": p.payload, "score": p.score} for p in points]
        raise ValueError("Unsupported vector operation")


def close():
    global _client
    with _lock:
        if _client is not None:
            _client.close()
            _client = None

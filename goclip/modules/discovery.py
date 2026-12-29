import orjson
from fastapi import APIRouter, Query, Response

from goclip import feed, telemetry

router = APIRouter()


def page(**kwargs):
    return Response(
        orjson.dumps({"items": feed.recommend(**kwargs)}), media_type="application/json"
    )


@router.get("/api/v1/feed")
def home(user_id: str = "", limit: int = 20):
    with telemetry.span("feed.rank"):
        return page(user=user_id, limit=limit if 1 <= limit <= 50 else 20)


@router.get("/api/v1/search")
def search(q: str = Query(min_length=1, max_length=300)):
    with telemetry.span("search.rank"):
        return page(q=q.strip())

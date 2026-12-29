import threading

import jwt
from fastapi import HTTPException, Request

uploads = threading.BoundedSemaphore(4)
metrics = {
    "requests_total": 0,
    "active": 0,
    "request_seconds_sum": 0.0,
    "uploads_active": 0,
}


def require(req: Request):
    scheme, _, token = req.headers.get("authorization", "").partition(" ")
    try:
        if scheme.lower() == "bearer":
            return jwt.decode(
                token,
                req.app.state.key,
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

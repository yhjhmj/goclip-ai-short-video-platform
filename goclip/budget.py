"""Shared model admission with expiring leases; local fallback for standalone mode."""

import contextlib
import threading
import time
import uuid

import redis
from prometheus_client import Counter

model_tokens = Counter("goclip_provider_tokens", "Reported tokens", ["kind"])
model_cost = Counter("goclip_provider_cost_usd", "Estimated costs", ["kind"])
missing_usage = Counter(
    "goclip_provider_missing_usage", "Missing usage or price", ["kind", "field"]
)

from .db import cfg

cache = (
    redis.Redis.from_url(
        "redis://" + cfg("REDIS_ADDR"), socket_connect_timeout=0.15, socket_timeout=0.2
    )
    if cfg("REDIS_ADDR")
    else None
)
lock = threading.Lock()
counts = dict(calls=0, rejected=0, failed=0, tokens=0, cost_microusd=0, cache_hits=0)
slots = threading.BoundedSemaphore(int(cfg("AI_CONCURRENCY", "4")))
window = [0, 0]
failures = {}
ADMIT = """
local now=tonumber(redis.call('TIME')[1])
redis.call('ZREMRANGEBYSCORE',KEYS[1],'-inf',now)
if tonumber(redis.call('GET',KEYS[3]) or 0)>=3 or redis.call('ZCARD',KEYS[1])>=tonumber(ARGV[1]) or tonumber(redis.call('GET',KEYS[2]) or 0)>=tonumber(ARGV[2]) then return 0 end
if redis.call('INCR',KEYS[2])==1 then redis.call('EXPIRE',KEYS[2],60) end
redis.call('ZADD',KEYS[1],now+120,ARGV[3])
redis.call('EXPIRE',KEYS[1],121)
return 1
"""


def bump(key, value=1):
    with lock:
        counts[key] += value


def usage(kind, data):
    u = data.get("usage") or {}
    if not isinstance(u, dict) or u.get("total_tokens") is None:
        missing_usage.labels(kind, "tokens").inc()
        return
    tokens = max(0, int(u["total_tokens"]))
    rate = float(cfg(kind + "_USD_PER_MILLION", "0"))
    model_tokens.labels(kind).inc(tokens)
    if rate > 0:
        model_cost.labels(kind).inc(tokens * rate / 1e6)
    else:
        missing_usage.labels(kind, "price").inc()
    bump("tokens", tokens)
    bump("cost_microusd", round(tokens * max(rate, 0)))


@contextlib.contextmanager
def permit(kind):
    lease = uuid.uuid4().hex
    circuit = "goclip:failure:" + kind
    keys = ["goclip:ai:active", "goclip:ai:minute", circuit]
    rpm = int(cfg("AI_RPM", "120"))
    allowed = False
    if cache:
        try:
            allowed = bool(
                cache.eval(ADMIT, 3, *keys, int(cfg("AI_CONCURRENCY", "4")), rpm, lease)
            )
        except redis.RedisError:
            pass
    else:
        with lock:
            now = time.monotonic()
            if now - window[0] >= 60:
                window[:] = [now, 0]
            n, until = failures.get(kind, (0, 0))
            if until <= now:
                failures[kind] = (0, 0)
            allowed = (
                (n < 3 or until <= now) and window[1] < rpm and slots.acquire(False)
            )
            if allowed:
                window[1] += 1
    bump("calls" if allowed else "rejected")
    if not allowed:
        yield False
        return
    ok = False
    try:
        yield True
        ok = True
    finally:
        if not ok:
            bump("failed")
        if cache:
            with contextlib.suppress(redis.RedisError):
                pipe = cache.pipeline().zrem(keys[0], lease)
                if ok:
                    pipe.delete(circuit)
                else:
                    pipe.incr(circuit).expire(circuit, 30)
                pipe.execute()
        else:
            slots.release()
            with lock:
                failures[kind] = (
                    0 if ok else failures[kind][0] + 1,
                    time.monotonic() + 30,
                )

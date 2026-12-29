"""Low-cardinality timings and W3C trace continuation across job boundaries."""

import contextlib
import os
import time

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import Counter, Histogram

provider = TracerProvider(
    resource=Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "goclip")})
)
if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or os.getenv(
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
tracer = provider.get_tracer("goclip")
propagator = TraceContextTextMapPropagator()
timing = Histogram("goclip_stage_seconds", "Processing latency", ["stage", "outcome"])
events = Counter("goclip_events", "Pipeline events", ["event"])


def parent():
    headers = {}
    propagator.inject(headers)
    return headers.get("traceparent", "")


@contextlib.contextmanager
def span(name, link=None):
    ctx = propagator.extract({"traceparent": link}) if link else None
    start = time.monotonic()
    ok = False
    try:
        with tracer.start_as_current_span(
            name, context=ctx, record_exception=False, set_status_on_exception=False
        ) as current:
            try:
                yield current
                ok = True
            except Exception:
                current.set_status(trace.StatusCode.ERROR)
                raise
    finally:
        timing.labels(name, "ok" if ok else "error").observe(time.monotonic() - start)


class Requests:
    def __init__(self, app, metrics):
        self.metrics = metrics
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        with span(
            "http",
            dict(scope.get("headers", []))
            .get(b"traceparent", b"")
            .decode("ascii", "ignore"),
        ) as current:

            async def response(message):
                if message["type"] == "http.response.start":
                    message["headers"].append(
                        (
                            b"x-trace-id",
                            format(
                                current.get_span_context().trace_id, "032x"
                            ).encode(),
                        )
                    )
                    current.set_attribute("http.status_code", message["status"])
                    current.set_attribute(
                        "http.route", getattr(scope.get("route"), "path", "unknown")
                    )
                    if message["status"] >= 500:
                        current.set_status(trace.StatusCode.ERROR)
                await send(message)

            start = time.monotonic()
            self.metrics["active"] += 1
            try:
                await self.app(scope, receive, response)
            finally:
                self.metrics["active"] -= 1
                self.metrics["requests_total"] += 1
                self.metrics["request_seconds_sum"] += time.monotonic() - start

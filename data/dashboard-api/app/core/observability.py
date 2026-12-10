"""What every service exposes: /health, Prometheus /metrics, JSON logs and OpenTelemetry traces."""

import logging

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

from app.core.logging import setup_logging

log = logging.getLogger(__name__)

# Buckets of http_request_duration_seconds (per route). The library default (0.1, 0.5, 1 s) is too coarse for a p95:
# a route answering in 20 ms and one answering in 90 ms land in the same bucket. These go from 5 ms to 10 s.
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 1.5, 2.5, 5, 10)


def setup_observability(app: FastAPI, service: str, log_format: str = "json", otel_endpoint: str | None = None) -> None:
    setup_logging(service, log_format)

    @app.get("/health", include_in_schema=False)
    def health() -> dict:
        return {"status": "ok", "service": service}

    Instrumentator(excluded_handlers=["/health", "/metrics"]).instrument(
        app, latency_lowr_buckets=LATENCY_BUCKETS
    ).expose(app, include_in_schema=False)

    if otel_endpoint:
        _setup_tracing(app, service, otel_endpoint)


def _setup_tracing(app: FastAPI, service: str, endpoint: str) -> None:
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as exc:  # tracing is optional for local unit tests
        log.warning("tracing disabled: %s", exc)  # says which import failed (it once hid a missing pkg_resources)
        return

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics")
    HTTPXClientInstrumentor().instrument()  # the trace follows calls to other services

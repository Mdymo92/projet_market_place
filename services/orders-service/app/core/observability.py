"""What every service exposes: /health, Prometheus /metrics, JSON logs and OpenTelemetry traces."""

import logging

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

from app.core.logging import setup_logging

log = logging.getLogger(__name__)


def setup_observability(app: FastAPI, service: str, log_format: str = "json", otel_endpoint: str | None = None) -> None:
    setup_logging(service, log_format)

    @app.get("/health", include_in_schema=False)
    def health() -> dict:
        return {"status": "ok", "service": service}

    Instrumentator(excluded_handlers=["/health", "/metrics"]).instrument(app).expose(app, include_in_schema=False)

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

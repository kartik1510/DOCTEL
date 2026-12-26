"""OpenTelemetry setup.

Per MTS §8 (Observability) — OTel is the vendor-neutral default. We expose
OTLP over gRPC to a sidecar collector, plus a Prometheus /metrics endpoint.

Sprint 0 wires:
- FastAPI auto-instrumentation
- SQLAlchemy auto-instrumentation
- Redis auto-instrumentation
- Prometheus exporter (in-process)
- Optional OTLP exporter (gated on APP_TELEMETRY_ENABLED=true)
"""

from __future__ import annotations

from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import make_asgi_app

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import get_settings

logger = get_logger(__name__)


_initialized = False


def init_telemetry(app: Any, async_engine: Any) -> None:
    """Wire OTel providers + instrument libraries.

    Idempotent — calling twice is safe.
    """
    global _initialized
    if _initialized:
        return

    settings = get_settings()
    resource = Resource.create(
        {
            "service.name": settings.otel_service_name,
            "service.version": settings.version,
            "deployment.environment": settings.env,
            "deployment.region": settings.region,
        }
    )

    # Tracing. Disabled telemetry uses the no-op SDK provider rather than a
    # console exporter; serialising every span to stdout can dominate request
    # latency in local development and test runs.
    tracer_provider = TracerProvider(resource=resource)
    if settings.telemetry_enabled and settings.otel_exporter_otlp_endpoint:
        tracer_provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint, insecure=True)
            )
        )
    trace.set_tracer_provider(tracer_provider)

    # Metrics. Prometheus is mounted independently at /metrics. Only install a
    # periodic OTLP reader when telemetry export is explicitly enabled.
    metric_readers: list[Any] = []
    if settings.telemetry_enabled and settings.otel_exporter_otlp_endpoint:
        metric_readers.append(
            PeriodicExportingMetricReader(
                OTLPMetricExporter(
                    endpoint=settings.otel_exporter_otlp_endpoint,
                    insecure=True,
                )
            )
        )
    meter_provider = MeterProvider(resource=resource, metric_readers=metric_readers)
    metrics.set_meter_provider(meter_provider)

    # Auto-instrumentation.
    try:
        FastAPIInstrumentor.instrument_app(app)
    except Exception as exc:
        logger.warning("fastapi_instrumentation_failed", error=str(exc))

    try:
        if async_engine is not None:
            SQLAlchemyInstrumentor().instrument(engine=async_engine.sync_engine)
    except Exception as exc:
        logger.warning("sqlalchemy_instrumentation_failed", error=str(exc))

    try:
        RedisInstrumentor().instrument()
    except Exception as exc:
        logger.warning("redis_instrumentation_failed", error=str(exc))

    _initialized = True
    logger.info(
        "telemetry_initialized",
        enabled=settings.telemetry_enabled,
        service=settings.otel_service_name,
    )


def mount_prometheus(app: Any) -> None:
    """Mount the Prometheus /metrics endpoint at /metrics."""
    metrics_app = make_asgi_app()
    app.mount("/metrics", metrics_app)

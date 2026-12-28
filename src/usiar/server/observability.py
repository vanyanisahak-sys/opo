"""Structured logging, metrics, and optional OpenTelemetry export."""
from __future__ import annotations

import logging
import os
import uuid

import structlog
from prometheus_client import Counter, Gauge, Histogram


HTTP_REQUESTS = Counter(
    "usiar_http_requests_total", "HTTP requests", ["method", "path", "status"]
)
HTTP_LATENCY = Histogram(
    "usiar_http_request_duration_seconds", "HTTP request latency", ["method", "path"]
)
JOBS_SUBMITTED = Counter("usiar_jobs_submitted_total", "Research jobs submitted")
JOBS_COMPLETED = Counter("usiar_jobs_completed_total", "Research jobs completed", ["status"])
WORKER_DURATION = Histogram("usiar_worker_job_duration_seconds", "Research job duration")
OUTBOX_PUBLISHED = Counter("usiar_outbox_events_published_total", "Outbox events published to RQ")
OUTBOX_FAILED = Counter("usiar_outbox_events_failed_total", "Outbox dispatch failures")
OUTBOX_PENDING_EVENTS = Gauge("usiar_outbox_pending_events", "Non-quarantined outbox events waiting for dispatch")
OUTBOX_OLDEST_PENDING_AGE = Gauge("usiar_outbox_oldest_pending_age_seconds", "Age of the oldest non-quarantined pending outbox event")
OUTBOX_QUARANTINED_EVENTS = Gauge("usiar_outbox_quarantined_events", "Outbox events quarantined after permanent validation failures")
OUTBOX_DISPATCH_DURATION = Histogram("usiar_outbox_dispatch_duration_seconds", "Transactional outbox dispatch duration")
OUTBOX_BATCH_SIZE = Histogram("usiar_outbox_batch_size", "Number of outbox events examined per dispatch")
TELEMETRY_INGESTED = Counter("usiar_runtime_events_ingested_total", "Runtime telemetry events ingested")


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level.upper(), logging.INFO)),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def configure_trace_provider(service_name: str, endpoint: str):
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(
        OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
    ))
    trace.set_tracer_provider(provider)
    return provider


def configure_worker_tracing(service_name: str, endpoint: str):
    from opentelemetry import trace
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    provider = configure_trace_provider(service_name, endpoint)
    SQLAlchemyInstrumentor().instrument(tracer_provider=provider)
    return trace.get_tracer(service_name)


def configure_otel_logging(service_name: str, endpoint: str):
    """Export standard-library and structlog records to the configured OTLP collector."""
    from opentelemetry._logs import set_logger_provider
    from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
    from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
    from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.resources import Resource

    provider = LoggerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_log_record_processor(BatchLogRecordProcessor(
        OTLPLogExporter(endpoint=f"{endpoint.rstrip('/')}/v1/logs")
    ))
    set_logger_provider(provider)
    handler = LoggingHandler(level=logging.NOTSET, logger_provider=provider)
    root = logging.getLogger()
    root.addHandler(handler)
    return provider


def configure_tracing(app, engine, service_name: str, endpoint: str) -> None:
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    provider = configure_trace_provider(service_name, endpoint)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
    SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider)


def request_id() -> str:
    return uuid.uuid4().hex

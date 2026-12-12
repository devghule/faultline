"""Exports Faultline's own traces (ADR 0016), e.g. the investigator's LLM spans.

Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set. The SDK reads OTEL_SERVICE_NAME and the other
standard OTEL_* variables itself.
"""

import os

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from faultline_api import __version__

_configured = False


def setup_tracing() -> None:
    global _configured
    if _configured or not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    resource = Resource.create({"service.namespace": "faultline", "service.version": __version__})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _configured = True

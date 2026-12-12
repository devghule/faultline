import json
import logging

from opentelemetry.sdk.trace import TracerProvider

from faultline_api.logs import JsonFormatter


def test_json_logs_carry_trace_and_incident_ids() -> None:
    tracer = TracerProvider().get_tracer("test")
    record = logging.LogRecord(
        "faultline_api.jobs", logging.INFO, __file__, 1, "hi %s", ("x",), None
    )
    record.incident_id = "inc-1"
    with tracer.start_as_current_span("job"):
        out = json.loads(JsonFormatter().format(record))
    assert out["message"] == "hi x"
    assert out["level"] == "info"
    assert out["incident_id"] == "inc-1"
    assert len(out["trace_id"]) == 32


def test_json_logs_without_a_span_have_no_trace_id() -> None:
    record = logging.LogRecord("faultline_api", logging.WARNING, __file__, 1, "plain", (), None)
    out = json.loads(JsonFormatter().format(record))
    assert "trace_id" not in out

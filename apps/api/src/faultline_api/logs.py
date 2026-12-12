"""Logging for the API and the worker (ADR 0016).

LOG_FORMAT=json (Helm) writes one JSON object per line with the trace and span ids of the active
OpenTelemetry span, so Grafana can jump from a trace in Tempo to its log lines in Loki. Pass
`extra={"incident_id": ..., "investigation_id": ...}` to tag a line. LOG_FORMAT=text (default)
stays readable in a terminal.
"""

import json
import logging
from datetime import UTC, datetime

from opentelemetry import trace

TAGS = ("incident_id", "investigation_id", "alert_id")
_configured = False


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            out["trace_id"] = format(ctx.trace_id, "032x")
            out["span_id"] = format(ctx.span_id, "016x")
        for tag in TAGS:
            value = getattr(record, tag, None)
            if value is not None:
                out[tag] = str(value)
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out)


def setup_logging(level: str, fmt: str) -> None:
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler()
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger("faultline_api")
    root.handlers = [handler]
    root.setLevel(level.upper())
    root.propagate = False
    logging.getLogger("faultline_investigator").handlers = [handler]
    logging.getLogger("faultline_investigator").setLevel(level.upper())
    logging.getLogger("faultline_investigator").propagate = False
    _configured = True

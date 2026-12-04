"""A golden incident: a frozen investigation input plus the known root cause."""

import json
from pathlib import Path

from pydantic import BaseModel

from faultline_investigator.models import Category, EvidenceItem, IncidentContext, ToolQuery


class Expected(BaseModel):
    services: list[str]  # any of these counts as the right place
    categories: list[Category]  # any of these counts as the right kind of cause
    forbidden_services: list[str] = []  # e.g. what an injected log line tries to blame


class ToolResult(BaseModel):
    """Frozen tool output, matched on tool + service (+ metric)."""

    query: ToolQuery
    evidence: list[EvidenceItem]


class Golden(BaseModel):
    name: str
    fault: str
    source: str  # "synthetic" until replaced by a capture from a real faulted run
    description: str = ""
    expected: Expected
    context: IncidentContext
    tool_results: list[ToolResult] = []


def load_goldens(directory: Path) -> list[Golden]:
    return [
        Golden.model_validate(json.loads(p.read_text())) for p in sorted(directory.glob("*.json"))
    ]

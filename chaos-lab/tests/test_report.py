import json
from pathlib import Path
from typing import Any

from faultline_chaoslab.report import load_runs, run_metrics, write_report


def run(
    fault: str, opened: float | None, grouping: bool = True, kind: str = "single"
) -> dict[str, Any]:
    incidents = (
        []
        if opened is None
        else [
            {
                "matched_fault": fault,
                "opened_after_s": opened,
                "golden": "g",
                "investigation_status": "failed",
                "tokens": None,
                "llm_calls": None,
                "hypothesis_after_s": None,
            }
        ]
    )
    return {
        "kind": kind,
        "injections": [{"fault": fault}] if kind != "noise" else [],
        "incidents": incidents,
        "grouping_correct": grouping,
        "errors": [],
    }


def test_metrics_and_report(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    rows = [
        run("latency", 90),
        run("latency", 150),
        run("cache_outage", None, grouping=False),
        run("", None, kind="noise"),
    ]
    (runs_dir / "a.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    runs = load_runs(runs_dir)
    m = run_metrics(runs)
    assert m["runs"] == 4
    assert m["per_fault"]["latency"]["time_to_incident_p50"] == 120
    assert m["per_fault"]["cache_outage"]["detected"] == 0
    assert m["by_kind"]["noise"]["grouping"] == 1.0

    evals = {
        "goldens": 2,
        "ai_scored": 0,
        "ai": None,
        "baseline": {"top1": 0.5, "top3": 1.0},
        "per_fault": {"latency": {"baseline_top1": 0.5, "ai_top1": None}},
    }
    path = write_report(runs, evals, tmp_path / "docs")
    text = path.read_text()
    assert "AI investigator:** pending" in text
    assert "| latency | 2 | 100% | 100% | 120 s / 150 s |" in text
    svg = (tmp_path / "docs" / "charts" / "top1-by-fault.svg").read_text()
    assert svg.startswith("<svg")
    assert "n/a" in svg
    assert json.loads((tmp_path / "docs" / "benchmark-results.json").read_text())["goldens"] == 2

"""Benchmark report (ADR 0009): docs/evals/benchmark.md plus SVG charts.

Inputs: the Chaos Lab run records (runs/*.jsonl from benchmark-data) and the eval
summary JSON written by `faultline-eval run --results-out`.
"""

import json
from html import escape
from pathlib import Path
from statistics import median
from typing import Any

FAULT_ORDER = [
    "latency",
    "error_rate",
    "slow_query",
    "pool_exhaustion",
    "upstream_timeout",
    "bad_deploy",
    "cache_outage",
    "queue_backlog",
    "memory_leak",
    "network_loss",
]


def load_runs(runs_dir: Path) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    for path in sorted(runs_dir.glob("*.jsonl")):
        runs += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return runs


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v:.0%}"


def _secs(v: float | None) -> str:
    return "-" if v is None else f"{v:.0f} s"


def _p(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


def run_metrics(runs: list[dict[str, Any]]) -> dict[str, Any]:
    per_fault: dict[str, dict[str, Any]] = {}
    for fault in FAULT_ORDER:
        rs = [
            r
            for r in runs
            if r["kind"] == "single" and r["injections"] and r["injections"][0]["fault"] == fault
        ]
        detect = [
            o["opened_after_s"] for r in rs for o in r["incidents"] if o["matched_fault"] == fault
        ]
        detected = sum(any(o["matched_fault"] == fault for o in r["incidents"]) for r in rs)
        correct = [
            o["hypothesis_after_s"]
            for r in rs
            for o in r["incidents"]
            if o["matched_fault"] == fault and o.get("hypothesis_after_s") is not None
        ]
        per_fault[fault] = {
            "runs": len(rs),
            "detected": detected / len(rs) if rs else None,
            "grouping": sum(r["grouping_correct"] for r in rs) / len(rs) if rs else None,
            "time_to_incident_p50": median(detect) if detect else None,
            "time_to_incident_p90": _p(detect, 0.9),
            "time_to_correct_p50": median(correct) if correct else None,
        }
    obs = [o for r in runs for o in r["incidents"] if o.get("investigation_status")]
    tokens = [o["tokens"] for o in obs if o.get("tokens")]
    calls = [o["llm_calls"] for o in obs if o.get("llm_calls")]
    kinds: dict[str, dict[str, float]] = {}
    for kind in ("single", "concurrent", "decoy_deploy", "noise"):
        ks = [r for r in runs if r["kind"] == kind]
        if ks:
            kinds[kind] = {
                "runs": len(ks),
                "grouping": sum(r["grouping_correct"] for r in ks) / len(ks),
            }
    return {
        "runs": len(runs),
        "incidents": sum(len(r["incidents"]) for r in runs),
        "goldens": sum(1 for r in runs for o in r["incidents"] if o.get("golden")),
        "errored_runs": sum(1 for r in runs if r["errors"]),
        "per_fault": per_fault,
        "by_kind": kinds,
        "investigations_with_llm": len(tokens),
        "avg_tokens": sum(tokens) / len(tokens) if tokens else None,
        "avg_llm_calls": sum(calls) / len(calls) if calls else None,
    }


def bar_chart(
    title: str, labels: list[str], series: dict[str, list[float | None]], unit: str
) -> str:
    """Grouped horizontal bars; None values are drawn as 'n/a'."""
    colors = ["#3b5bdb", "#e8590c", "#2f9e44"]
    row_h, bar_h, left, width = 34, 12, 150, 640
    max_v = max([v for vs in series.values() for v in vs if v is not None] or [1.0]) or 1.0
    if unit == "%":
        max_v = 1.0
    height = 60 + row_h * len(labels)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width + 40} {height}" '
        f'font-family="system-ui, sans-serif" font-size="12">',
        f'<text x="10" y="20" font-size="14" font-weight="600">{escape(title)}</text>',
    ]
    for i, name in enumerate(series):
        out.append(
            f'<rect x="{left + i * 150}" y="30" width="10" height="10" fill="{colors[i % 3]}"/>'
        )
        out.append(f'<text x="{left + i * 150 + 16}" y="39">{escape(name)}</text>')
    for r, label in enumerate(labels):
        y = 55 + r * row_h
        out.append(f'<text x="{left - 8}" y="{y + bar_h}" text-anchor="end">{escape(label)}</text>')
        for i, (name, values) in enumerate(series.items()):
            v = values[r]
            by = y + i * (bar_h + 2)
            if v is None:
                out.append(f'<text x="{left + 4}" y="{by + 10}" fill="#868e96">n/a</text>')
                continue
            w = (width - left) * (v / max_v)
            text = f"{v:.0%}" if unit == "%" else f"{v:.0f}{unit}"
            out.append(
                f'<rect x="{left}" y="{by}" width="{w:.1f}" height="{bar_h}"'
                f' fill="{colors[i % 3]}">'
                f"<title>{escape(name)}: {text}</title></rect>"
            )
            out.append(f'<text x="{left + w + 4:.1f}" y="{by + 10}">{text}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def write_report(runs: list[dict[str, Any]], evals: dict[str, Any] | None, out_dir: Path) -> Path:
    m = run_metrics(runs)
    per_eval = (evals or {}).get("per_fault", {})
    charts = out_dir / "charts"
    charts.mkdir(parents=True, exist_ok=True)
    faults = [f for f in FAULT_ORDER if m["per_fault"][f]["runs"] or f in per_eval]
    (charts / "top1-by-fault.svg").write_text(
        bar_chart(
            "Root cause ranked #1, by fault",
            faults,
            {
                "Baseline (rules)": [per_eval.get(f, {}).get("baseline_top1") for f in faults],
                "AI investigator": [per_eval.get(f, {}).get("ai_top1") for f in faults],
            },
            "%",
        )
    )
    (charts / "time-to-incident.svg").write_text(
        bar_chart(
            "Fault injected → incident opened (median seconds)",
            faults,
            {"p50": [m["per_fault"][f]["time_to_incident_p50"] for f in faults]},
            " s",
        )
    )
    ai = (evals or {}).get("ai")
    base = (evals or {}).get("baseline") or {}
    lines = [
        "# Faultline benchmark",
        "",
        "_Generated by `chaoslab report` from Chaos Lab captures (`benchmark-data` branch) and",
        "`faultline-eval` results. Do not edit by hand._",
        "",
        "## Dataset",
        "",
        f"- **Capture runs:** {m['runs']} ({m['errored_runs']} with errors)",
        f"- **Incidents observed:** {m['incidents']}; **frozen as goldens:** {m['goldens']}",
        f"- **Eval goldens** (captured + synthetic): {(evals or {}).get('goldens', 0)}",
        "",
        "## Root-cause accuracy",
        "",
        f"- **Baseline (rules, no LLM):** top-1 {_pct(base.get('top1'))},"
        f" top-3 {_pct(base.get('top3'))}",
    ]
    if isinstance(ai, dict):
        lines += [
            f"- **AI investigator:** top-1 {_pct(ai['top1'])}, top-3 {_pct(ai['top3'])} on "
            f"{(evals or {}).get('ai_scored')} goldens;"
            f" citations valid {_pct(ai['citations_valid'])}",
            f"- **Cost:** {ai['avg_llm_calls']:.1f} LLM calls and"
            f" {ai['avg_tokens']:.0f} tokens per incident",
        ]
    else:
        lines.append("- **AI investigator:** pending: no recorded model responses yet (issue #70)")
    lines += [
        "",
        "![Root cause ranked #1 by fault](charts/top1-by-fault.svg)",
        "",
        "## Detection and grouping",
        "",
        "| Fault | Runs | Detected | Grouped correctly | Time to incident p50 / p90"
        " | Time to correct #1 p50 |",
        "|---|---|---|---|---|---|",
    ]
    for f in FAULT_ORDER:
        pf = m["per_fault"][f]
        lines.append(
            f"| {f} | {pf['runs']} | {_pct(pf['detected'])} | {_pct(pf['grouping'])} | "
            f"{_secs(pf['time_to_incident_p50'])} / {_secs(pf['time_to_incident_p90'])} | "
            f"{_secs(pf['time_to_correct_p50'])} |"
        )
    lines += ["", "| Scenario kind | Runs | Grouping correct |", "|---|---|---|"]
    for kind, k in m["by_kind"].items():
        lines.append(f"| {kind} | {k['runs']:.0f} | {_pct(k['grouping'])} |")
    lines += [
        "",
        "Grouping is correct when each injected fault produced exactly one incident, nothing",
        "unexplained opened, and noise runs opened none.",
        "",
        "![Time to incident](charts/time-to-incident.svg)",
        "",
    ]
    path = out_dir / "benchmark.md"
    path.write_text("\n".join(lines))
    (out_dir / "benchmark-results.json").write_text(json.dumps(evals or {}, indent=1) + "\n")
    return path

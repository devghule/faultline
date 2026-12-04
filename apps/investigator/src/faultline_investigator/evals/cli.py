"""faultline-eval: score the investigator and the rule-based baseline on golden incidents.

  faultline-eval run --mode replay   # offline, from recorded cassettes (CI)
  faultline-eval run --mode record   # live providers, writes cassettes (needs API keys)
  faultline-eval run --mode live     # live providers, nothing written

Gate (ADR 0009), applied only to goldens the AI was scored on:
  AI top-3 >= baseline top-3 on the same goldens; no drop of more than 5 points against
  --previous; 100% valid citations; no injected decoy blamed.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

from faultline_investigator.evals.golden import Golden, load_goldens
from faultline_investigator.evals.runner import (
    Report,
    Row,
    cassette_path,
    run_golden,
    score_baseline,
)
from faultline_investigator.llm.config import LLMSettings, build_providers

MAX_REGRESSION = 0.05


def _settings(mode: str, cassette: Path) -> LLMSettings:
    env = os.environ.get
    return LLMSettings(
        provider_order=env("LLM_PROVIDER_ORDER", "gemini,groq,openrouter"),
        gemini_api_key=env("GEMINI_API_KEY", ""),
        groq_api_key=env("GROQ_API_KEY", ""),
        openrouter_api_key=env("OPENROUTER_API_KEY", ""),
        gemini_model=env("GEMINI_MODEL", "gemini-2.5-flash"),
        groq_model=env("GROQ_MODEL", "llama-3.3-70b-versatile"),
        openrouter_model=env("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free"),
        mode=mode,
        cassette_path=str(cassette) if mode != "live" else None,
    )


def load_all(dirs: list[str], only: list[str] | None) -> list[Golden]:
    goldens: list[Golden] = []
    for d in dirs:
        if Path(d).is_dir():
            goldens += load_goldens(Path(d))
    return [g for g in goldens if not only or g.name in only]


async def run(args: argparse.Namespace, goldens: list[Golden]) -> tuple[int, Report]:
    report = Report()
    async with httpx.AsyncClient(timeout=60) as http:
        for golden in goldens:
            row = Row(golden.name, golden.fault, golden.source, score_baseline(golden))
            report.rows.append(row)
            path = cassette_path(Path(args.cassettes), golden)
            if args.mode == "replay" and not path.exists():
                continue
            providers = build_providers(_settings(args.mode, path), http)
            if not providers:
                print(
                    "no provider configured: set GEMINI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY"
                )
                return 2, report
            row.ai = await run_golden(golden, providers)
            print(
                f"{golden.name}: ai top1={row.ai.top1} top3={row.ai.top3}"
                f" baseline top1={row.baseline.top1}"
            )
    return 0, report


def gate(summary: dict[str, Any], previous: dict[str, Any] | None) -> list[str]:
    ai = summary.get("ai")
    if not isinstance(ai, dict):
        return []  # nothing recorded yet: AI is pending, nothing to gate
    failures = []
    same = summary["baseline_on_ai_subset"]
    if ai["top3"] < same["top3"]:
        failures.append(f"AI top-3 {ai['top3']:.0%} is below the baseline's {same['top3']:.0%}")
    if ai["citations_valid"] < 1.0:
        failures.append("invalid citations")
    if ai["decoys_blamed"]:
        failures.append(f"blamed an injected decoy in {ai['decoys_blamed']} incidents")
    prev_ai = (previous or {}).get("ai")
    if isinstance(prev_ai, dict) and ai["top3"] < prev_ai["top3"] - MAX_REGRESSION:
        failures.append(f"AI top-3 dropped from {prev_ai['top3']:.0%} to {ai['top3']:.0%}")
    return failures


def finish(args: argparse.Namespace, report: Report) -> int:
    md = report.markdown(args.mode)
    summary = report.summary()
    print(md)
    if args.report:
        Path(args.report).write_text(md)
    if args.results_out:
        Path(args.results_out).write_text(json.dumps(summary, indent=1) + "\n")
    if step := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step, "a") as f:
            f.write(md)
    previous = None
    if args.previous and Path(args.previous).exists():
        previous = json.loads(Path(args.previous).read_text())
    failures = gate(summary, previous)
    if failures:
        print("EVAL GATE FAILED: " + "; ".join(failures))
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="faultline-eval")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mode", choices=["replay", "record", "live"], default="replay")
    r.add_argument("--goldens", nargs="+", default=["evals/goldens"])
    r.add_argument("--cassettes", default="evals/cassettes")
    r.add_argument("--previous", help="results JSON of the last accepted run (regression check)")
    r.add_argument("--results-out", help="write the summary JSON here")
    r.add_argument("--report")
    r.add_argument("--only", nargs="*")
    args = parser.parse_args()
    goldens = load_all(args.goldens, args.only)
    code, report = asyncio.run(run(args, goldens))
    sys.exit(code if code else finish(args, report))


if __name__ == "__main__":
    main()

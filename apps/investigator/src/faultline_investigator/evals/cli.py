"""faultline-eval: score the investigator and the rule-based baseline on golden incidents.

  faultline-eval run --mode replay   # offline, from recorded cassettes (CI)
  faultline-eval run --mode record   # live providers, writes cassettes (needs API keys)
  faultline-eval run --mode record --max-new 60   # record up to 60 goldens not recorded yet
  faultline-eval run --mode live     # live providers, nothing written

Gate (ADR 0009), applied only to goldens the AI was scored on:
  AI top-3 >= baseline top-3 on the same goldens; no drop of more than 5 points against
  --previous; 100% valid citations; no injected decoy blamed.

Record mode respects free-tier limits (ADR 0012): goldens that already have a cassette are
replayed, not re-recorded; at most --max-new new ones are recorded, in a balanced order; a
run that failed because every provider was rate limited is discarded (never recorded as a
wrong answer); recording stops after a few such runs in a row (daily quota used up).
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
    provider_failure,
    recording_order,
    run_golden,
    score_baseline,
)
from faultline_investigator.llm.cassette import Cassette
from faultline_investigator.llm.config import LLMSettings, build_providers, recording
from faultline_investigator.llm.types import Provider

MAX_REGRESSION = 0.05
# In record mode, wait this long per call when every provider is rate limited.
RATE_LIMIT_WAIT_S = 180.0
# Stop recording after this many goldens in a row failed on provider limits.
STOP_AFTER_PROVIDER_FAILURES = 3


def _settings(mode: str, cassette: Path | None) -> LLMSettings:
    env = os.environ.get
    return LLMSettings(
        provider_order=env("LLM_PROVIDER_ORDER", "gemini,groq,github,openrouter"),
        gemini_api_key=env("GEMINI_API_KEY", ""),
        groq_api_key=env("GROQ_API_KEY", ""),
        openrouter_api_key=env("OPENROUTER_API_KEY", ""),
        gemini_model=env("GEMINI_MODEL", "gemini-2.5-flash"),
        groq_model=env("GROQ_MODEL", "llama-3.3-70b-versatile"),
        openrouter_model=env("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free"),
        github_models_token=env("GITHUB_MODELS_TOKEN", ""),
        github_model=env("GITHUB_MODEL", "openai/gpt-4.1-mini"),
        mode=mode,
        cassette_path=str(cassette) if cassette is not None and mode != "live" else None,
    )


def load_all(dirs: list[str], only: list[str] | None) -> list[Golden]:
    goldens: list[Golden] = []
    for d in dirs:
        if Path(d).is_dir():
            goldens += load_goldens(Path(d))
    return [g for g in goldens if not only or g.name in only]


NO_PROVIDER = (
    "no provider configured: set GEMINI_API_KEY, GROQ_API_KEY, GITHUB_MODELS_TOKEN"
    " or OPENROUTER_API_KEY"
)


async def run(args: argparse.Namespace, goldens: list[Golden]) -> tuple[int, Report]:
    if args.mode == "record":
        return await run_record(args, goldens)
    report = Report()
    async with httpx.AsyncClient(timeout=60) as http:
        live: list[Provider] | None = None
        if args.mode == "live":
            live = build_providers(_settings("live", None), http)  # shared: pacing state
            if not live:
                print(NO_PROVIDER)
                return 2, report
        for golden in goldens:
            row = Row(golden.name, golden.fault, golden.source, score_baseline(golden))
            report.rows.append(row)
            path = cassette_path(Path(args.cassettes), golden)
            if live is None:
                if not path.exists():
                    continue
                providers = build_providers(_settings("replay", path), http)
                row.ai = await run_golden(golden, providers)
            else:
                row.ai = await run_golden(golden, live, rate_limit_wait_s=RATE_LIMIT_WAIT_S)
            _print_row(golden, row)
    return 0, report


async def run_record(args: argparse.Namespace, goldens: list[Golden]) -> tuple[int, Report]:
    report = Report()
    recorded = discarded = streak = 0
    stopped = False
    async with httpx.AsyncClient(timeout=60) as http:
        live = build_providers(_settings("live", None), http)  # shared: pacing state
        if not live:
            print(NO_PROVIDER)
            return 2, report
        for golden in recording_order(goldens):
            row = Row(golden.name, golden.fault, golden.source, score_baseline(golden))
            report.rows.append(row)
            path = cassette_path(Path(args.cassettes), golden)
            if path.exists():  # recorded on an earlier run: replay, spend nothing
                row.ai = await run_golden(golden, build_providers(_settings("replay", path), http))
                continue
            if stopped or (args.max_new is not None and recorded >= args.max_new):
                continue
            providers = recording(live, Cassette(path))
            score = await run_golden(golden, providers, rate_limit_wait_s=RATE_LIMIT_WAIT_S)
            if provider_failure(score):
                path.unlink(missing_ok=True)  # never keep a half-recorded run
                discarded += 1
                streak += 1
                print(f"{golden.name}: discarded (provider limits): {score.error}")
                if streak >= STOP_AFTER_PROVIDER_FAILURES:
                    stopped = True
                    print("providers look out of quota for today; stopping new recordings")
                continue
            streak = 0
            recorded += 1
            row.ai = score
            _print_row(golden, row)
    print(f"recorded {recorded} new goldens, discarded {discarded}")
    return 0, report


def _print_row(golden: Golden, row: Row) -> None:
    if row.ai is not None:
        print(
            f"{golden.name}: ai top1={row.ai.top1} top3={row.ai.top3}"
            f" baseline top1={row.baseline.top1}"
        )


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
    r.add_argument(
        "--max-new",
        type=int,
        help="record mode: record at most this many goldens that have no cassette yet",
    )
    args = parser.parse_args()
    goldens = load_all(args.goldens, args.only)
    code, report = asyncio.run(run(args, goldens))
    sys.exit(code if code else finish(args, report))


if __name__ == "__main__":
    main()

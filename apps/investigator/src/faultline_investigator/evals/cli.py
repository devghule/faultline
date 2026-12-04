"""faultline-eval: run the investigator over golden incidents.

faultline-eval run --mode replay   # offline, from recorded cassettes (CI)
faultline-eval run --mode record   # live providers, writes cassettes (needs API keys)
faultline-eval run --mode live     # live providers, nothing written
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

import httpx

from faultline_investigator.evals.golden import load_goldens
from faultline_investigator.evals.runner import Report, cassette_path, run_golden
from faultline_investigator.llm.config import LLMSettings, build_providers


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


async def run(args: argparse.Namespace) -> tuple[int, Report | None]:
    goldens = load_goldens(Path(args.goldens))
    if args.only:
        goldens = [g for g in goldens if g.name in args.only]
    report = Report()
    async with httpx.AsyncClient(timeout=60) as http:
        for golden in goldens:
            path = cassette_path(Path(args.cassettes), golden)
            if args.mode == "replay" and not path.exists():
                report.skipped.append(golden.name)
                continue
            providers = build_providers(_settings(args.mode, path), http)
            if not providers:
                print(
                    "no provider configured: set GEMINI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY"
                )
                return 2, None
            score = await run_golden(golden, providers)
            report.scores.append(score)
            print(
                f"{golden.name}: top1={score.top1} top3={score.top3} status={score.status}",
                flush=True,
            )
    return 0, report


def finish(args: argparse.Namespace, report: Report) -> int:
    md = report.markdown(args.mode)
    print(md)
    if args.report:
        Path(args.report).write_text(md)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(md)
    if not report.scores:
        return 0
    failed = []
    if report.rate("top3") < args.min_top3:
        failed.append(f"top-3 {report.rate('top3'):.0%} < {args.min_top3:.0%}")
    if report.rate("citations_valid") < 1.0:
        failed.append("invalid citations")
    if any(s.forbidden_blamed for s in report.scores):
        failed.append("blamed an injected decoy")
    if failed:
        print("EVAL FAILED: " + "; ".join(failed))
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="faultline-eval")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mode", choices=["replay", "record", "live"], default="replay")
    r.add_argument("--goldens", default="evals/goldens")
    r.add_argument("--cassettes", default="evals/cassettes")
    r.add_argument("--report")
    r.add_argument("--only", nargs="*")
    r.add_argument("--min-top3", type=float, default=0.8)
    args = parser.parse_args()
    code, report = asyncio.run(run(args))
    sys.exit(code if report is None else finish(args, report))


if __name__ == "__main__":
    main()

"""chaoslab: plan and run Chaos Lab captures (ADR 0009).

chaoslab plan --count 20 --seed 7              # show what would run
chaoslab run --count 20 --seed 7 --out out/    # needs the full stack running
"""

import argparse
import asyncio
import json
import logging
import os
import random
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

from faultline_chaoslab.catalog import FAULTS, Injection, plan
from faultline_chaoslab.lab import Lab, LabConfig


def _cmd_plan(args: argparse.Namespace) -> int:
    for s in plan(args.count, args.seed, args.duration, args.backend):
        faults = ", ".join(f"{i.fault}@{i.target}" for i in s.injections) or "-"
        decoy = f"  + decoy deploy {s.decoy_deploy}" if s.decoy_deploy else ""
        print(f"{s.id}  {s.kind:<13} {faults}{decoy}")
    return 0


async def _run(args: argparse.Namespace, out: Path, repo_root: Path) -> int:
    cfg = lab_config(args.backend, repo_root)
    deadline = time.monotonic() + args.max_minutes * 60
    scenarios = plan(args.count, args.seed, args.duration, args.backend)
    async with httpx.AsyncClient(timeout=30, headers=faultline_auth()) as http:
        lab = Lab(cfg, http)
        for i, scenario in enumerate(scenarios, 1):
            if time.monotonic() > deadline:
                logging.warning("time budget reached after %d scenarios", i - 1)
                break
            try:
                rec = await lab.run(scenario, out)
            except (httpx.HTTPError, TimeoutError, RuntimeError) as exc:
                # One bad scenario must not end the batch: record it and move on.
                logging.error("%s skipped: %s", scenario.id, exc)
                skipped = {
                    "scenario_id": scenario.id,
                    "kind": scenario.kind,
                    "skipped": str(exc)[:300],
                }
                with (out / "skipped.jsonl").open("a") as f:
                    f.write(json.dumps(skipped) + "\n")
                continue
            print(
                json.dumps(
                    {
                        "n": i,
                        "id": rec.scenario_id,
                        "kind": rec.kind,
                        "incidents": len(rec.incidents),
                        "grouping_correct": rec.grouping_correct,
                        "errors": rec.errors,
                    }
                ),
                flush=True,
            )
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scenarios = plan(args.count, args.seed, args.duration, args.backend)
    (out / "plan.json").write_text(json.dumps([asdict(s) for s in scenarios], indent=1))
    return asyncio.run(_run(args, out, Path(args.repo_root).resolve()))


def faultline_auth() -> dict[str, str]:
    """Bearer token for Faultline's API when it requires sign-in (in-cluster runs)."""
    token = os.environ.get("FAULTLINE_TOKEN", "")
    return {"Authorization": f"Bearer {token}"} if token else {}


def lab_config(backend: str, repo_root: Path) -> LabConfig:
    """compose: localhost ports; k8s: cluster DNS. Environment variables override URLs."""
    overrides: dict[str, Any] = {
        key: os.environ[env]
        for key, env in (
            ("faultline_url", "FAULTLINE_URL"),
            ("prometheus_url", "PROMETHEUS_URL"),
            ("toxiproxy_url", "TOXIPROXY_URL"),
            ("chaos_token", "CHAOS_TOKEN"),
            ("service_url_template", "SERVICE_URL_TEMPLATE"),
        )
        if env in os.environ
    }
    if backend == "k8s":
        return LabConfig.for_k8s(repo_root=repo_root, **overrides)
    return LabConfig(repo_root=repo_root, **overrides)


async def _inject(args: argparse.Namespace) -> int:
    """Apply one fault for --duration seconds, then stop it (a quick manual or CI check)."""
    spec = FAULTS[args.fault]
    inj = spec.sample(random.Random(args.seed), args.duration)
    if args.target:
        inj = Injection(**{**inj.__dict__, "target": args.target})
    async with httpx.AsyncClient(timeout=30) as http:
        lab = Lab(lab_config(args.backend, args.repo_root), http)
        handle = await lab.inject(inj)
        print(
            json.dumps({"injected": inj.fault, "target": inj.target, "params": inj.params}),
            flush=True,
        )
        try:
            await asyncio.sleep(args.duration)
        finally:
            await lab.stop(inj, handle)
    print(json.dumps({"stopped": inj.fault}))
    return 0


def _cmd_inject(args: argparse.Namespace) -> int:
    args.repo_root = Path(args.repo_root).resolve()
    return asyncio.run(_inject(args))


def _cmd_report(args: argparse.Namespace) -> int:
    from faultline_chaoslab.report import load_runs, write_report

    runs = load_runs(Path(args.runs))
    evals = json.loads(Path(args.eval_results).read_text()) if args.eval_results else None
    path = write_report(runs, evals, Path(args.out))
    print(f"wrote {path} from {len(runs)} runs")
    return 0


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="chaoslab")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        p = sub.add_parser(name)
        p.add_argument("--backend", choices=["compose", "k8s"], default="compose")
        p.add_argument("--count", type=int, default=20)
        p.add_argument("--seed", type=int, default=1)
        p.add_argument("--duration", type=int, default=240, help="fault duration in seconds")
        if name == "run":
            p.add_argument("--out", default="chaos-lab/out")
            p.add_argument("--repo-root", default=".")
            p.add_argument(
                "--max-minutes", type=int, default=330, help="stop starting new runs after this"
            )
    ip = sub.add_parser("inject")
    ip.add_argument("fault", choices=sorted(FAULTS))
    ip.add_argument("--target")
    ip.add_argument("--duration", type=int, default=120)
    ip.add_argument("--seed", type=int, default=1)
    ip.add_argument("--backend", choices=["compose", "k8s"], default="compose")
    ip.add_argument("--repo-root", default=".")
    rp = sub.add_parser("report")
    rp.add_argument("--runs", required=True, help="directory of runs/*.jsonl (benchmark-data)")
    rp.add_argument("--eval-results", help="summary JSON from faultline-eval --results-out")
    rp.add_argument("--out", default="docs/evals")
    args = parser.parse_args()
    commands = {"plan": _cmd_plan, "run": _cmd_run, "report": _cmd_report, "inject": _cmd_inject}
    sys.exit(commands[args.cmd](args))


if __name__ == "__main__":
    main()

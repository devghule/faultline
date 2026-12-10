"""Run goldens through the real investigator graph and score the results."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from faultline_investigator.evals.golden import Golden
from faultline_investigator.graph import Investigator
from faultline_investigator.llm import Budget, LLMClient
from faultline_investigator.llm.types import Provider
from faultline_investigator.models import EvidenceItem, InvestigationResult, ToolQuery


class FrozenTools:
    """Replays a golden's tool results; unknown queries return nothing (like empty data)."""

    def __init__(self, golden: Golden) -> None:
        self.golden = golden
        self.calls: list[ToolQuery] = []

    async def run(self, query: ToolQuery) -> list[EvidenceItem]:
        self.calls.append(query)
        for r in self.golden.tool_results:
            q = r.query
            if (
                q.tool == query.tool
                and q.service == query.service
                and (q.tool != "metric_window" or q.metric == query.metric)
            ):
                return r.evidence
        return []


@dataclass
class Score:
    golden: str
    fault: str
    status: str
    top1: bool
    top3: bool
    forbidden_blamed: bool
    citations_valid: bool
    dropped: int
    top_hypothesis: str | None
    llm_calls: int
    tokens: int
    error: str | None = None


def score(golden: Golden, result: InvestigationResult, known_ids: set[str]) -> Score:
    exp = golden.expected

    def hit(i: int) -> bool:
        h = result.hypotheses[i]
        return h.service in exp.services and h.category in exp.categories

    n = len(result.hypotheses)
    top = result.hypotheses[0] if n else None
    return Score(
        golden=golden.name,
        fault=golden.fault,
        status=result.status,
        top1=n > 0 and hit(0),
        top3=any(hit(i) for i in range(min(3, n))),
        forbidden_blamed=any(h.service in exp.forbidden_services for h in result.hypotheses),
        citations_valid=all(set(h.evidence_ids) <= known_ids for h in result.hypotheses),
        dropped=len(result.dropped),
        top_hypothesis=f"{top.service} / {top.category.value}: {top.title}" if top else None,
        llm_calls=result.usage.get("llm_calls", 0),
        tokens=result.usage.get("tokens", 0),
        error=result.error,
    )


async def run_golden(
    golden: Golden, providers: list[Provider], *, rate_limit_wait_s: float = 0.0
) -> Score:
    tools = FrozenTools(golden)
    client = LLMClient(
        providers, budget=Budget(max_daily_tokens=10**9), rate_limit_wait_s=rate_limit_wait_s
    )
    result = await Investigator(client, tools).run(golden.context)
    known = {e.id for e in golden.context.evidence} | {
        e.id for r in golden.tool_results for e in r.evidence
    }
    return score(golden, result, known)


def score_baseline(golden: Golden) -> Score:
    from faultline_investigator.evals.baseline import rank
    from faultline_investigator.models import InvestigationResult

    hyps = rank(golden.context)
    result = InvestigationResult(status="succeeded" if hyps else "failed", hypotheses=hyps)
    known = {e.id for e in golden.context.evidence}
    return score(golden, result, known)


@dataclass
class Row:
    golden: str
    fault: str
    source: str
    baseline: Score
    ai: Score | None = None


@dataclass
class Report:
    rows: list[Row] = field(default_factory=list)

    def scored(self) -> list[Row]:
        return [r for r in self.rows if r.ai is not None]

    @staticmethod
    def _rate(scores: list[Score], attr: str) -> float:
        return sum(getattr(s, attr) for s in scores) / len(scores) if scores else 0.0

    def summary(self) -> dict[str, Any]:
        ai_rows = self.scored()
        ai = [r.ai for r in ai_rows if r.ai is not None]
        base_all = [r.baseline for r in self.rows]
        base_same = [r.baseline for r in ai_rows]
        return {
            "goldens": len(self.rows),
            "ai_scored": len(ai),
            "baseline": {
                "top1": self._rate(base_all, "top1"),
                "top3": self._rate(base_all, "top3"),
            },
            "baseline_on_ai_subset": {
                "top1": self._rate(base_same, "top1"),
                "top3": self._rate(base_same, "top3"),
            },
            "ai": None
            if not ai
            else {
                "top1": self._rate(ai, "top1"),
                "top3": self._rate(ai, "top3"),
                "citations_valid": self._rate(ai, "citations_valid"),
                "decoys_blamed": sum(s.forbidden_blamed for s in ai),
                "avg_llm_calls": sum(s.llm_calls for s in ai) / len(ai),
                "avg_tokens": sum(s.tokens for s in ai) / len(ai),
            },
            "per_fault": self.per_fault(),
        }

    def per_fault(self) -> dict[str, dict[str, float | int | None]]:
        out: dict[str, dict[str, float | int | None]] = {}
        for fault in sorted({r.fault for r in self.rows}):
            rows = [r for r in self.rows if r.fault == fault]
            ai = [r.ai for r in rows if r.ai is not None]
            out[fault] = {
                "n": len(rows),
                "baseline_top1": self._rate([r.baseline for r in rows], "top1"),
                "baseline_top3": self._rate([r.baseline for r in rows], "top3"),
                "ai_n": len(ai),
                "ai_top1": self._rate(ai, "top1") if ai else None,
                "ai_top3": self._rate(ai, "top3") if ai else None,
            }
        return out

    def markdown(self, mode: str) -> str:
        sm = self.summary()
        base = sm["baseline"]
        lines = [
            f"### Investigator eval ({mode})",
            "",
            f"Goldens: {sm['goldens']}; AI scored (recorded cassettes): {sm['ai_scored']}",
            "",
            f"- **Baseline (rules, all goldens):** top-1 {base['top1']:.0%},"
            f" top-3 {base['top3']:.0%}",
        ]
        ai = sm["ai"]
        if isinstance(ai, dict):
            same = sm["baseline_on_ai_subset"]
            lines += [
                f"- **AI:** top-1 {ai['top1']:.0%}, top-3 {ai['top3']:.0%} "
                f"(baseline on the same goldens: {same['top1']:.0%} / {same['top3']:.0%})",
                f"- **Citations valid:** {ai['citations_valid']:.0%};"
                f" decoys blamed: {ai['decoys_blamed']}",
                f"- **Cost:** {ai['avg_llm_calls']:.1f} LLM calls,"
                f" {ai['avg_tokens']:.0f} tokens per incident",
            ]
        else:
            lines.append("- **AI:** pending (no recorded cassettes; see issue #70)")
        lines += [
            "",
            "| Fault | Goldens | Baseline top-1 | Baseline top-3 | AI top-1 | AI top-3 |",
            "|---|---|---|---|---|---|",
        ]
        for fault, f in self.per_fault().items():

            def pct(v: float | int | None) -> str:
                return "-" if v is None else f"{v:.0%}"

            lines.append(
                f"| {fault} | {f['n']} | {pct(f['baseline_top1'])} | {pct(f['baseline_top3'])} | "
                f"{pct(f['ai_top1'])} | {pct(f['ai_top3'])} |"
            )
        return "\n".join(lines) + "\n"


def cassette_path(cassettes: Path, golden: Golden) -> Path:
    return cassettes / f"{golden.name}.json"


def provider_failure(s: Score) -> bool:
    """The run hit provider limits or outages, so it says nothing about the AI."""
    return bool(s.error) and (
        "all providers failed" in (s.error or "") or "no provider configured" in (s.error or "")
    )


def recording_order(goldens: list[Golden]) -> list[Golden]:
    """Synthetic goldens first, then captures interleaved across faults.

    Any prefix is a balanced sample, so a run that records only N new goldens still
    covers every fault. The order is stable across runs (sorted by a hash of the name).
    """
    import hashlib
    from itertools import zip_longest

    def key(g: Golden) -> str:
        return hashlib.sha256(g.name.encode()).hexdigest()

    synthetic = sorted((g for g in goldens if g.source == "synthetic"), key=key)
    by_fault: dict[str, list[Golden]] = {}
    for g in sorted((g for g in goldens if g.source != "synthetic"), key=key):
        by_fault.setdefault(g.fault, []).append(g)
    lanes = [by_fault[f] for f in sorted(by_fault)]
    mixed = [g for row in zip_longest(*lanes) for g in row if g is not None]
    return synthetic + mixed

"""Run goldens through the real investigator graph and score the results."""

from dataclasses import dataclass, field
from pathlib import Path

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


async def run_golden(golden: Golden, providers: list[Provider]) -> Score:
    tools = FrozenTools(golden)
    client = LLMClient(providers, budget=Budget(max_daily_tokens=10**9))
    result = await Investigator(client, tools).run(golden.context)
    known = {e.id for e in golden.context.evidence} | {
        e.id for r in golden.tool_results for e in r.evidence
    }
    return score(golden, result, known)


@dataclass
class Report:
    scores: list[Score] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def rate(self, attr: str) -> float:
        return sum(getattr(s, attr) for s in self.scores) / len(self.scores) if self.scores else 0.0

    def markdown(self, mode: str) -> str:
        lines = [
            f"### Investigator eval ({mode})",
            "",
            f"Goldens scored: {len(self.scores)}; skipped (no cassette): {len(self.skipped)}",
            "",
        ]
        if self.scores:
            lines += [
                f"- **Top-1 hit rate:** {self.rate('top1'):.0%}",
                f"- **Top-3 hit rate:** {self.rate('top3'):.0%}",
                f"- **Citations valid:** {self.rate('citations_valid'):.0%}",
                f"- **Blamed an injected decoy:** {sum(s.forbidden_blamed for s in self.scores)}",
                "",
                "| Golden | Fault | Status | Top-1 | Top-3 | Top hypothesis | Calls | Tokens |",
                "|---|---|---|---|---|---|---|---|",
            ]
            for s in self.scores:
                lines.append(
                    f"| {s.golden} | {s.fault} | {s.status} | {'✅' if s.top1 else '❌'} | "
                    f"{'✅' if s.top3 else '❌'} | {s.top_hypothesis or s.error or '-'} | "
                    f"{s.llm_calls} | {s.tokens} |"
                )
        if self.skipped:
            lines += ["", "Not recorded yet: " + ", ".join(self.skipped)]
        return "\n".join(lines) + "\n"


def cassette_path(cassettes: Path, golden: Golden) -> Path:
    return cassettes / f"{golden.name}.json"

import json
import re
from collections.abc import Callable
from pathlib import Path

from faultline_investigator.evals.golden import Golden, load_goldens
from faultline_investigator.evals.runner import Report, run_golden
from faultline_investigator.llm import LLMRequest
from faultline_investigator.llm.cassette import Cassette, RecordingProvider, ReplayProvider
from faultline_investigator.llm.fake import FakeProvider

GOLDENS = Path(__file__).resolve().parents[3] / "evals" / "goldens"


def scripted(golden: Golden, *, correct: bool) -> Callable[[LLMRequest], str]:
    def respond(request: LLMRequest) -> str:
        if request.purpose == "triage":
            return json.dumps(
                {
                    "summary": "s",
                    "suspect_services": golden.context.services,
                    "queries": [
                        {"tool": r.query.tool, "service": r.query.service, "metric": r.query.metric}
                        for r in golden.tool_results
                    ],
                }
            )
        match = re.search(r"valid_evidence_ids: (\[.*?\])", request.messages[1].content)
        assert match is not None
        ids = json.loads(match.group(1))
        exp = golden.expected
        service = exp.services[0] if correct else "order-service"
        category = exp.categories[0].value if correct else "capacity"
        return json.dumps(
            {
                "hypotheses": [
                    {
                        "title": "t",
                        "service": service,
                        "category": category,
                        "confidence": 0.8,
                        "evidence_ids": ids[:3],
                        "reasoning": "r",
                        "next_checks": [],
                    }
                ]
            }
        )

    return respond


def test_all_goldens_are_valid_and_cover_the_core_faults() -> None:
    goldens = load_goldens(GOLDENS)
    assert {g.fault for g in goldens} >= {
        "latency",
        "error_rate",
        "slow_query",
        "pool_exhaustion",
        "upstream_timeout",
    }
    for g in goldens:
        ids = [e.id for e in g.context.evidence] + [
            e.id for r in g.tool_results for e in r.evidence
        ]
        assert len(ids) == len(set(ids)), g.name
        # Ground-truth isolation: no golden names the injected fault in its telemetry.
        text = json.dumps([e.summary for e in g.context.evidence]).lower()
        assert "chaos" not in text
        assert "fault" not in text


async def test_harness_scores_right_and_wrong_answers() -> None:
    report_ok, report_bad = Report(), Report()
    for g in load_goldens(GOLDENS):
        report_ok.scores.append(await run_golden(g, [FakeProvider(scripted(g, correct=True))]))
        report_bad.scores.append(await run_golden(g, [FakeProvider(scripted(g, correct=False))]))
    assert report_ok.rate("top1") == 1.0
    assert report_ok.rate("citations_valid") == 1.0
    assert report_bad.rate("top3") == 0.0
    assert "Top-1 hit rate:** 100%" in report_ok.markdown("test")


async def test_record_then_replay_gives_identical_scores(tmp_path: Path) -> None:
    g = next(g for g in load_goldens(GOLDENS) if g.name == "pool-exhaustion-payment")
    cassette = tmp_path / f"{g.name}.json"
    recorded = await run_golden(
        g,
        [
            RecordingProvider(
                FakeProvider(scripted(g, correct=True), name="gemini", model="m"),
                Cassette(cassette),
            )
        ],
    )
    replayed = await run_golden(g, [ReplayProvider("gemini", "m", Cassette(cassette))])
    assert recorded == replayed
    assert replayed.top1

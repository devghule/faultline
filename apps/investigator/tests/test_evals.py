import json
import re
from collections.abc import Callable
from pathlib import Path

from faultline_investigator.evals.baseline import rank
from faultline_investigator.evals.cli import gate
from faultline_investigator.evals.golden import Golden, load_goldens
from faultline_investigator.evals.runner import Report, Row, run_golden, score_baseline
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
    good, bad = Report(), Report()
    for g in load_goldens(GOLDENS):
        base = score_baseline(g)
        good.rows.append(
            Row(
                g.name,
                g.fault,
                g.source,
                base,
                await run_golden(g, [FakeProvider(scripted(g, correct=True))]),
            )
        )
        bad.rows.append(
            Row(
                g.name,
                g.fault,
                g.source,
                base,
                await run_golden(g, [FakeProvider(scripted(g, correct=False))]),
            )
        )
    assert good.summary()["ai"]["top1"] == 1.0
    assert good.summary()["ai"]["citations_valid"] == 1.0
    assert bad.summary()["ai"]["top3"] == 0.0
    assert "AI:** top-1 100%" in good.markdown("test")
    assert gate(good.summary(), None) == []
    failures = gate(bad.summary(), None)
    assert any("below the baseline" in f for f in failures)
    prev = {"ai": {"top3": 1.0}}
    worse = good.summary() | {"ai": good.summary()["ai"] | {"top3": 0.9}}
    assert any("dropped" in f for f in gate(worse, prev))


def test_gate_is_open_while_ai_is_pending() -> None:
    report = Report()
    for g in load_goldens(GOLDENS):
        report.rows.append(Row(g.name, g.fault, g.source, score_baseline(g)))
    assert report.summary()["ai"] is None
    assert gate(report.summary(), {"ai": {"top3": 1.0}}) == []
    assert "pending" in report.markdown("replay")


def test_baseline_uses_specific_alerts_and_deploys() -> None:
    goldens = {g.name: g for g in load_goldens(GOLDENS)}
    pool = rank(goldens["pool-exhaustion-payment"].context)[0]
    assert (pool.service, pool.category.value) == ("payment-service", "connection_pool_exhaustion")
    deploy = rank(goldens["bad-deploy-payment"].context)[0]
    assert deploy.category.value == "bad_deploy"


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

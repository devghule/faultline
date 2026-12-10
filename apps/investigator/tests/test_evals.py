import argparse
import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from faultline_investigator.evals import cli
from faultline_investigator.evals.baseline import rank
from faultline_investigator.evals.cli import gate
from faultline_investigator.evals.golden import Golden, load_goldens
from faultline_investigator.evals.runner import (
    Report,
    Row,
    recording_order,
    run_golden,
    score_baseline,
)
from faultline_investigator.llm import LLMRequest
from faultline_investigator.llm.cassette import Cassette, RecordingProvider, ReplayProvider
from faultline_investigator.llm.config import LLMSettings
from faultline_investigator.llm.fake import FailingProvider, FakeProvider
from faultline_investigator.llm.types import Provider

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


def test_recording_order_is_stable_and_balanced() -> None:
    goldens = load_goldens(GOLDENS)
    captured = [
        g.model_copy(update={"name": f"{g.fault}-{i}", "source": "captured"})
        for g in goldens
        for i in range(3)
    ]
    order = recording_order(captured + goldens)
    assert [g.source for g in order[: len(goldens)]] == ["synthetic"] * len(goldens)
    faults = {g.fault for g in captured}
    first_round = order[len(goldens) : len(goldens) + len(faults)]
    assert {g.fault for g in first_round} == faults  # every fault before any repeats
    assert [g.name for g in recording_order(list(reversed(captured)))] == [
        g.name for g in recording_order(captured)
    ]


async def test_record_mode_keeps_good_runs_discards_rate_limited_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    goldens = load_goldens(GOLDENS)
    first = recording_order(goldens)[0]
    answers = {g.name: scripted(g, correct=True) for g in goldens}
    live: list[Provider] = [
        FakeProvider(lambda r: answers[current[0]](r), name="gemini", model="m"),
    ]
    current = [first.name]
    from faultline_investigator.llm.config import build_providers as real_build

    def fake_build(s, http):  # type: ignore[no-untyped-def]
        return live if s.mode == "live" else real_build(s, http)

    monkeypatch.setattr(cli, "build_providers", fake_build)
    monkeypatch.setattr(cli, "RATE_LIMIT_WAIT_S", 0.0)
    monkeypatch.setattr(cli, "_settings", lambda mode, path: _replay_settings(mode, path))
    args = argparse.Namespace(mode="record", cassettes=str(tmp_path), max_new=1)
    code, report = await cli.run_record(args, [first])
    assert code == 0
    assert (tmp_path / f"{first.name}.json").exists()
    assert report.rows[0].ai is not None
    assert report.rows[0].ai.top1

    # Second run: the recorded golden is replayed; a new one that hits limits is dropped.
    second = recording_order(goldens)[1]
    live[:] = [FailingProvider("gemini", rate_limited=True)]
    args.max_new = 5
    code, report = await cli.run_record(args, [first, second])
    rows = {r.golden: r for r in report.rows}
    kept = rows[first.name].ai
    assert kept is not None
    assert kept.top1
    assert rows[second.name].ai is None
    assert not (tmp_path / f"{second.name}.json").exists()


def _replay_settings(mode: str, path: Path | None) -> LLMSettings:
    return LLMSettings(
        provider_order="gemini",
        gemini_model="m",
        mode=mode,
        cassette_path=str(path) if path is not None and mode != "live" else None,
    )

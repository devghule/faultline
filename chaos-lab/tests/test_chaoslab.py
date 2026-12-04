import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from faultline_chaoslab.catalog import FAULTS, PORTS, plan
from faultline_chaoslab.lab import Lab, LabConfig, RunRecord, grouping_correct


def test_ten_faults_with_ground_truth() -> None:
    assert len(FAULTS) == 10
    for spec in FAULTS.values():
        assert spec.categories
        assert spec.targets


def test_plan_is_deterministic_balanced_and_has_hard_cases() -> None:
    a, b = plan(200, seed=5), plan(200, seed=5)
    assert a == b
    kinds = Counter(s.kind for s in a)
    assert 0.08 <= (kinds["noise"] + kinds["concurrent"] + kinds["decoy_deploy"]) / 200 <= 0.25
    singles = Counter(s.injections[0].fault for s in a if s.kind == "single")
    assert set(singles) == set(FAULTS)
    assert max(singles.values()) - min(singles.values()) <= 1  # balanced rotation
    assert plan(10, seed=1)[0].injections != plan(10, seed=2)[0].injections


def test_grouping_rules() -> None:
    from faultline_chaoslab.lab import IncidentObservation

    single = next(s for s in plan(40, seed=3) if s.kind == "single")
    fault = single.injections[0].fault
    obs = IncidentObservation("i1", "t", ["x"], 30.0, fault)
    rec = RunRecord(single.id, single.kind, "", [], None, incidents=[obs])
    assert grouping_correct(single, rec)
    rec.incidents = [obs, IncidentObservation("i2", "t", ["x"], 40.0, fault)]  # split
    assert not grouping_correct(single, rec)
    rec.incidents = [obs, IncidentObservation("i3", "t", ["y"], 40.0, None)]  # unexplained
    assert not grouping_correct(single, rec)
    noise = next(s for s in plan(200, seed=3) if s.kind == "noise")
    assert grouping_correct(noise, RunRecord(noise.id, "noise", "", [], None))


@respx.mock
async def test_run_captures_a_golden_with_ground_truth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = next(
        s for s in plan(40, seed=3) if s.kind == "single" and s.injections[0].fault == "error_rate"
    )
    inj = scenario.injections[0]
    now = (datetime.now(UTC) + timedelta(minutes=1)).isoformat()
    incident = {
        "id": "inc-1",
        "title": "HighErrorRate",
        "services": inj.expected_services,
        "opened_at": now,
    }
    open_calls = {"n": 0}

    def incidents(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("status") == "open":
            open_calls["n"] += 1
            return httpx.Response(200, json={"items": [], "next_cursor": None})
        return httpx.Response(200, json={"items": [incident], "next_cursor": None})

    respx.get("http://prom/api/v1/query").mock(
        return_value=httpx.Response(200, json={"data": {"result": []}})
    )
    respx.get("http://fl/api/incidents").mock(side_effect=incidents)
    port = PORTS[inj.target]
    chaos = respx.post(f"http://localhost:{port}/chaos/faults").mock(
        return_value=httpx.Response(201, json={"id": "f1"})
    )
    respx.delete(url__regex=r"http://localhost:\d+/chaos/faults/f1").mock(
        return_value=httpx.Response(204)
    )
    hyp = {
        "title": "t",
        "service": inj.expected_services[0],
        "category": inj.expected_categories[0],
        "confidence": 0.8,
    }
    respx.get("http://fl/api/incidents/inc-1/investigation").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "succeeded",
                "usage": {"llm_calls": 2, "tokens": 900},
                "hypotheses": [hyp],
                "finished_at": now,
            },
        )
    )
    snap = {
        "context": {"id": "inc-1", "title": "t", "services": [], "alerts": [], "evidence": []},
        "tool_results": [],
    }
    respx.post("http://fl/api/incidents/inc-1/benchmark-snapshot").mock(
        return_value=httpx.Response(200, json=snap)
    )

    cfg = LabConfig(
        faultline_url="http://fl", prometheus_url="http://prom", poll_s=0.01, detect_grace_s=0
    )
    monkeypatch.setattr("faultline_chaoslab.lab.time.monotonic", _fast_clock())
    async with httpx.AsyncClient() as http:
        rec = await Lab(cfg, http).run(scenario, tmp_path)

    assert chaos.called
    assert rec.grouping_correct
    assert rec.incidents[0].correct_top1 is True
    golden = json.loads((tmp_path / "goldens" / f"{scenario.id}-0.json").read_text())
    assert golden["source"] == "captured"
    assert golden["expected"]["categories"] == ["application_errors"]
    record: dict[str, Any] = json.loads((tmp_path / "runs.jsonl").read_text().splitlines()[0])
    assert record["incidents"][0]["tokens"] == 900


def _fast_clock() -> Any:
    t = {"now": 0.0}

    def clock() -> float:
        t["now"] += 30.0  # every check advances 30 s, so waits finish instantly
        return t["now"]

    return clock

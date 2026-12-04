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


def test_faults_per_backend_with_ground_truth() -> None:
    compose = {n for n, f in FAULTS.items() if "compose" in f.backends}
    k8s = {n for n, f in FAULTS.items() if "k8s" in f.backends}
    assert len(compose) == 10
    assert k8s == (compose - {"bad_deploy"}) | {"pod_kill", "network_delay", "cpu_stress"}
    for spec in FAULTS.values():
        assert spec.categories
        assert spec.targets


def test_plan_is_deterministic_balanced_and_has_hard_cases() -> None:
    a, b = plan(200, seed=5), plan(200, seed=5)
    assert a == b
    kinds = Counter(s.kind for s in a)
    assert 0.08 <= (kinds["noise"] + kinds["concurrent"] + kinds["decoy_deploy"]) / 200 <= 0.25
    singles = Counter(s.injections[0].fault for s in a if s.kind == "single")
    assert set(singles) == {n for n, f in FAULTS.items() if "compose" in f.backends}
    assert max(singles.values()) - min(singles.values()) <= 1  # balanced rotation
    assert plan(10, seed=1)[0].injections != plan(10, seed=2)[0].injections


def test_grouping_rules() -> None:
    from faultline_chaoslab.lab import IncidentObservation

    single = next(s for s in plan(40, seed=3) if s.kind == "single")
    fault = single.injections[0].fault
    obs = IncidentObservation("i1", "t", ["x"], 30.0, fault, [fault])
    rec = RunRecord(single.id, single.kind, "", [], None, incidents=[obs])
    assert grouping_correct(single, rec)
    rec.incidents = [obs, IncidentObservation("i2", "t", ["x"], 40.0, fault, [fault])]  # split
    assert not grouping_correct(single, rec)
    rec.incidents = [obs, IncidentObservation("i3", "t", ["y"], 40.0, None, [])]  # unexplained
    assert not grouping_correct(single, rec)
    noise = next(s for s in plan(200, seed=3) if s.kind == "noise")
    assert grouping_correct(noise, RunRecord(noise.id, "noise", "", [], None))


def test_concurrent_faults_may_share_an_incident() -> None:
    from faultline_chaoslab.lab import IncidentObservation, merge_injections

    conc = next(s for s in plan(200, seed=3) if s.kind == "concurrent")
    both = [i.fault for i in conc.injections]
    merged = IncidentObservation(
        "i1", "t", ["payment-service", "inventory-service"], 30.0, both[0], both
    )
    assert grouping_correct(conc, RunRecord(conc.id, conc.kind, "", [], None, incidents=[merged]))
    truth = merge_injections(list(conc.injections))
    assert truth is not None
    assert set(truth.expected_services) == {"payment-service", "inventory-service"}
    assert set(truth.expected_categories) == {"application_errors", "database_slow_queries"}


def test_a_symptom_on_the_caller_matches_the_fault() -> None:
    from faultline_chaoslab.lab import _matches

    latency = FAULTS["latency"].sample(__import__("random").Random(1), 240)
    assert _matches(latency, ["order-service"])  # order-service alerts first on a slow callee
    assert not _matches(latency, ["notification-worker"])


@respx.mock
async def test_network_loss_flaps_resets_for_every_connection() -> None:
    import asyncio

    add = respx.post("http://toxi/proxies/payment-api/toxics").mock(
        return_value=httpx.Response(200, json={})
    )
    remove = respx.delete("http://toxi/proxies/payment-api/toxics/chaoslab-reset").mock(
        return_value=httpx.Response(204)
    )
    inj = FAULTS["network_loss"].sample(__import__("random").Random(1), 240)
    async with httpx.AsyncClient() as http:
        lab = Lab(LabConfig(toxiproxy_url="http://toxi"), http)
        task = asyncio.create_task(lab._flap("payment-api", 0.5, period_s=0.04))
        await asyncio.sleep(0.15)
        task.cancel()
        await lab.stop(inj, None)
    assert add.call_count >= 2
    assert json.loads(add.calls[0].request.content)["toxicity"] == 1.0
    assert remove.call_count >= 2


@respx.mock
async def test_quiet_needs_a_stable_period(monkeypatch: pytest.MonkeyPatch) -> None:
    samples = [["HighErrorRate"], [], ["SLOFastBurn"], [], [], [], [], [], []]
    used = {"n": 0}

    async def alerts(self: Lab) -> list[str]:
        used["n"] += 1
        return samples[min(used["n"], len(samples)) - 1]

    async def incidents(self: Lab) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(Lab, "firing_alerts", alerts)
    monkeypatch.setattr(Lab, "open_incidents", incidents)
    monkeypatch.setattr("faultline_chaoslab.lab.time.monotonic", _fast_clock())
    async with httpx.AsyncClient() as http:
        lab = Lab(LabConfig(poll_s=0), http)
        assert await lab._quiet_within(10_000, stable_s=60)
    assert used["n"] >= 5  # a single quiet sample after an alert was not enough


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


def test_k8s_plan_never_deploys_by_hand() -> None:
    scenarios = plan(200, seed=4, backend="k8s")
    faults = {i.fault for s in scenarios for i in s.injections}
    assert "bad_deploy" not in faults
    assert {"pod_kill", "network_delay", "cpu_stress"} <= faults
    assert not any(s.kind == "decoy_deploy" for s in scenarios)


def test_chaos_mesh_manifests_are_labelled_and_scoped() -> None:
    import random

    from faultline_chaoslab.lab import chaos_mesh_manifest

    for fault in ("pod_kill", "network_delay", "cpu_stress"):
        inj = FAULTS[fault].sample(random.Random(1), 240)
        m = chaos_mesh_manifest(inj, "target", suffix="1")
        assert m["metadata"]["labels"]["faultline.dev/chaoslab"] == "true"
        assert m["metadata"]["namespace"] == "target"
        assert len(m["metadata"]["name"]) <= 63
        assert m["spec"]["selector"]["namespaces"] == ["target"]
    kill = chaos_mesh_manifest(FAULTS["pod_kill"].sample(random.Random(1), 240), "target")
    assert kill["spec"]["action"] == "container-kill"  # same pod: the restart count rises
    delay = chaos_mesh_manifest(FAULTS["network_delay"].sample(random.Random(1), 240), "target")
    assert delay["spec"]["selector"]["labelSelectors"] == {
        "app.kubernetes.io/name": "order-service"
    }
    assert delay["spec"]["target"]["selector"]["labelSelectors"] == {
        "app.kubernetes.io/name": "payment-service"
    }


def test_k8s_config_uses_cluster_dns() -> None:
    cfg = LabConfig.for_k8s()
    assert (
        cfg.service_url("payment-service") == "http://payment-service.target.svc.cluster.local:8082"
    )
    assert LabConfig().service_url("payment-service") == "http://localhost:8082"


async def test_chaos_mesh_inject_and_stop_use_kubectl(tmp_path: Path) -> None:
    import random

    log = tmp_path / "kubectl.log"
    fake = tmp_path / "kubectl"
    fake.write_text(f'#!/bin/sh\necho "$@" >> {log}\ncat >> {log} 2>/dev/null || true\n')
    fake.chmod(0o755)
    inj = FAULTS["cpu_stress"].sample(random.Random(1), 240)
    async with httpx.AsyncClient() as http:
        lab = Lab(LabConfig.for_k8s(kubectl=str(fake)), http)
        handle = await lab.inject(inj)
        await lab.stop(inj, handle)
    text = log.read_text()
    assert "apply -f -" in text
    assert '"kind": "StressChaos"' in text
    assert f"faultline.dev/chaoslab-target={inj.target}" in text

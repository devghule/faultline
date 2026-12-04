"""Runs Chaos Lab scenarios against a live stack and captures the resulting incidents.

Per scenario: wait for a quiet system, inject, watch Faultline turn alerts into
incidents and investigations, freeze each incident as a golden, stop the faults, and
record ground truth and timings. Faultline is only observed through its public API.
"""

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from faultline_chaoslab.catalog import PORTS, Injection, Scenario

log = logging.getLogger("chaoslab")
CSRF = {"X-Requested-With": "faultline"}


@dataclass
class LabConfig:
    faultline_url: str = "http://localhost:8000"
    prometheus_url: str = "http://localhost:9090"
    toxiproxy_url: str = "http://localhost:8474"
    chaos_token: str = "local-dev-chaos-token"  # noqa: S105 - documented local default
    repo_root: Path = Path(".")
    quiet_timeout_s: int = 900
    detect_grace_s: int = 240  # after the fault ends, how long new incidents still count
    investigation_timeout_s: int = 300
    poll_s: float = 10.0


@dataclass
class IncidentObservation:
    incident_id: str
    title: str
    services: list[str]
    opened_after_s: float
    matched_fault: str | None
    golden: str | None = None
    investigation_status: str | None = None
    top_hypothesis: dict[str, Any] | None = None
    correct_top1: bool | None = None
    correct_top3: bool | None = None
    hypothesis_after_s: float | None = None
    llm_calls: int | None = None
    tokens: int | None = None


@dataclass
class RunRecord:
    scenario_id: str
    kind: str
    started_at: str
    injections: list[dict[str, Any]]
    decoy_deploy: str | None
    incidents: list[IncidentObservation] = field(default_factory=list)
    grouping_correct: bool = False
    errors: list[str] = field(default_factory=list)
    duration_s: float = 0.0


def _matches(inj: Injection, services: list[str]) -> bool:
    return bool(set(services) & (set(inj.expected_services) | {inj.target}))


def _hit(inj: Injection, hyp: dict[str, Any]) -> bool:
    return (
        hyp.get("service") in inj.expected_services
        and hyp.get("category") in inj.expected_categories
    )


class Lab:
    def __init__(self, cfg: LabConfig, http: httpx.AsyncClient) -> None:
        self.cfg = cfg
        self.http = http
        self._deploy_seq = int(time.time()) % 1000

    # ----- injection -----------------------------------------------------------------

    async def inject(self, inj: Injection) -> str | None:
        c = self.cfg
        headers = {"x-chaos-token": c.chaos_token}
        match inj.mechanism:
            case "chaos_api" | "worker_chaos_api":
                body: dict[str, Any] = {"duration_s": inj.duration_s}
                if inj.mechanism == "worker_chaos_api":
                    body |= {"type": "latency", "params": {"ms": inj.params["ms"]}}
                else:
                    body |= {"type": inj.fault, "params": inj.params}
                resp = await self.http.post(
                    f"http://localhost:{PORTS[inj.target]}/chaos/faults", json=body, headers=headers
                )
                resp.raise_for_status()
                return str(resp.json()["id"])
            case "toxiproxy_disable":
                resp = await self.http.post(
                    f"{c.toxiproxy_url}/proxies/{inj.target}", json={"enabled": False}
                )
                resp.raise_for_status()
                return None
            case "toxiproxy_reset":
                resp = await self.http.post(
                    f"{c.toxiproxy_url}/proxies/{inj.target}/toxics",
                    json={
                        "name": "chaoslab-reset",
                        "type": "reset_peer",
                        "stream": "downstream",
                        "toxicity": inj.params["toxicity"],
                        "attributes": {"timeout": 0},
                    },
                )
                resp.raise_for_status()
                return None
            case "deploy":
                await self.deploy(inj.target, inj.params["version"], inj.params["defect_rate"])
                return None

    async def stop(self, inj: Injection, handle: str | None) -> None:
        c = self.cfg
        match inj.mechanism:
            case "chaos_api" | "worker_chaos_api":
                if handle:
                    await self.http.delete(
                        f"http://localhost:{PORTS[inj.target]}/chaos/faults/{handle}",
                        headers={"x-chaos-token": c.chaos_token},
                    )
            case "toxiproxy_disable":
                await self.http.post(
                    f"{c.toxiproxy_url}/proxies/{inj.target}", json={"enabled": True}
                )
            case "toxiproxy_reset":
                await self.http.delete(
                    f"{c.toxiproxy_url}/proxies/{inj.target}/toxics/chaoslab-reset"
                )
            case "deploy":
                # Roll forward to a fixed release, as a team would after a bad deploy.
                await self.deploy(inj.target, self._next_version(), 0.0)

    def _next_version(self) -> str:
        self._deploy_seq += 1
        return f"1.0.{self._deploy_seq}"

    async def deploy(self, service: str, version: str, defect_rate: float) -> None:
        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(self.cfg.repo_root / "scripts" / "deploy-target.sh"),
            service,
            version,
            str(defect_rate),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"deploy {service} {version} failed: {out.decode()[-500:]}")

    # ----- observation -----------------------------------------------------------------

    async def firing_alerts(self) -> list[str]:
        resp = await self.http.get(
            f"{self.cfg.prometheus_url}/api/v1/query",
            params={"query": 'ALERTS{alertstate="firing",alertname!="OrderTrafficStopped"}'},
        )
        resp.raise_for_status()
        return sorted({r["metric"]["alertname"] for r in resp.json()["data"]["result"]})

    async def open_incidents(self) -> list[dict[str, Any]]:
        resp = await self.http.get(
            f"{self.cfg.faultline_url}/api/incidents", params={"status": "open", "limit": 50}
        )
        resp.raise_for_status()
        items: list[dict[str, Any]] = resp.json()["items"]
        return items

    async def incidents_since(self, t0: datetime) -> list[dict[str, Any]]:
        resp = await self.http.get(f"{self.cfg.faultline_url}/api/incidents", params={"limit": 50})
        resp.raise_for_status()
        return [i for i in resp.json()["items"] if datetime.fromisoformat(i["opened_at"]) >= t0]

    async def _quiet_within(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            alerts, incidents = await self.firing_alerts(), await self.open_incidents()
            if not alerts and not incidents:
                return True
            log.info("waiting for quiet: alerts=%s open incidents=%d", alerts, len(incidents))
            await asyncio.sleep(self.cfg.poll_s * 3)
        return False

    async def wait_quiet(self) -> None:
        """Quiet = no firing alerts and no open incidents. If that does not happen, clear
        everything the lab controls and wait once more before giving up on this scenario."""
        if await self._quiet_within(self.cfg.quiet_timeout_s):
            return
        log.warning("not quiet after %ss: clearing all faults", self.cfg.quiet_timeout_s)
        await self.clear_all()
        if not await self._quiet_within(self.cfg.quiet_timeout_s / 2):
            raise TimeoutError("system did not become quiet")

    async def clear_all(self) -> None:
        """Best-effort reset of every fault the lab can inject."""
        headers = {"x-chaos-token": self.cfg.chaos_token}
        for port in PORTS.values():
            try:
                resp = await self.http.get(f"http://localhost:{port}/chaos/faults", headers=headers)
                for fault in resp.json() if resp.status_code == 200 else []:
                    await self.http.delete(
                        f"http://localhost:{port}/chaos/faults/{fault['id']}", headers=headers
                    )
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue
        for proxy in ("inventory-cache", "payment-api"):
            try:
                await self.http.delete(
                    f"{self.cfg.toxiproxy_url}/proxies/{proxy}/toxics/chaoslab-reset"
                )
                await self.http.post(
                    f"{self.cfg.toxiproxy_url}/proxies/{proxy}", json={"enabled": True}
                )
            except httpx.HTTPError:
                continue

    async def wait_investigation(self, incident_id: str) -> dict[str, Any] | None:
        deadline = time.monotonic() + self.cfg.investigation_timeout_s
        while time.monotonic() < deadline:
            resp = await self.http.get(
                f"{self.cfg.faultline_url}/api/incidents/{incident_id}/investigation"
            )
            if (
                resp.status_code == 200
                and (inv := resp.json())
                and inv["status"] not in ("queued", "running")
            ):
                result: dict[str, Any] = inv
                return result
            await asyncio.sleep(self.cfg.poll_s)
        return None

    async def snapshot(self, incident_id: str) -> dict[str, Any]:
        resp = await self.http.post(
            f"{self.cfg.faultline_url}/api/incidents/{incident_id}/benchmark-snapshot",
            headers=CSRF,
            timeout=300,
        )
        resp.raise_for_status()
        snap: dict[str, Any] = resp.json()
        return snap

    # ----- one scenario ------------------------------------------------------------------

    async def run(self, scenario: Scenario, out: Path) -> RunRecord:
        await self.wait_quiet()
        t0 = datetime.now(UTC)
        start = time.monotonic()
        rec = RunRecord(
            scenario_id=scenario.id,
            kind=scenario.kind,
            started_at=t0.isoformat(),
            injections=[asdict(i) for i in scenario.injections],
            decoy_deploy=scenario.decoy_deploy,
        )
        handles: list[tuple[Injection, str | None]] = []
        try:
            for inj in scenario.injections:
                handles.append((inj, await self.inject(inj)))
                log.info("%s: injected %s on %s %s", scenario.id, inj.fault, inj.target, inj.params)
            if scenario.decoy_deploy:
                await asyncio.sleep(20)
                await self.deploy(scenario.decoy_deploy, self._next_version(), 0.0)
            duration = max((i.duration_s for i in scenario.injections), default=240)
            await self._observe(scenario, rec, t0, start, duration)
        except (httpx.HTTPError, RuntimeError, TimeoutError) as exc:
            rec.errors.append(f"{type(exc).__name__}: {exc}"[:500])
            log.error("%s failed: %s", scenario.id, exc)
        finally:
            for inj, handle in handles:
                try:
                    await self.stop(inj, handle)
                except (httpx.HTTPError, RuntimeError) as exc:
                    rec.errors.append(f"stop {inj.fault}: {exc}"[:300])
        await self._capture(scenario, rec, out)
        rec.grouping_correct = grouping_correct(scenario, rec)
        rec.duration_s = round(time.monotonic() - start, 1)
        with (out / "runs.jsonl").open("a") as f:
            f.write(json.dumps(asdict(rec)) + "\n")
        return rec

    async def _observe(
        self, scenario: Scenario, rec: RunRecord, t0: datetime, start: float, duration: int
    ) -> None:
        deadline = start + duration + self.cfg.detect_grace_s
        seen: dict[str, IncidentObservation] = {}
        while time.monotonic() < deadline:
            for inc in await self.incidents_since(t0):
                if inc["id"] in seen:
                    continue
                matched = next(
                    (i.fault for i in scenario.injections if _matches(i, inc["services"])), None
                )
                opened = (datetime.fromisoformat(inc["opened_at"]) - t0).total_seconds()
                seen[inc["id"]] = IncidentObservation(
                    inc["id"], inc["title"], inc["services"], round(opened, 1), matched
                )
                log.info(
                    "%s: incident %s after %.0fs (%s)", scenario.id, inc["title"], opened, matched
                )
            # Once every injection has its incident, stop early (noise runs wait it out).
            matched_faults = {o.matched_fault for o in seen.values() if o.matched_fault}
            all_matched = matched_faults >= {i.fault for i in scenario.injections}
            # Leave at least 2 minutes for wrong splits to show up.
            if scenario.injections and all_matched and time.monotonic() > start + 120:
                break
            await asyncio.sleep(self.cfg.poll_s)
        rec.incidents = list(seen.values())

    async def _capture(self, scenario: Scenario, rec: RunRecord, out: Path) -> None:
        t0 = datetime.fromisoformat(rec.started_at)
        for k, obs in enumerate(rec.incidents):
            inj = next((i for i in scenario.injections if i.fault == obs.matched_fault), None)
            inv = await self.wait_investigation(obs.incident_id)
            if inv:
                obs.investigation_status = inv["status"]
                obs.llm_calls = inv["usage"].get("llm_calls")
                obs.tokens = inv["usage"].get("tokens")
                hyps = inv["hypotheses"]
                if hyps:
                    obs.top_hypothesis = {
                        k2: hyps[0][k2] for k2 in ("title", "service", "category", "confidence")
                    }
                if inj and hyps:
                    obs.correct_top1 = _hit(inj, hyps[0])
                    obs.correct_top3 = any(_hit(inj, h) for h in hyps[:3])
                    if obs.correct_top1 and inv.get("finished_at"):
                        obs.hypothesis_after_s = round(
                            (datetime.fromisoformat(inv["finished_at"]) - t0).total_seconds(), 1
                        )
            if inj is None:
                continue  # unexplained incidents are scored by grouping, not frozen
            try:
                snap = await self.snapshot(obs.incident_id)
            except httpx.HTTPError as exc:
                rec.errors.append(f"snapshot {obs.incident_id}: {exc}"[:300])
                continue
            name = f"{scenario.id}-{k}"
            golden = {
                "name": name,
                "fault": inj.fault,
                "source": "captured",
                "description": (
                    f"{scenario.kind}: {inj.fault} on {inj.target} {json.dumps(inj.params)}"
                ),
                "expected": {
                    "services": inj.expected_services,
                    "categories": inj.expected_categories,
                    "forbidden_services": [scenario.decoy_deploy] if scenario.decoy_deploy else [],
                },
                "context": snap["context"],
                "tool_results": snap["tool_results"],
            }
            (out / "goldens").mkdir(parents=True, exist_ok=True)
            (out / "goldens" / f"{name}.json").write_text(json.dumps(golden, indent=1) + "\n")
            obs.golden = name


def grouping_correct(scenario: Scenario, rec: RunRecord) -> bool:
    """One fault → exactly one incident for it; noise → none; nothing unexplained."""
    if scenario.kind == "noise":
        return not rec.incidents
    if any(o.matched_fault is None for o in rec.incidents):
        return False
    per_fault: dict[str, int] = {}
    for o in rec.incidents:
        per_fault[o.matched_fault or ""] = per_fault.get(o.matched_fault or "", 0) + 1
    return all(per_fault.get(i.fault, 0) == 1 for i in scenario.injections)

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
    # compose: services on localhost ports; k8s: cluster DNS (run the lab in the cluster).
    backend: str = "compose"
    service_url_template: str = "http://localhost:{port}"
    k8s_namespace: str = "target"
    kubectl: str = "kubectl"

    def service_url(self, service: str) -> str:
        return self.service_url_template.format(service=service, port=PORTS[service])

    @classmethod
    def for_k8s(cls, **overrides: Any) -> "LabConfig":
        base: dict[str, Any] = {
            "backend": "k8s",
            "faultline_url": "http://faultline-api.faultline.svc.cluster.local:8000",
            "prometheus_url": "http://prometheus.observability.svc.cluster.local:9090",
            "toxiproxy_url": "http://toxiproxy.target.svc.cluster.local:8474",
            "service_url_template": "http://{service}.target.svc.cluster.local:{port}",
        }
        return cls(**(base | overrides))


@dataclass
class IncidentObservation:
    incident_id: str
    title: str
    services: list[str]
    opened_after_s: float
    matched_fault: str | None
    # All injected faults this incident covers (two concurrent faults may share one).
    matched_faults: list[str] = field(default_factory=list)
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


# Services that see a fault's symptoms first: the callers of the faulted component.
CALLERS: dict[str, set[str]] = {
    "payment-service": {"order-service"},
    "inventory-service": {"order-service"},
    "payment-gateway-mock": {"payment-service", "order-service"},
    "inventory-cache": {"inventory-service", "order-service"},
    "payment-api": {"order-service", "payment-service"},
    "order-service": set(),
    "notification-worker": set(),
}


def _matches(inj: Injection, services: list[str]) -> bool:
    """An incident belongs to a fault if it involves the fault's component, the expected
    root-cause services, or a caller that shows the symptom first."""
    owners = set(inj.expected_services) | {inj.target} | CALLERS.get(inj.target, set())
    return bool(set(services) & owners)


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
        self._flappers: dict[str, asyncio.Task[None]] = {}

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
                    f"{c.service_url(inj.target)}/chaos/faults", json=body, headers=headers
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
                # Flapping link: every connection is reset during short "down" windows.
                # A per-connection toxicity barely registers with kept-alive pools.
                task = asyncio.create_task(self._flap(inj.target, inj.params["toxicity"]))
                self._flappers[inj.target] = task
                return None
            case "deploy":
                await self.deploy(inj.target, inj.params["version"], inj.params["defect_rate"])
                return None
            case "chaos_mesh":
                if inj.fault == "pod_kill":
                    # container-kill keeps the pod, so its restart count rises like a crash loop.
                    task = asyncio.create_task(self._kill_loop(inj))
                    self._flappers[f"kill:{inj.target}"] = task
                    return None
                manifest = chaos_mesh_manifest(inj, self.cfg.k8s_namespace)
                await self.kubectl("apply", "-f", "-", stdin=json.dumps(manifest))
                return str(manifest["metadata"]["name"])

    async def stop(self, inj: Injection, handle: str | None) -> None:
        c = self.cfg
        match inj.mechanism:
            case "chaos_api" | "worker_chaos_api":
                if handle:
                    await self.http.delete(
                        f"{c.service_url(inj.target)}/chaos/faults/{handle}",
                        headers={"x-chaos-token": c.chaos_token},
                    )
            case "toxiproxy_disable":
                await self.http.post(
                    f"{c.toxiproxy_url}/proxies/{inj.target}", json={"enabled": True}
                )
            case "toxiproxy_reset":
                task = self._flappers.pop(inj.target, None)
                if task:
                    task.cancel()
                await self.http.delete(
                    f"{c.toxiproxy_url}/proxies/{inj.target}/toxics/chaoslab-reset"
                )
            case "deploy":
                # Roll forward to a fixed release, as a team would after a bad deploy.
                await self.deploy(inj.target, self._next_version(), 0.0)
            case "chaos_mesh":
                task = self._flappers.pop(f"kill:{inj.target}", None)
                if task:
                    task.cancel()
                await self.kubectl(
                    "delete",
                    "podchaos,networkchaos,stresschaos",
                    "-n",
                    c.k8s_namespace,
                    "-l",
                    f"faultline.dev/chaoslab-target={inj.target}",
                    "--ignore-not-found",
                )

    async def kubectl(self, *args: str, stdin: str | None = None) -> str:
        proc = await asyncio.create_subprocess_exec(
            self.cfg.kubectl,
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await proc.communicate(stdin.encode() if stdin is not None else None)
        if proc.returncode != 0:
            raise RuntimeError(f"kubectl {args[0]} failed: {out.decode()[-400:]}")
        return out.decode()

    async def _kill_loop(self, inj: Injection) -> None:
        """Kill the target's container every interval_s for the fault's duration."""
        n = 0
        while True:
            n += 1
            manifest = chaos_mesh_manifest(inj, self.cfg.k8s_namespace, suffix=str(n))
            try:
                await self.kubectl("apply", "-f", "-", stdin=json.dumps(manifest))
            except RuntimeError as exc:
                log.warning("container kill %s: %s", inj.target, exc)
            await asyncio.sleep(inj.params["interval_s"])

    async def _flap(self, proxy: str, down_share: float, period_s: float = 10.0) -> None:
        """Reset all connections for down_share of every period (e.g. 4 s of 10)."""
        url = f"{self.cfg.toxiproxy_url}/proxies/{proxy}/toxics"
        toxic = {
            "name": "chaoslab-reset",
            "type": "reset_peer",
            "stream": "downstream",
            "toxicity": 1.0,
            "attributes": {"timeout": 0},
        }
        down = period_s * min(max(down_share, 0.05), 0.95)
        while True:
            try:
                await self.http.post(url, json=toxic)
                await asyncio.sleep(down)
                await self.http.delete(f"{url}/chaoslab-reset")
            except httpx.HTTPError as exc:
                log.warning("flap %s: %s", proxy, exc)
            await asyncio.sleep(period_s - down)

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
            # Pending alerts count too: they are about to fire.
            params={"query": 'ALERTS{alertname!="OrderTrafficStopped"}'},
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

    async def _quiet_within(self, seconds: float, stable_s: float = 60.0) -> bool:
        """True once there are no firing or pending alerts and no open incidents for
        `stable_s` in a row (a single quiet sample can sit between two alert evaluations)."""
        deadline = time.monotonic() + seconds
        quiet_since: float | None = None
        while time.monotonic() < deadline:
            alerts, incidents = await self.firing_alerts(), await self.open_incidents()
            if not alerts and not incidents:
                quiet_since = quiet_since or time.monotonic()
                if time.monotonic() - quiet_since >= stable_s:
                    return True
            else:
                quiet_since = None
                log.info("waiting for quiet: alerts=%s open incidents=%d", alerts, len(incidents))
            await asyncio.sleep(self.cfg.poll_s)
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
        for task in self._flappers.values():
            task.cancel()
        self._flappers.clear()
        headers = {"x-chaos-token": self.cfg.chaos_token}
        for service in PORTS:
            base = self.cfg.service_url(service)
            try:
                resp = await self.http.get(f"{base}/chaos/faults", headers=headers)
                for fault in resp.json() if resp.status_code == 200 else []:
                    await self.http.delete(f"{base}/chaos/faults/{fault['id']}", headers=headers)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue
        if self.cfg.backend == "k8s":
            try:
                await self.kubectl(
                    "delete",
                    "podchaos,networkchaos,stresschaos",
                    "-n",
                    self.cfg.k8s_namespace,
                    "-l",
                    "faultline.dev/chaoslab=true",
                    "--ignore-not-found",
                )
            except RuntimeError as exc:
                log.warning("clearing Chaos Mesh resources: %s", exc)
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
                # Re-match on every poll: an incident gains services as it grows.
                covered = [i.fault for i in scenario.injections if _matches(i, inc["services"])]
                if inc["id"] in seen:
                    obs = seen[inc["id"]]
                    obs.services, obs.matched_faults = inc["services"], covered
                    obs.matched_fault = covered[0] if covered else None
                    continue
                opened = (datetime.fromisoformat(inc["opened_at"]) - t0).total_seconds()
                seen[inc["id"]] = IncidentObservation(
                    inc["id"],
                    inc["title"],
                    inc["services"],
                    round(opened, 1),
                    covered[0] if covered else None,
                    covered,
                )
                log.info(
                    "%s: incident %s after %.0fs (%s)", scenario.id, inc["title"], opened, covered
                )
            # Once every injection has its incident, stop early (noise runs wait it out).
            matched_faults = {f for o in seen.values() for f in o.matched_faults}
            all_matched = matched_faults >= {i.fault for i in scenario.injections}
            # Leave at least 2 minutes for wrong splits to show up.
            if scenario.injections and all_matched and time.monotonic() > start + 120:
                break
            await asyncio.sleep(self.cfg.poll_s)
        rec.incidents = list(seen.values())

    async def _capture(self, scenario: Scenario, rec: RunRecord, out: Path) -> None:
        t0 = datetime.fromisoformat(rec.started_at)
        for k, obs in enumerate(rec.incidents):
            covered = [i for i in scenario.injections if i.fault in obs.matched_faults]
            inj = merge_injections(covered)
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


def merge_injections(covered: list[Injection]) -> Injection | None:
    """Ground truth for an incident covering one or more faults: any of them is right."""
    if not covered:
        return None
    if len(covered) == 1:
        return covered[0]
    first = covered[0]
    return Injection(
        fault="+".join(i.fault for i in covered),
        mechanism=first.mechanism,
        target=first.target,
        params=first.params,
        duration_s=first.duration_s,
        expected_services=sorted({s for i in covered for s in i.expected_services}),
        expected_categories=sorted({c for i in covered for c in i.expected_categories}),
    )


def grouping_correct(scenario: Scenario, rec: RunRecord) -> bool:
    """Each fault lands in exactly one incident (two concurrent faults may share one:
    every service here is linked through order-service); noise opens none; nothing
    unexplained opens."""
    if scenario.kind == "noise":
        return not rec.incidents
    if any(not o.matched_faults for o in rec.incidents):
        return False
    per_fault: dict[str, int] = {}
    for o in rec.incidents:
        for f in o.matched_faults:
            per_fault[f] = per_fault.get(f, 0) + 1
    return all(per_fault.get(i.fault, 0) == 1 for i in scenario.injections)


def chaos_mesh_manifest(inj: Injection, namespace: str, suffix: str = "") -> dict[str, Any]:
    """The Chaos Mesh resource for a fault. Labelled so the lab can always clean up."""
    name = f"chaoslab-{inj.fault.replace('_', '-')}-{inj.target}{'-' + suffix if suffix else ''}"[
        :63
    ]
    meta = {
        "name": name,
        "namespace": namespace,
        "labels": {"faultline.dev/chaoslab": "true", "faultline.dev/chaoslab-target": inj.target},
    }
    pods = {"namespaces": [namespace], "labelSelectors": {"app.kubernetes.io/name": inj.target}}
    match inj.fault:
        case "pod_kill":
            return {
                "apiVersion": "chaos-mesh.org/v1alpha1",
                "kind": "PodChaos",
                "metadata": meta,
                "spec": {
                    "action": "container-kill",
                    "mode": "one",
                    "selector": pods,
                    "containerNames": [inj.target],
                },
            }
        case "network_delay":
            callers = {
                "namespaces": [namespace],
                "labelSelectors": {"app.kubernetes.io/name": "order-service"},
            }
            return {
                "apiVersion": "chaos-mesh.org/v1alpha1",
                "kind": "NetworkChaos",
                "metadata": meta,
                "spec": {
                    "action": "delay",
                    "mode": "all",
                    "selector": callers,
                    "direction": "to",
                    "target": {"mode": "all", "selector": pods},
                    "delay": {
                        "latency": f"{inj.params['latency_ms']}ms",
                        "jitter": f"{inj.params['jitter_ms']}ms",
                    },
                    "duration": f"{inj.duration_s}s",
                },
            }
        case "cpu_stress":
            return {
                "apiVersion": "chaos-mesh.org/v1alpha1",
                "kind": "StressChaos",
                "metadata": meta,
                "spec": {
                    "mode": "one",
                    "selector": pods,
                    "stressors": {
                        "cpu": {"workers": inj.params["workers"], "load": inj.params["load"]}
                    },
                    "duration": f"{inj.duration_s}s",
                },
            }
    raise ValueError(f"{inj.fault} is not a Chaos Mesh fault")

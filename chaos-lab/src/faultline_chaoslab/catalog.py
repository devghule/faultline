"""The ten fault types: how to inject each, randomised parameters and ground truth.

Ground truth lives only here and in the run records; nothing is sent to telemetry.
"""

import random
from dataclasses import dataclass, field
from typing import Any, Literal

Mechanism = Literal[
    "chaos_api", "worker_chaos_api", "toxiproxy_disable", "toxiproxy_reset", "deploy", "chaos_mesh"
]
Backend = Literal["compose", "k8s"]

PORTS = {
    "order-service": 8081,
    "payment-service": 8082,
    "inventory-service": 8083,
    "notification-worker": 8084,
    "payment-gateway-mock": 8085,
}


@dataclass(frozen=True)
class Injection:
    fault: str
    mechanism: Mechanism
    target: str  # service (or Toxiproxy proxy name) the fault is applied to
    params: dict[str, Any]
    duration_s: int
    # Ground truth: any of these services / categories counts as the right answer.
    expected_services: list[str]
    expected_categories: list[str]


@dataclass(frozen=True)
class FaultSpec:
    name: str
    mechanism: Mechanism
    targets: list[str]
    categories: list[str]
    # Expected services for a target (default: the target itself).
    expected_for: dict[str, list[str]] = field(default_factory=dict)
    # Where the fault can run. bad_deploy is compose-only: on Kubernetes, Argo CD would
    # revert a manual patch (the canary rollback covers bad releases there).
    backends: tuple[Backend, ...] = ("compose", "k8s")

    def sample(self, rng: random.Random, duration_s: int) -> Injection:
        target = rng.choice(self.targets)
        return Injection(
            fault=self.name,
            mechanism=self.mechanism,
            target=target,
            params=sample_params(self.name, target, rng),
            duration_s=duration_s,
            expected_services=self.expected_for.get(target, [target]),
            expected_categories=self.categories,
        )


def sample_params(fault: str, target: str, rng: random.Random) -> dict[str, Any]:
    match fault:
        case "latency":
            return {"ms": rng.randrange(600, 1600, 50), "jitter_ms": rng.randrange(0, 300, 50)}
        case "error_rate":
            return {"ratio": round(rng.uniform(0.2, 0.6), 2), "status": rng.choice([500, 503])}
        case "slow_query":
            table = {"inventory-service": "items", "payment-service": "payments"}[target]
            return {"table": table, "hold_ms": rng.randrange(900, 2500, 100)}
        case "pool_exhaustion":
            return {"connections": rng.randint(10, 20)}
        case "upstream_timeout":
            return {"ms": rng.choice([10_000, 20_000, 30_000])}
        case "memory_leak":
            # Slow and steady, like a real leak: a sustained trend over the whole fault.
            return {"mb_per_s": rng.randint(2, 4), "max_mb": 1000}
        case "queue_backlog":
            return {"ms": rng.randrange(15_000, 26_000, 1_000)}
        case "network_loss":
            return {"toxicity": round(rng.uniform(0.25, 0.6), 2)}
        case "bad_deploy":
            return {
                "defect_rate": round(rng.uniform(0.2, 0.6), 2),
                "version": f"1.{rng.randint(1, 9)}.{rng.randint(0, 9)}",
            }
        case "cache_outage":
            return {}
        case "pod_kill":
            return {"interval_s": rng.choice([45, 60, 90])}
        case "network_delay":
            return {
                "latency_ms": rng.randrange(400, 1500, 100),
                "jitter_ms": rng.randrange(0, 200, 50),
            }
        case "cpu_stress":
            return {"workers": rng.choice([2, 4]), "load": rng.choice([80, 100])}
    raise ValueError(f"unknown fault {fault}")


FAULTS: dict[str, FaultSpec] = {
    f.name: f
    for f in [
        FaultSpec(
            "latency", "chaos_api", ["inventory-service", "payment-service"], ["latency_regression"]
        ),
        FaultSpec(
            "error_rate",
            "chaos_api",
            ["payment-service", "inventory-service", "order-service"],
            ["application_errors"],
        ),
        FaultSpec(
            "slow_query",
            "chaos_api",
            ["inventory-service", "payment-service"],
            ["database_slow_queries"],
        ),
        FaultSpec(
            "pool_exhaustion",
            "chaos_api",
            ["payment-service", "inventory-service"],
            ["connection_pool_exhaustion"],
        ),
        FaultSpec(
            "upstream_timeout",
            "chaos_api",
            ["payment-gateway-mock"],
            ["upstream_dependency"],
            expected_for={"payment-gateway-mock": ["payment-service", "payment-gateway-mock"]},
        ),
        FaultSpec(
            "bad_deploy",
            "deploy",
            ["payment-service", "inventory-service", "order-service"],
            ["bad_deploy", "application_errors"],
            backends=("compose",),
        ),
        FaultSpec(
            "cache_outage",
            "toxiproxy_disable",
            ["inventory-cache"],
            ["cache_failure"],
            expected_for={"inventory-cache": ["inventory-service"]},
        ),
        FaultSpec("queue_backlog", "worker_chaos_api", ["notification-worker"], ["queue_backlog"]),
        FaultSpec(
            "memory_leak",
            "chaos_api",
            ["payment-service", "inventory-service", "order-service"],
            ["resource_exhaustion"],
        ),
        FaultSpec(
            "network_loss",
            "toxiproxy_reset",
            ["payment-api"],
            ["network"],
            expected_for={"payment-api": ["order-service", "payment-service"]},
        ),
        # Chaos Mesh (ADR 0010), Kubernetes only.
        FaultSpec(
            "pod_kill",
            "chaos_mesh",
            ["payment-service", "inventory-service", "order-service"],
            ["crash_restart"],
            backends=("k8s",),
        ),
        FaultSpec(
            "network_delay",
            "chaos_mesh",
            ["payment-service"],
            ["network", "upstream_dependency"],
            expected_for={"payment-service": ["order-service", "payment-service"]},
            backends=("k8s",),
        ),
        FaultSpec(
            "cpu_stress",
            "chaos_mesh",
            ["payment-service", "inventory-service", "order-service"],
            ["resource_exhaustion", "latency_regression"],
            backends=("k8s",),
        ),
    ]
}

# Services whose faults stay in separate incidents (not within one hop of each other).
UNRELATED_PAIRS = [("payment-service", "inventory-service"), ("inventory-cache", "payment-service")]


@dataclass(frozen=True)
class Scenario:
    """One capture run: zero, one or two injections, plus an optional decoy deploy."""

    id: str
    kind: Literal["single", "concurrent", "decoy_deploy", "noise"]
    injections: list[Injection]
    decoy_deploy: str | None = None


def plan(
    count: int, seed: int, duration_s: int = 240, backend: Backend = "compose"
) -> list[Scenario]:
    """Balanced over the backend's faults; ~15% hard cases (concurrent, decoy deploy, noise)."""
    rng = random.Random(seed)
    names = sorted(n for n, f in FAULTS.items() if backend in f.backends)
    out: list[Scenario] = []
    singles = seed  # rotate through the faults; seed offsets batches that run in parallel
    for i in range(count):
        sid = f"s{seed}-{i:03d}"
        roll = rng.random()
        if roll < 0.05:
            out.append(Scenario(sid, "noise", []))
        elif roll < 0.10:
            a = FAULTS["error_rate"].sample(rng, duration_s)
            a = Injection(
                **{
                    **a.__dict__,
                    "target": "payment-service",
                    "expected_services": ["payment-service"],
                }
            )
            b = FAULTS["slow_query"].sample(rng, duration_s)
            b = Injection(
                **{
                    **b.__dict__,
                    "target": "inventory-service",
                    "params": {"table": "items", "hold_ms": 2000},
                    "expected_services": ["inventory-service"],
                }
            )
            out.append(Scenario(sid, "concurrent", [a, b]))
        elif roll < 0.15 and backend == "compose":
            inj = FAULTS[rng.choice(["latency", "error_rate", "pool_exhaustion"])].sample(
                rng, duration_s
            )
            decoy = "inventory-service" if inj.target != "inventory-service" else "payment-service"
            out.append(Scenario(sid, "decoy_deploy", [inj], decoy_deploy=decoy))
        else:
            out.append(
                Scenario(
                    sid, "single", [FAULTS[names[singles % len(names)]].sample(rng, duration_s)]
                )
            )
            singles += 1
    return out

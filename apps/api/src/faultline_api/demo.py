"""Public "break it" demo (ADR 0011): five curated faults, strictly limited.

Rules, enforced here under one advisory lock: one fault at a time for everyone, each stops
by itself after DEMO_FAULT_S, then a cooldown; at most N injections per visitor per hour
(visitor = salted hash of the client IP). Only these faults and parameters are reachable.
The target system is touched only through its chaos endpoints and Toxiproxy.
"""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.models import DemoRun
from faultline_api.settings import Settings

DEMO_LOCK = 727003
PORTS = {"payment-service": 8082, "inventory-service": 8083, "payment-gateway-mock": 8085}


@dataclass(frozen=True)
class DemoFault:
    id: str
    title: str
    description: str
    expect: str
    service: str  # chaos API target, or "toxiproxy:<proxy>"
    type: str
    params: dict[str, Any]


MENU: tuple[DemoFault, ...] = (
    DemoFault(
        "payment-latency",
        "Slow down payments",
        "payment-service answers every request about 1.2 s late.",
        "A latency incident on payment-service and order-service within about 2 minutes.",
        "payment-service",
        "latency",
        {"ms": 1200},
    ),
    DemoFault(
        "payment-errors",
        "Break payments",
        "40% of payment requests fail with 503.",
        "An error-rate incident on payment-service, with order-service failing as a result.",
        "payment-service",
        "error_rate",
        {"ratio": 0.4, "status": 503},
    ),
    DemoFault(
        "inventory-slow-queries",
        "Lock the inventory table",
        "Another connection holds row locks on inventory's items table.",
        "Slow database queries and higher latency on inventory-service.",
        "inventory-service",
        "slow_query",
        {"table": "items", "hold_ms": 1500},
    ),
    DemoFault(
        "inventory-cache-outage",
        "Cut inventory's cache",
        "Redis becomes unreachable for inventory-service; reads fall back to Postgres.",
        "A cache incident on inventory-service.",
        "toxiproxy:inventory-cache",
        "disable",
        {},
    ),
    DemoFault(
        "gateway-timeout",
        "Hang the payment gateway",
        "The external payment gateway stops answering for 20 s per call.",
        "Upstream failures and latency on payment-service.",
        "payment-gateway-mock",
        "upstream_timeout",
        {"ms": 20000},
    ),
)
BY_ID = {f.id: f for f in MENU}


class DemoRefusedError(Exception):
    def __init__(self, status: int, message: str, retry_after_s: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after_s = retry_after_s


def visitor_id(settings: Settings, client_ip: str) -> str:
    salt = settings.demo_ip_salt.get_secret_value() or settings.session_secret.get_secret_value()
    return hashlib.sha256(f"{salt}:{client_ip}".encode()).hexdigest()


async def active_run(session: AsyncSession, now: datetime) -> DemoRun | None:
    return await session.scalar(
        select(DemoRun)
        .where(DemoRun.stopped_at.is_(None), DemoRun.ends_at > now)
        .order_by(DemoRun.started_at.desc())
        .limit(1)
    )


async def status(
    session: AsyncSession, settings: Settings, visitor: str, now: datetime
) -> dict[str, Any]:
    run = await active_run(session, now)
    last_end = await session.scalar(
        select(func.max(func.coalesce(DemoRun.stopped_at, DemoRun.ends_at)))
    )
    cooldown_until = last_end + timedelta(seconds=settings.demo_cooldown_s) if last_end else None
    used = await session.scalar(
        select(func.count()).where(
            DemoRun.visitor == visitor, DemoRun.started_at > now - timedelta(hours=1)
        )
    )
    return {
        "enabled": settings.demo_enabled,
        "menu": [
            {"id": f.id, "title": f.title, "description": f.description, "expect": f.expect}
            for f in MENU
        ],
        "active": None
        if run is None
        else {
            "id": str(run.id),
            "fault": run.fault,
            "title": BY_ID[run.fault].title if run.fault in BY_ID else run.fault,
            "started_at": run.started_at.isoformat(),
            "ends_at": run.ends_at.isoformat(),
        },
        "cooldown_until": cooldown_until.isoformat()
        if run is None and cooldown_until and cooldown_until > now
        else None,
        "remaining_for_you": max(0, settings.demo_per_visitor_per_hour - int(used or 0)),
    }


async def _apply(
    settings: Settings, http: httpx.AsyncClient, fault: DemoFault, duration_s: int
) -> str | None:
    if fault.service.startswith("toxiproxy:"):
        proxy = fault.service.split(":", 1)[1]
        resp = await http.post(
            f"{settings.demo_toxiproxy_url}/proxies/{proxy}", json={"enabled": False}
        )
        resp.raise_for_status()
        return None
    url = settings.demo_service_url_template.format(
        service=fault.service, port=PORTS[fault.service]
    )
    resp = await http.post(
        f"{url}/chaos/faults",
        json={"type": fault.type, "params": fault.params, "duration_s": duration_s},
        headers={"x-chaos-token": settings.demo_chaos_token.get_secret_value()},
    )
    resp.raise_for_status()
    return str(resp.json()["id"])


async def _undo(
    settings: Settings, http: httpx.AsyncClient, fault: DemoFault, handle: str | None
) -> None:
    if fault.service.startswith("toxiproxy:"):
        proxy = fault.service.split(":", 1)[1]
        await http.post(f"{settings.demo_toxiproxy_url}/proxies/{proxy}", json={"enabled": True})
        return
    if handle:
        url = settings.demo_service_url_template.format(
            service=fault.service, port=PORTS[fault.service]
        )
        await http.delete(
            f"{url}/chaos/faults/{handle}",
            headers={"x-chaos-token": settings.demo_chaos_token.get_secret_value()},
        )


async def start(
    session: AsyncSession, settings: Settings, http: httpx.AsyncClient, fault_id: str, visitor: str
) -> DemoRun:
    """Apply a menu fault if every rule allows it. Caller commits; DemoRefusedError otherwise."""
    if not settings.demo_enabled:
        raise DemoRefusedError(404, "the demo is not enabled")
    fault = BY_ID.get(fault_id)
    if fault is None:
        raise DemoRefusedError(422, "unknown fault")
    now = datetime.now(UTC)
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": DEMO_LOCK})
    if (run := await active_run(session, now)) is not None:
        raise DemoRefusedError(
            409, "something is already broken", int((run.ends_at - now).total_seconds()) + 1
        )
    last_end = await session.scalar(
        select(func.max(func.coalesce(DemoRun.stopped_at, DemoRun.ends_at)))
    )
    if last_end and (cool := last_end + timedelta(seconds=settings.demo_cooldown_s)) > now:
        raise DemoRefusedError(
            429, "cooling down after the last fault", int((cool - now).total_seconds()) + 1
        )
    used = await session.scalar(
        select(func.count()).where(
            DemoRun.visitor == visitor, DemoRun.started_at > now - timedelta(hours=1)
        )
    )
    if (used or 0) >= settings.demo_per_visitor_per_hour:
        raise DemoRefusedError(429, "hourly limit reached for you", 3600)
    try:
        handle = await _apply(settings, http, fault, settings.demo_fault_s)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise DemoRefusedError(502, "could not reach the target system") from exc
    run = DemoRun(
        id=uuid.uuid4(),
        fault=fault.id,
        visitor=visitor,
        handle=handle,
        started_at=now,
        ends_at=now + timedelta(seconds=settings.demo_fault_s),
    )
    session.add(run)
    return run


async def stop(
    session: AsyncSession, settings: Settings, http: httpx.AsyncClient, run_id: uuid.UUID
) -> bool:
    """Undo a run (idempotent). Chaos API faults also expire on their own."""
    run = await session.get(DemoRun, run_id, with_for_update=True)
    if run is None or run.stopped_at is not None:
        return False
    fault = BY_ID.get(run.fault)
    if fault:
        try:
            await _undo(settings, http, fault, run.handle)
        except httpx.HTTPError:
            if fault.service.startswith("toxiproxy:"):
                raise  # a disabled proxy never heals itself: the next sweep retries
            # chaos API faults expire on their own
    run.stopped_at = datetime.now(UTC)
    return True


async def expired(session: AsyncSession, now: datetime) -> list[uuid.UUID]:
    rows = await session.execute(
        select(DemoRun.id).where(DemoRun.stopped_at.is_(None), DemoRun.ends_at <= now)
    )
    return [r[0] for r in rows]

"""Fault switches for the worker (same API as the NestJS services, ADR 0006).

Supported: `latency` (slower sends) and `error_rate` (send failures, which exercise retries
and the DLQ). The routes exist only when CHAOS_ENABLED=true, need X-Chaos-Token, and are never
instrumented or logged: Faultline can only see a fault's effects.
"""

import asyncio
import hmac
import os
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from aiohttp import web
from pydantic import BaseModel, Field, ValidationError


class LatencyParams(BaseModel):
    ms: Annotated[int, Field(ge=1, le=30_000)]
    jitter_ms: Annotated[int, Field(ge=0, le=10_000)] = 0


class ErrorRateParams(BaseModel):
    ratio: Annotated[float, Field(ge=0, le=1)]


class ActivateFault(BaseModel):
    type: Literal["latency", "error_rate"]
    params: dict[str, object] = {}
    duration_s: Annotated[int, Field(ge=1, le=3_600)] = 300


@dataclass
class ActiveFault:
    type: Literal["latency", "error_rate"]
    params: LatencyParams | ErrorRateParams
    expires_at: datetime
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def as_json(self) -> dict[str, object]:
        return {
            "id": self.id,
            "type": self.type,
            "params": self.params.model_dump(),
            "startedAt": self.started_at.isoformat(),
            "expiresAt": self.expires_at.isoformat(),
        }


class SendFailedError(Exception):
    """What a real notification provider outage looks like to the worker."""


class FaultRegistry:
    def __init__(self) -> None:
        self._faults: dict[str, ActiveFault] = {}

    def add(self, fault: ActiveFault) -> None:
        self._faults[fault.id] = fault

    def remove(self, fault_id: str) -> bool:
        return self._faults.pop(fault_id, None) is not None

    def active(self) -> list[ActiveFault]:
        now = datetime.now(UTC)
        for fid in [fid for fid, f in self._faults.items() if f.expires_at <= now]:
            del self._faults[fid]
        return list(self._faults.values())

    async def before_send(self) -> None:
        """Applies active faults to one send: may sleep, may raise SendFailedError."""
        for fault in self.active():
            if isinstance(fault.params, LatencyParams):
                jitter = random.random() * fault.params.jitter_ms  # noqa: S311 (not crypto)
                await asyncio.sleep((fault.params.ms + jitter) / 1000)
            elif random.random() < fault.params.ratio:  # noqa: S311
                raise SendFailedError("notification provider returned 503")


def _authorized(request: web.Request) -> bool:
    expected = os.environ.get("CHAOS_TOKEN", "")
    given = request.headers.get("x-chaos-token", "")
    return len(expected) >= 12 and hmac.compare_digest(given.encode(), expected.encode())


def add_chaos_routes(app: web.Application, registry: FaultRegistry) -> None:
    if os.environ.get("CHAOS_ENABLED") != "true":
        return

    def unauthorized() -> web.Response:
        return web.json_response({"statusCode": 401, "message": "Unauthorized"}, status=401)

    async def activate(request: web.Request) -> web.Response:
        if not _authorized(request):
            return unauthorized()
        try:
            body = ActivateFault.model_validate(await request.json())
            params: LatencyParams | ErrorRateParams = (
                LatencyParams.model_validate(body.params)
                if body.type == "latency"
                else ErrorRateParams.model_validate(body.params)
            )
        except (ValidationError, ValueError) as err:
            return web.json_response({"statusCode": 400, "message": str(err)[:500]}, status=400)
        fault = ActiveFault(
            type=body.type,
            params=params,
            expires_at=datetime.now(UTC) + timedelta(seconds=body.duration_s),
        )
        registry.add(fault)
        return web.json_response(fault.as_json(), status=201)

    async def list_faults(request: web.Request) -> web.Response:
        if not _authorized(request):
            return unauthorized()
        return web.json_response([f.as_json() for f in registry.active()])

    async def stop(request: web.Request) -> web.Response:
        if not _authorized(request):
            return unauthorized()
        if not registry.remove(request.match_info["fault_id"]):
            return web.json_response({"statusCode": 404, "message": "Not Found"}, status=404)
        return web.Response(status=204)

    app.router.add_post("/chaos/faults", activate)
    app.router.add_get("/chaos/faults", list_faults)
    app.router.add_delete("/chaos/faults/{fault_id}", stop)

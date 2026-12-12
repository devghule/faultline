"""Public "break it" endpoints (ADR 0011). No sign-in; limits live in faultline_api.demo."""

from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api import demo
from faultline_api.auth import require_csrf_header
from faultline_api.db import get_session
from faultline_api.settings import Settings, get_settings

router = APIRouter(prefix="/api/demo", tags=["demo"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def client_ip(request: Request, trusted_proxy_hops: int) -> str:
    """The visitor's IP for rate limiting.

    Each trusted proxy appends the address it saw to X-Forwarded-For, so the entry
    added by the outermost trusted proxy is the n-th from the right. Entries to its
    left were written by the client and can be anything.
    """
    peer = request.client.host if request.client else "unknown"
    if trusted_proxy_hops == 0:
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if len(hops) < trusted_proxy_hops:
        return peer
    return hops[-trusted_proxy_hops]


@router.get("")
async def demo_status(
    request: Request, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    visitor = demo.visitor_id(settings, client_ip(request, settings.trusted_proxy_hops))
    return await demo.status(session, settings, visitor, datetime.now(UTC))


class BreakRequest(BaseModel):
    fault: str


@router.post(
    "/faults", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_csrf_header)]
)
async def break_something(
    body: BreakRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    visitor = demo.visitor_id(settings, client_ip(request, settings.trusted_proxy_hops))
    try:
        async with session.begin(), httpx.AsyncClient(timeout=10) as http:
            run = await demo.start(session, settings, http, body.fault, visitor)
    except demo.DemoRefusedError as exc:
        headers = {"Retry-After": str(exc.retry_after_s)} if exc.retry_after_s else None
        raise HTTPException(exc.status, str(exc), headers=headers) from exc
    return {"id": str(run.id), "fault": run.fault, "ends_at": run.ends_at.isoformat()}

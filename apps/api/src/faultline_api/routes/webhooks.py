"""Alertmanager webhook (ADR 0007): authenticate, store idempotently, enqueue, return fast."""

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.db import get_session
from faultline_api.ingest import AmWebhook, ingest
from faultline_api.jobs import alert_resolved_task, group_alert_task
from faultline_api.settings import get_settings

router = APIRouter(tags=["webhooks"])


def require_webhook_token(authorization: Annotated[str | None, Header()] = None) -> None:
    expected = get_settings().alert_webhook_token.get_secret_value()
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid webhook token")


@router.post(
    "/webhooks/alertmanager",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_webhook_token)],
)
async def alertmanager_webhook(
    payload: AmWebhook, session: Annotated[AsyncSession, Depends(get_session)]
) -> dict[str, int]:
    async with session.begin():
        results = await ingest(session, payload)
    # Enqueued after commit. If this fails, the sweep job groups the alert within a minute.
    for r in results:
        if r.transition in ("new_firing", "refire"):
            await group_alert_task.defer_async(alert_id=str(r.alert_id))
        elif r.transition == "resolved":
            await alert_resolved_task.defer_async(alert_id=str(r.alert_id))
    return {"received": len(results), "changed": sum(r.transition != "unchanged" for r in results)}

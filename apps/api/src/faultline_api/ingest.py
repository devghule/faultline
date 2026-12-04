"""Alertmanager webhook payload and idempotent alert ingestion (ADR 0007)."""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.service_map import service_from_labels

# Alertmanager sends this for "not ended yet".
ZERO_TIME_YEAR = 1


class AmAlert(BaseModel):
    status: Literal["firing", "resolved"]
    labels: dict[str, str]
    annotations: dict[str, str] = {}
    starts_at: datetime = Field(alias="startsAt")
    ends_at: datetime | None = Field(default=None, alias="endsAt")
    fingerprint: str = Field(min_length=1, max_length=64)

    def end(self) -> datetime | None:
        return None if self.ends_at is None or self.ends_at.year <= ZERO_TIME_YEAR else self.ends_at


class AmWebhook(BaseModel):
    """https://prometheus.io/docs/alerting/latest/configuration/#webhook_config"""

    version: str = "4"
    status: Literal["firing", "resolved"]
    alerts: list[AmAlert] = Field(max_length=1000)


@dataclass(frozen=True)
class Ingested:
    alert_id: uuid.UUID
    transition: Literal["new_firing", "resolved", "refire", "unchanged"]


UPSERT = text(
    """
    WITH prev AS (
      SELECT status FROM alerts WHERE fingerprint = :fingerprint AND starts_at = :starts_at
    )
    INSERT INTO alerts (id, fingerprint, alertname, status, severity, service, labels, annotations,
                        starts_at, ends_at)
    VALUES (:id, :fingerprint, :alertname, :status, :severity, :service, CAST(:labels AS jsonb),
            CAST(:annotations AS jsonb), :starts_at, :ends_at)
    ON CONFLICT (fingerprint, starts_at) DO UPDATE
       SET status = EXCLUDED.status, ends_at = EXCLUDED.ends_at,
           annotations = EXCLUDED.annotations, last_seen_at = now()
    RETURNING id, (SELECT status FROM prev) AS previous_status
    """
)


async def ingest(session: AsyncSession, payload: AmWebhook) -> list[Ingested]:
    """Stores every alert once per (fingerprint, startsAt); re-sends only refresh it."""
    results: list[Ingested] = []
    for a in payload.alerts:
        row = (
            await session.execute(
                UPSERT,
                {
                    "id": uuid.uuid4(),
                    "fingerprint": a.fingerprint,
                    "alertname": a.labels.get("alertname", "unknown")[:200],
                    "status": a.status,
                    "severity": a.labels.get("severity", "warning")[:20],
                    "service": service_from_labels(a.labels),
                    "labels": json.dumps(a.labels),
                    "annotations": json.dumps(a.annotations),
                    "starts_at": a.starts_at,
                    "ends_at": a.end(),
                },
            )
        ).one()
        previous = row.previous_status
        transition: Literal["new_firing", "resolved", "refire", "unchanged"]
        if previous is None:
            transition = "new_firing" if a.status == "firing" else "resolved"
        elif previous != a.status:
            transition = "resolved" if a.status == "resolved" else "refire"
        else:
            transition = "unchanged"
        results.append(Ingested(row.id, transition))
    return results

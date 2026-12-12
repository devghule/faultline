from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.models import Evidence, Incident, LlmCacheEntry
from faultline_api.retention import prune

NOW = datetime.now(UTC)
DAY = timedelta(days=1)


async def test_prune_trims_old_evidence_and_cache_but_keeps_rows(session: AsyncSession) -> None:
    old = Incident(
        title="old",
        services=["payment-service"],
        opened_at=NOW - 60 * DAY,
        last_activity_at=NOW - 60 * DAY,
        status="resolved",
        resolved_at=NOW - 40 * DAY,
    )
    recent = Incident(
        title="recent",
        services=["payment-service"],
        opened_at=NOW - 2 * DAY,
        last_activity_at=NOW - 2 * DAY,
        status="resolved",
        resolved_at=NOW - DAY,
    )
    session.add_all([old, recent])
    await session.flush()

    def ev(incident: Incident) -> Evidence:
        return Evidence(
            incident_id=incident.id,
            kind="metric_window",
            service="payment-service",
            title="5xx ratio",
            source="prometheus",
            query="q",
            window_start=NOW,
            window_end=NOW,
            dedupe_key=f"metric:{incident.title}",
            data={"summary": {"unit": "ratio"}, "points": [[1, 0.5]]},
        )

    old_ev, recent_ev = ev(old), ev(recent)
    session.add_all(
        [
            old_ev,
            recent_ev,
            LlmCacheEntry(key="a" * 64, response={}, created_at=NOW - 40 * DAY),
            LlmCacheEntry(key="b" * 64, response={}, created_at=NOW),
        ]
    )
    await session.commit()
    old_id, recent_id = old_ev.id, recent_ev.id  # read before expire_all: no lazy load later

    pruned = await prune(
        session, NOW, jobs_after=7 * DAY, cache_after=30 * DAY, evidence_after=30 * DAY
    )
    await session.commit()

    assert pruned.cache_entries == 1
    assert pruned.evidence_trimmed == 1
    session.expire_all()
    old_data = (await session.get_one(Evidence, old_id)).data
    assert old_data == {"summary": {"unit": "ratio"}, "trimmed": True}
    assert "points" in (await session.get_one(Evidence, recent_id)).data
    keys = (await session.scalars(select(LlmCacheEntry.key))).all()
    assert keys == ["b" * 64]

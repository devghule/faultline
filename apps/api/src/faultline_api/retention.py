"""Keeps Faultline's database from growing forever (production review, MUST list).

Three things grow without bound: finished queue jobs, the LLM response cache and the raw
series/log lines stored with evidence. Evidence rows themselves are never deleted, because
hypotheses cite them by id; only their bulky payload keys are dropped once the incident has been
resolved for a while, keeping the title, query, link and summary.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

BULKY_EVIDENCE_KEYS = ("points", "lines")


@dataclass(frozen=True)
class Pruned:
    jobs: int
    cache_entries: int
    evidence_trimmed: int


async def prune(
    session: AsyncSession,
    now: datetime,
    *,
    jobs_after: timedelta,
    cache_after: timedelta,
    evidence_after: timedelta,
) -> Pruned:
    jobs = await session.execute(
        text(
            """
            DELETE FROM procrastinate_jobs j
            WHERE j.status IN ('succeeded', 'failed', 'cancelled', 'aborted')
              AND NOT EXISTS (
                SELECT 1 FROM procrastinate_events e
                WHERE e.job_id = j.id AND e.at >= :cutoff
              )
            """
        ),
        {"cutoff": now - jobs_after},
    )
    cache = await session.execute(
        text("DELETE FROM llm_cache WHERE created_at < :cutoff"),
        {"cutoff": now - cache_after},
    )
    evidence = await session.execute(
        text(
            """
            UPDATE evidence ev
            SET data = (ev.data - 'points' - 'lines') || '{"trimmed": true}'::jsonb
            FROM incidents i
            WHERE ev.incident_id = i.id
              AND i.status = 'resolved'
              AND i.resolved_at < :cutoff
              AND (ev.data ? 'points' OR ev.data ? 'lines')
            """
        ),
        {"cutoff": now - evidence_after},
    )
    return Pruned(
        jobs=jobs.rowcount,  # type: ignore[attr-defined]
        cache_entries=cache.rowcount,  # type: ignore[attr-defined]
        evidence_trimmed=evidence.rowcount,  # type: ignore[attr-defined]
    )

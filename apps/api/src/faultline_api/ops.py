"""Faultline's view of itself (ADR 0016): Prometheus metrics read from its own database.

Everything here is a gauge computed at scrape time from Postgres, so the numbers stay correct
across API restarts and need no metrics library. Prometheus scrapes /metrics inside the cluster;
the ingress does not route it.
"""

from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.settings import Settings

WORKER_ALIVE_WITHIN = timedelta(seconds=60)


async def metrics_text(session: AsyncSession, settings: Settings) -> str:
    lines: list[str] = []

    def gauge(name: str, help_: str, samples: list[tuple[dict[str, str], float]]) -> None:
        lines.append(f"# HELP {name} {help_}")
        lines.append(f"# TYPE {name} gauge")
        for labels, value in samples:
            label_text = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
            lines.append(f"{name}{{{label_text}}} {value:g}" if label_text else f"{name} {value:g}")

    age = await session.scalar(
        text("SELECT EXTRACT(EPOCH FROM now() - max(last_heartbeat)) FROM procrastinate_workers")
    )
    alive = age is not None and float(age) < WORKER_ALIVE_WITHIN.total_seconds()
    gauge(
        "faultline_worker_up",
        "1 if a job worker sent a heartbeat in the last 60s.",
        [({}, 1.0 if alive else 0.0)],
    )

    rows = (
        await session.execute(
            text(
                """
                SELECT j.queue_name,
                       count(*) AS todo,
                       COALESCE(EXTRACT(EPOCH FROM now() - min(COALESCE(j.scheduled_at, e.at))), 0)
                FROM procrastinate_jobs j
                LEFT JOIN procrastinate_events e ON e.job_id = j.id AND e.type = 'deferred'
                WHERE j.status = 'todo' AND COALESCE(j.scheduled_at, now()) <= now()
                GROUP BY j.queue_name
                """
            )
        )
    ).all()
    gauge(
        "faultline_jobs_waiting",
        "Jobs ready to run but not started, per queue.",
        [({"queue": q}, float(n)) for q, n, _ in rows],
    )
    gauge(
        "faultline_job_oldest_wait_seconds",
        "How long the oldest ready job has waited, per queue.",
        [({"queue": q}, float(a)) for q, _, a in rows],
    )

    running = await session.scalar(
        text(
            "SELECT COALESCE(EXTRACT(EPOCH FROM now() - min(COALESCE(started_at, created_at))), 0)"
            " FROM investigations WHERE status IN ('queued', 'running')"
        )
    )
    gauge(
        "faultline_investigation_oldest_open_seconds",
        "Age of the oldest investigation still queued or running.",
        [({}, float(running or 0))],
    )
    outcomes = (
        await session.execute(
            text(
                "SELECT status, count(*) FROM investigations"
                " WHERE finished_at > now() - interval '1 hour' GROUP BY status"
            )
        )
    ).all()
    gauge(
        "faultline_investigations_finished_1h",
        "Investigations finished in the last hour, by outcome.",
        [({"status": s}, float(n)) for s, n in outcomes],
    )
    db_size = await session.scalar(text("SELECT pg_database_size(current_database())"))
    gauge("faultline_db_size_bytes", "Size of Faultline's database.", [({}, float(db_size or 0))])
    gauge(
        "faultline_db_volume_bytes",
        "Size of the volume the database lives on (DB_VOLUME_BYTES).",
        [({}, float(settings.db_volume_bytes))],
    )
    tokens = await session.scalar(
        text("SELECT tokens FROM llm_daily_usage WHERE day = (now() AT TIME ZONE 'UTC')::date")
    )
    gauge("faultline_llm_tokens_today", "LLM tokens used today (UTC).", [({}, float(tokens or 0))])
    gauge(
        "faultline_llm_tokens_daily_limit",
        "Daily LLM token budget (LLM_MAX_DAILY_TOKENS).",
        [({}, float(settings.llm_max_daily_tokens))],
    )
    return "\n".join(lines) + "\n"

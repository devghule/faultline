"""Liveness probe for the job worker (ADR 0016).

Exits 1 only when the worker's own heartbeat in Postgres is stale. If the database itself is
unreachable it exits 0: restarting the worker would not fix the database.

    python -m faultline_api.worker_probe
"""

import sys

import psycopg

from faultline_api.settings import get_settings

STALE_AFTER_S = 120


def main() -> int:
    try:
        with psycopg.connect(get_settings().sync_database_url, connect_timeout=5) as conn:
            row = conn.execute(
                "SELECT EXTRACT(EPOCH FROM now() - max(last_heartbeat)) FROM procrastinate_workers"
            ).fetchone()
    except psycopg.Error as exc:
        print(f"database unreachable, not judging the worker: {exc}", file=sys.stderr)
        return 0
    age = row[0] if row else None
    if age is None or float(age) > STALE_AFTER_S:
        print(f"worker heartbeat stale: {age}s", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

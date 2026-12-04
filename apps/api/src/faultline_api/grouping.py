"""Grouping decision (ADR 0007): same window + same service or one hop in the service graph."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from faultline_api.service_graph import ServiceGraph


@dataclass(frozen=True)
class OpenIncident:
    id: uuid.UUID
    services: list[str]
    last_activity_at: datetime


def choose_incident(
    service: str | None,
    fired_at: datetime,
    open_incidents: list[OpenIncident],
    graph: ServiceGraph,
    window: timedelta,
) -> uuid.UUID | None:
    """Returns the incident the alert belongs to, or None to open a new one.

    Among candidates, the most recently active incident wins. An alert with no known service
    only joins an incident on time if exactly one incident is active.
    """
    in_window = [i for i in open_incidents if abs(fired_at - i.last_activity_at) <= window]
    if service is None:
        return in_window[0].id if len(in_window) == 1 else None
    related = [i for i in in_window if any(graph.related(service, s) for s in i.services)]
    if not related:
        return None
    return max(related, key=lambda i: i.last_activity_at).id

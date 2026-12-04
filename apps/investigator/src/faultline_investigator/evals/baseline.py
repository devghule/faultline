"""Rule-based baseline ranker (ADR 0009): what the AI must beat. No LLM.

It reads only the incident context the AI also gets: alerts are mapped to the kind of
cause they most often indicate, a deploy on an alerting service suggests a bad release,
and services are ranked by how specific and how many of their signals fired.
"""

import json
import re
from collections import defaultdict

from faultline_investigator.models import Category, Hypothesis, IncidentContext

# alertname -> (category, specificity). More specific alerts outrank generic symptoms.
ALERT_RULES: dict[str, tuple[Category, float]] = {
    "CacheUnavailable": (Category.CACHE_FAILURE, 9),
    "PodRestarting": (Category.CRASH_RESTART, 9),
    "DBPoolSaturated": (Category.CONNECTION_POOL_EXHAUSTION, 8),
    "SlowDatabaseQueries": (Category.DATABASE_SLOW_QUERIES, 8),
    "MemoryGrowing": (Category.RESOURCE_EXHAUSTION, 8),
    "QueueBacklog": (Category.QUEUE_BACKLOG, 8),
    "OutboxBacklog": (Category.QUEUE_BACKLOG, 6),
    "MessagesDeadLettered": (Category.QUEUE_BACKLOG, 5),
    "NotificationsFailing": (Category.APPLICATION_ERRORS, 5),
    "EventLoopLag": (Category.RESOURCE_EXHAUSTION, 6),
    "UpstreamCallsFailing": (Category.UPSTREAM_DEPENDENCY, 6),
    "UpstreamCallsSlow": (Category.UPSTREAM_DEPENDENCY, 6),
    "HighLatencyP95": (Category.LATENCY_REGRESSION, 4),
    "HighErrorRate": (Category.APPLICATION_ERRORS, 4),
    "SLOFastBurn": (Category.APPLICATION_ERRORS, 2),
    "SLOSlowBurn": (Category.APPLICATION_ERRORS, 1),
}
DEPLOY_WEIGHT = 7.0
CHANGE_WEIGHT = 1.0
_SUMMARY = re.compile(r"summary=(\{.*?\}) samples=")


def _changed(summary_text: str) -> bool:
    m = _SUMMARY.search(summary_text)
    if not m:
        return False
    try:
        return bool(json.loads(m.group(1)).get("changed"))
    except json.JSONDecodeError:
        return False


def rank(ctx: IncidentContext, limit: int = 3) -> list[Hypothesis]:
    scores: dict[tuple[str, Category], float] = defaultdict(float)
    cites: dict[tuple[str, Category], list[str]] = defaultdict(list)
    changed_by_service: dict[str, list[str]] = defaultdict(list)
    for e in ctx.evidence:
        if e.service and e.kind == "metric_window" and _changed(e.summary):
            changed_by_service[e.service].append(e.id)

    alerting = set()
    for a in ctx.alerts:
        if a.service is None or a.name not in ALERT_RULES:
            continue
        category, weight = ALERT_RULES[a.name]
        key = (a.service, category)
        scores[key] += weight
        alerting.add(a.service)
        cites[key].extend(changed_by_service.get(a.service, [])[:2])

    for e in ctx.evidence:
        if e.kind == "deploy" and e.service in alerting:
            key = (e.service, Category.BAD_DEPLOY)
            scores[key] += DEPLOY_WEIGHT
            cites[key].append(e.id)

    for service, ids in changed_by_service.items():
        for key in [k for k in scores if k[0] == service]:
            scores[key] += CHANGE_WEIGHT * min(len(ids), 3)

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    total = sum(s for _, s in ranked) or 1.0
    return [
        Hypothesis(
            title=f"{category.value.replace('_', ' ')} in {service}",
            service=service,
            category=category,
            confidence=round(score / total, 3),
            evidence_ids=list(dict.fromkeys(cites[(service, category)]))[:5],
            reasoning="rule-based baseline",
            next_checks=[],
        )
        for (service, category), score in ranked
    ]

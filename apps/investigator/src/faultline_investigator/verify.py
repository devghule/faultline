"""Citation guardrail (CLAUDE.md): a hypothesis must cite evidence IDs that exist."""

from faultline_investigator.models import DroppedHypothesis, Hypothesis

MAX_HYPOTHESES = 3


def verify(
    hypotheses: list[Hypothesis], known_ids: set[str], services: set[str]
) -> tuple[list[Hypothesis], list[DroppedHypothesis]]:
    kept: list[Hypothesis] = []
    dropped: list[DroppedHypothesis] = []
    for h in hypotheses:
        valid = list(dict.fromkeys(i for i in h.evidence_ids if i in known_ids))
        invalid = [i for i in h.evidence_ids if i not in known_ids]
        if not valid:
            reason = "cites unknown evidence ids" if invalid else "cites no evidence"
            dropped.append(DroppedHypothesis(title=h.title, reason=reason))
            continue
        service = h.service if h.service in services else None
        kept.append(h.model_copy(update={"evidence_ids": valid, "service": service}))
    kept.sort(key=lambda h: h.confidence, reverse=True)
    for h in kept[MAX_HYPOTHESES:]:
        dropped.append(DroppedHypothesis(title=h.title, reason="beyond top 3"))
    return kept[:MAX_HYPOTHESES], dropped

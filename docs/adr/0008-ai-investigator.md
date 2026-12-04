# ADR 0008: AI investigator design (M3)

- **Status:** accepted
- **Date:** 2026-12-04

## Context

M2 turns alerts into incidents with evidence. M3 adds ranked root-cause hypotheses. It must
work on free tiers (ADR 0004), keep guardrails in our own code (ADR 0003), treat telemetry
as untrusted, and be measurable before the Chaos Lab exists (M4).

## Decision

**Package boundary.** `apps/investigator` (`faultline_investigator`) holds the LLM layer and
the LangGraph workflow and has no database or HTTP framework code. The API owns
persistence, jobs and the concrete read-only tools, and injects them.

**When it runs.** An investigation starts when an incident opens and again when it gains a
service (debounced, at most one queued per incident), plus a manual re-run. Each run is a
row in `investigations` with status, provider/model used, token and call usage, and errors.

**Workflow (LangGraph, fixed graph).**
1. `triage`: summarise evidence into suspect services and signals; propose up to 4
   follow-up queries from a fixed menu.
2. `tools`: run the proposed queries through read-only tools (PromQL instant/range, LogQL,
   TraceQL search, deploy lookup). Results are stored as new evidence with stable IDs, so
   they can be cited.
3. `hypothesize`: up to 3 ranked hypotheses, each with confidence (0-1), cited evidence
   IDs, reasoning and next checks.
4. `verify`: drop any hypothesis citing an unknown evidence ID (no LLM call), clamp and
   re-rank.

**Provider layer (own code).** Gemini Flash first, then Groq, then OpenRouter free models
(`LLM_PROVIDER_ORDER`). Fallback on errors, rate limits and invalid structured output.
Budgets: per run (LLM calls, tokens, tool calls) and per day (tokens), enforced before each
call. Response cache keyed by (provider, model, prompt hash, params). Every call is traced
as an OpenTelemetry span and recorded with usage.

**Guardrails.**
- Telemetry goes only into a delimited data block in the user message, with tags escaped
  and sizes bounded. Instructions live in the system message and say the data block is
  untrusted. CI includes injection cases (logs that tell the model what to answer).
- Structured output validated with Pydantic; one repair attempt, then fallback.
- Tools are read-only, query templates are fixed and parameters are validated
  (service names from the incident, bounded windows); the model never writes raw queries.
- Faultline never remediates.

**Similar incidents.** Embed a text summary of each incident (title, services, alert names,
top evidence titles) with Gemini `text-embedding-004` (768 dims) into
`incidents.embedding`; cosine search over resolved incidents. Top matches are shown in the
UI and passed to `hypothesize` as context.

**Evals before M4.** Record/replay: a live run records every provider exchange to a
cassette. CI replays cassettes offline (no keys, no quota) for golden incidents of the five
core faults and reports top-1 and top-3 root-cause hit rate and citation validity.
Re-recording is an explicit command.

**UI.** Hypotheses panel: run status, ranked cards with clickable citations (scroll to the
evidence), degraded/failed state, re-run button, thumbs up/down feedback stored per
hypothesis.

## Consequences

- Without API keys, runs fail cleanly with "no provider configured"; replay and the fake
  provider keep tests and CI fully offline.
- Recorded eval numbers are tied to model versions; re-recording is logged.
- Tool results become evidence, so the evidence list grows during an investigation.

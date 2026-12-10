# ADR 0012: Living inside free-tier rate limits

- **Status:** accepted
- **Date:** 2026-12-10

## Context
The first full `eval-record` run sent all 503 goldens (7 synthetic, 496 captured) to the
free providers in about seven minutes. Every provider answered HTTP 429 after roughly 100
calls, the client fell through the chain, and most investigations ended with no hypothesis.
The run scored AI top-3 at 6% (0.2 LLM calls per incident) against the rule baseline's 77%,
and pushed those failed runs to `benchmark-data` as if they were real answers.

One investigation takes about 3–8 calls, so 503 goldens need roughly 2,500 calls. Even with
every free tier combined that is several days of quota.

## Decision
- **Pace and cool down per provider** (`llm/pacing.py`): a minimum interval under each free
  tier's requests per minute; after a 429 the provider rests for its `Retry-After` (or 60 s)
  and fails fast meanwhile so the chain moves on; after 4 429s in a row it is treated as out
  of quota for the run. 502/503/504 count as rate limits.
- **Wait instead of fail** when every provider is resting: `LLMClient.rate_limit_wait_s`
  (eval recording 180 s per call, API 120 s per call; 0 by default).
- **Add GitHub Models** (`openai/gpt-4.1-mini`, OpenAI-compatible) as a fourth provider.
  In Actions it uses `GITHUB_TOKEN` with `models: read`, so it needs no new account or key.
  Order: Gemini → Groq → GitHub → OpenRouter.
- **Record incrementally**: each `eval-record` run records at most `--max-new` goldens without
  a cassette (default 60) in a stable order that interleaves faults, and replays the rest. It
  runs daily after the Gemini quota resets, until every golden has a cassette.
- **Never record provider failures**: a run that failed because all providers were limited is
  discarded and its cassette deleted; three such runs in a row stop recording for the day.
  Only successful exchanges are written to cassettes (recording wraps outside pacing).

## Consequences
- The AI score covers the recorded subset and grows daily; the gate already compares AI and
  baseline on the same goldens, so a partial subset is a fair comparison.
- A full re-record (new prompts or models) takes several days, not one run.
- Free-tier limits change without notice; the pacing table is a starting point, and the
  cool-down logic handles the rest.

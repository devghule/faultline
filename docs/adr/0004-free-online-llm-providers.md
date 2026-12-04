# ADR 0004: Free online LLM providers with fallback and record/replay

- **Status:** accepted
- **Date:** 2026-11-30

## Context
Budget is ₹0. Local models are not used. Free tiers have rate limits, change without notice, and may be unavailable.

## Decision
- Providers: **Gemini, Groq, OpenRouter** (free tiers), ordered by `LLM_PROVIDER_ORDER`, with automatic fallback.
- Per-provider rate limiter and per-investigation token and tool-call budgets.
- Response cache keyed by (provider, model, prompt hash, parameters).
- **Record/replay** for evals: live runs record responses; CI replays them, so evals are deterministic and cost no quota.

## Consequences
- Eval numbers are tied to recorded model versions; re-recording is an explicit, logged step.
- Demo reliability depends on at least one provider being up; the UI must show "investigation degraded" clearly.
- Free tiers may use prompts for training. All telemetry is synthetic, so this is acceptable.

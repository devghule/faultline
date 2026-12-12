# ADR 0004: Free online LLM providers with fallback and record/replay

- **Status:** accepted
- **Date:** 2026-11-30

> **Note (2026-12-12):** the fallback models changed. Groq shut down `llama-3.3-70b-versatile`
> for free-tier users on 2026-08-16, and OpenRouter stopped serving
> `meta-llama/llama-3.3-70b-instruct:free` for free; both returned HTTP 404, leaving Gemini with no
> working fallback. Defaults are now Groq `openai/gpt-oss-120b` (Groq's suggested replacement) and
> OpenRouter `google/gemma-4-31b-it:free` (free, supports JSON mode). The decision is unchanged:
> this is the "free tiers change without notice" risk above. Override with `GROQ_MODEL` /
> `OPENROUTER_MODEL`; changing a model invalidates its recorded cassettes.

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

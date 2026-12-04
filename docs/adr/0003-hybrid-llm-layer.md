# ADR 0003: Own LLM layer for control, LangGraph for orchestration

- **Status:** accepted
- **Date:** 2026-11-30

## Context
The investigator is a multi-step agent. The production-grade parts are budgets, provider fallback, caching, tracing, structured output and evidence guardrails. These must be visible, testable and explainable.

## Options considered
1. **Own layer only:** full control; more code for step orchestration.
2. **PydanticAI:** typed and light; API still changing.
3. **LangGraph for everything:** popular; hides guardrails and budgets inside framework abstractions.
4. **Hybrid:** own layer for providers and controls; LangGraph only for the investigation graph.

## Decision
**Hybrid.** `investigator/llm/` (own code) owns providers, fallback, budgets, rate limiting, caching, tracing, structured output (Pydantic) and guardrails. LangGraph owns only node ordering, branching and checkpointing of the investigation workflow.

## Consequences
- Guardrails and budgets are unit-testable without LangGraph.
- LangGraph can be replaced without touching safety controls.
- Two abstractions to learn; the boundary must stay strict (LangGraph nodes call our layer, never a provider SDK directly).

# ADR 0001: Python for Faultline; polyglot target system

- **Status:** accepted (target-system languages amended by ADR 0006: no Go)
- **Date:** 2026-11-30

## Context
Faultline's core is an AI investigator plus an evaluation harness (statistics, confidence intervals, data analysis). The target system must look like a real company's stack.

## Options considered
1. **TypeScript (NestJS):** fastest for the author; weaker eval/data ecosystem.
2. **Python (FastAPI):** best AI and eval ecosystem (Pydantic, LangGraph, scipy, pandas); the default language for AI engineering roles.
3. **Go:** native to the observability ecosystem; steep learning curve while building the agent.

## Decision
Faultline (api, investigator, evals) in **Python**. The target system is **polyglot**: two Go services, one NestJS service, one Python worker.

## Consequences
- One language for the AI and eval code; strict typing enforced with mypy.
- The polyglot target system exercises OpenTelemetry across three runtimes and produces language-specific failure modes (goroutine leaks, event-loop blocking, GIL contention).
- CI runs three toolchains; Taskfile unifies commands.

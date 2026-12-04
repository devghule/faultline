"""Investigation workflow (ADR 0008): triage -> tools -> hypothesize -> verify.

LangGraph only orders the steps. LLM calls go through LLMClient (budgets, fallback,
cache, guardrails); tool calls through the injected read-only ToolRunner.
"""

import logging
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from faultline_investigator import prompts
from faultline_investigator.llm import (
    AllProvidersFailedError,
    BudgetExceededError,
    LLMClient,
    LLMRequest,
    Message,
)
from faultline_investigator.models import (
    DroppedHypothesis,
    EvidenceItem,
    Hypotheses,
    Hypothesis,
    IncidentContext,
    InvestigationResult,
    Triage,
)
from faultline_investigator.tools import ToolRunner, validate_queries
from faultline_investigator.verify import verify

log = logging.getLogger(__name__)


class State(TypedDict, total=False):
    ctx: IncidentContext
    triage: Triage
    tool_evidence: list[EvidenceItem]
    hypotheses: list[Hypothesis]
    kept: list[Hypothesis]
    dropped: list[DroppedHypothesis]
    errors: list[str]


class Investigator:
    def __init__(self, llm: LLMClient, tools: ToolRunner) -> None:
        self.llm = llm
        self.tools = tools
        graph = StateGraph(State)
        graph.add_node("triage", self._triage)
        graph.add_node("tools", self._tools)
        graph.add_node("hypothesize", self._hypothesize)
        graph.add_node("verify", self._verify)
        graph.add_edge(START, "triage")
        graph.add_edge("triage", "tools")
        graph.add_edge("tools", "hypothesize")
        graph.add_edge("hypothesize", "verify")
        graph.add_edge("verify", END)
        self.graph = graph.compile()

    async def _triage(self, state: State) -> State:
        ctx = state["ctx"]
        request = LLMRequest(
            purpose="triage",
            messages=[
                Message(role="system", content=prompts.TRIAGE_SYSTEM),
                Message(role="user", content=prompts.triage_user(ctx, ctx.allowed_services())),
            ],
        )
        try:
            triage, _ = await self.llm.structured(request, Triage)
        except (AllProvidersFailedError, BudgetExceededError) as exc:
            # Degrade: hypothesise from the evidence already collected.
            return {"triage": Triage(summary=""), "errors": [f"triage: {exc}"]}
        return {"triage": triage, "errors": []}

    async def _tools(self, state: State) -> State:
        ctx = state["ctx"]
        errors = list(state.get("errors", []))
        queries = validate_queries(
            state["triage"].queries, set(ctx.allowed_services()), self.llm.budget.max_tool_calls
        )
        found: list[EvidenceItem] = []
        for q in queries:
            try:
                self.llm.budget.take_tool_call()
            except BudgetExceededError as exc:
                errors.append(f"tools: {exc}")
                break
            try:
                item = await self.tools.run(q)
            except Exception as exc:
                errors.append(f"tool {q.tool}/{q.service}: {type(exc).__name__}")
                continue
            if item is not None:
                found.append(item)
        known = {e.id for e in ctx.evidence}
        merged = ctx.model_copy(
            update={"evidence": [*ctx.evidence, *(e for e in found if e.id not in known)]}
        )
        return {"ctx": merged, "tool_evidence": found, "errors": errors}

    async def _hypothesize(self, state: State) -> State:
        ctx = state["ctx"]
        request = LLMRequest(
            purpose="hypothesize",
            max_output_tokens=3000,
            messages=[
                Message(role="system", content=prompts.HYPOTHESIZE_SYSTEM),
                Message(
                    role="user", content=prompts.hypothesize_user(ctx, state["triage"].summary)
                ),
            ],
        )
        try:
            out, _ = await self.llm.structured(request, Hypotheses)
        except (AllProvidersFailedError, BudgetExceededError) as exc:
            return {"hypotheses": [], "errors": [*state.get("errors", []), f"hypothesize: {exc}"]}
        return {"hypotheses": out.hypotheses}

    async def _verify(self, state: State) -> State:
        ctx = state["ctx"]
        kept, dropped = verify(
            state.get("hypotheses", []), {e.id for e in ctx.evidence}, set(ctx.allowed_services())
        )
        return {"kept": kept, "dropped": dropped}

    async def run(self, ctx: IncidentContext) -> InvestigationResult:
        final: State = await self.graph.ainvoke({"ctx": ctx, "errors": []})  # type: ignore[assignment]
        errors = final.get("errors", [])
        kept = final.get("kept", [])
        if not kept:
            status = "failed"
        elif errors:
            status = "degraded"
        else:
            status = "succeeded"
        return InvestigationResult(
            status=status,
            summary=final["triage"].summary if "triage" in final else "",
            hypotheses=kept,
            dropped=final.get("dropped", []),
            tool_evidence_ids=[e.id for e in final.get("tool_evidence", [])],
            usage=self.llm.budget.usage(),
            error="; ".join(errors)[:2000]
            or (None if kept else "no hypothesis survived verification"),
        )

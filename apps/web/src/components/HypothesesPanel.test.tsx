import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { HypothesesPanel } from "@/components/HypothesesPanel";
import { evidence, incident } from "@/test/fixtures";
import { mockApi, renderWithProviders } from "@/test/render";
import type { Investigation } from "@/types/investigation";

const evId = evidence[0]?.id ?? "";
const investigation: Investigation = {
  id: "inv-1",
  incident_id: incident.id,
  status: "succeeded",
  trigger: "opened",
  requested_by: null,
  summary: "payment-service fails half its requests",
  error: null,
  usage: { llm_calls: 2, tokens: 1234, tool_calls: 1 },
  calls: [{ provider: "gemini", model: "gemini-2.5-flash", ok: true, cached: false }],
  created_at: "2026-12-04T10:00:00Z",
  started_at: "2026-12-04T10:00:01Z",
  finished_at: "2026-12-04T10:00:20Z",
  hypotheses: [
    {
      id: "h1",
      rank: 1,
      title: "DB pool exhausted in payment-service",
      service: "payment-service",
      category: "connection_pool_exhaustion",
      confidence: 0.72,
      evidence_ids: [evId],
      reasoning: "Pool usage hit 100% when errors started.",
      next_checks: ["Check pool size"],
      votes_up: 1,
      votes_down: 0,
      my_vote: null,
    },
  ],
};

const base = `/api/incidents/${incident.id}`;
const status = {
  mode: "live",
  providers: ["gemini"],
  tokens_today: 0,
  max_daily_tokens: 1,
  auto_investigate: true,
};

describe("HypothesesPanel", () => {
  it("shows ranked hypotheses with run details and clickable citations", async () => {
    mockApi({ [`${base}/investigation`]: investigation, "/api/llm/status": status });
    const target = document.createElement("li");
    target.id = `evidence-${evId}`;
    const scroll = vi.fn();
    target.scrollIntoView = scroll;
    document.body.appendChild(target);
    renderWithProviders(<HypothesesPanel incidentId={incident.id} evidence={evidence} />);

    expect(await screen.findByText("DB pool exhausted in payment-service")).toBeInTheDocument();
    expect(screen.getByText("72%")).toBeInTheDocument();
    expect(screen.getByText(/gemini\/gemini-2.5-flash · 1234 tokens/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: evId.slice(0, 8) }));
    expect(scroll).toHaveBeenCalled();
    expect(target).toHaveClass("highlight");
    target.remove();
  });

  it("sends votes and re-runs with the CSRF header", async () => {
    const fetchMock = mockApi({
      [`${base}/investigation`]: investigation,
      "/api/llm/status": status,
      "/api/hypotheses/h1/feedback": 204,
      [`${base}/investigations`]: { investigation_id: "inv-2" },
    });
    renderWithProviders(<HypothesesPanel incidentId={incident.id} evidence={evidence} />);

    await userEvent.click(await screen.findByRole("button", { name: "👍 1" }));
    const vote = fetchMock.mock.calls.find(([u]) => u === "/api/hypotheses/h1/feedback");
    expect(vote?.[1]).toMatchObject({ method: "POST", body: JSON.stringify({ vote: 1 }) });

    await userEvent.click(screen.getByRole("button", { name: "Re-run" }));
    const rerun = fetchMock.mock.calls.find(([u]) => u === `${base}/investigations`);
    expect(rerun?.[1]).toMatchObject({ headers: { "X-Requested-With": "faultline" } });
  });

  it("explains a failed run and a missing provider", async () => {
    mockApi({
      [`${base}/investigation`]: {
        ...investigation,
        status: "failed",
        hypotheses: [],
        error: "no provider configured",
      },
      "/api/llm/status": { ...status, providers: [] },
    });
    renderWithProviders(<HypothesesPanel incidentId={incident.id} evidence={evidence} />);
    expect(
      await screen.findByText("Investigation failed: no provider configured"),
    ).toBeInTheDocument();
    expect(await screen.findByText(/No AI provider is configured/)).toBeInTheDocument();
  });
});

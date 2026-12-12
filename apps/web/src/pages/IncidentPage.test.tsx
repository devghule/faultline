import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { IncidentPage } from "@/pages/IncidentPage";
import { evidence, graph, incident, timeline } from "@/test/fixtures";
import { mockApi, renderWithProviders } from "@/test/render";

const base = `/api/incidents/${incident.id}`;

function renderPage() {
  return renderWithProviders(
    <Routes>
      <Route path="/incidents/:id" element={<IncidentPage />} />
    </Routes>,
    { route: `/incidents/${incident.id}` },
  );
}

describe("IncidentPage", () => {
  it("shows the timeline, graph and evidence, rendering telemetry as text", async () => {
    mockApi({
      [base]: incident,
      [`${base}/timeline`]: timeline,
      [`${base}/evidence`]: evidence,
      [`${base}/graph`]: graph,
    });
    renderPage();

    expect(await screen.findByRole("heading", { name: incident.title })).toBeInTheDocument();
    expect(await screen.findByText("Deployed payment-service 1.0.0 → 1.1.0")).toBeInTheDocument();
    expect(
      await screen.findByRole("img", { name: "Service dependency graph" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/<script>alert\(1\)<\/script> ERROR gateway timeout/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Grafana" })).toHaveAttribute(
      "rel",
      "noreferrer noopener",
    );
    expect(document.querySelector("script")).toBeNull();
  });

  it("warns when evidence sources failed", async () => {
    mockApi({
      [base]: { ...incident, evidence_failures: ["loki", "tempo"] },
      [`${base}/timeline`]: [],
      [`${base}/evidence`]: [],
      [`${base}/graph`]: graph,
    });
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Evidence incomplete: loki, tempo could not be queried",
    );
  });

  it("resolves with the CSRF header after confirmation", async () => {
    const fetchMock = mockApi({
      [base]: incident,
      [`${base}/timeline`]: [],
      [`${base}/evidence`]: [],
      [`${base}/graph`]: graph,
      [`${base}/resolve`]: { ...incident, status: "resolved" },
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Resolve" }));
    const call = fetchMock.mock.calls.find(([url]) => url === `${base}/resolve`);
    expect(call?.[1]).toMatchObject({
      method: "POST",
      headers: { "X-Requested-With": "faultline" },
    });
  });
});

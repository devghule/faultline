import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { BreakItPage } from "@/pages/BreakItPage";
import { CostsPage } from "@/pages/CostsPage";
import { mockApi, renderWithProviders } from "@/test/render";
import type { Costs, DemoStatus } from "@/types/demo";

const menu = [
  {
    id: "payment-latency",
    title: "Slow payments",
    description: "Adds latency.",
    expect: "p95 alert",
  },
];
const idle: DemoStatus = {
  enabled: true,
  menu,
  active: null,
  cooldown_until: null,
  remaining_for_you: 3,
};
const page = { items: [], next_cursor: null };

describe("BreakItPage", () => {
  it("starts a fault with the CSRF header", async () => {
    const fetch = mockApi({
      "/api/demo": idle,
      "/api/incidents": page,
      "/api/demo/faults": { id: "r" },
    });
    renderWithProviders(<BreakItPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Break it" }));
    const call = fetch.mock.calls.find(
      ([u]) => typeof u === "string" && u.includes("/api/demo/faults"),
    );
    expect(call?.[1]?.method).toBe("POST");
    expect(new Headers(call?.[1]?.headers).get("X-Requested-With")).toBe("faultline");
  });

  it("disables the menu while a fault is active and shows the countdown", async () => {
    const ends = new Date(Date.now() + 125_000).toISOString();
    mockApi({
      "/api/demo": {
        ...idle,
        active: {
          id: "r",
          fault: "payment-latency",
          title: "Slow payments",
          started_at: ends,
          ends_at: ends,
        },
      },
      "/api/incidents": page,
    });
    renderWithProviders(<BreakItPage />);
    expect(await screen.findByText(/Broken now: Slow payments/)).toBeInTheDocument();
    expect(screen.getByText(/2:0\d left/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Break it" })).toBeDisabled();
  });

  it("says when the demo is off", async () => {
    mockApi({ "/api/demo": { ...idle, enabled: false }, "/api/incidents": page });
    renderWithProviders(<BreakItPage />);
    expect(await screen.findByText(/not enabled/)).toBeInTheDocument();
  });
});

describe("CostsPage", () => {
  it("shows ₹0, live usage and free tiers", async () => {
    const costs: Costs = {
      monthly_cost_inr: 0,
      live: {
        llm_tokens_today: 5000,
        llm_daily_budget: 20000,
        faultline_db_bytes: 10485760,
        prometheus_tsdb_bytes: null,
      },
      free_tiers: [
        { service: "Oracle Cloud Always Free", use: "k3s node", limit: "4 OCPU / 24 GB" },
      ],
    };
    mockApi({ "/api/costs": costs });
    renderWithProviders(<CostsPage />);
    expect(await screen.findByText("₹0 / month")).toBeInTheDocument();
    expect(screen.getByText(/25%/)).toBeInTheDocument();
    expect(screen.getByText("10.0 MB")).toBeInTheDocument();
    expect(screen.getByText("unavailable")).toBeInTheDocument();
    expect(screen.getByText("Oracle Cloud Always Free")).toBeInTheDocument();
  });
});

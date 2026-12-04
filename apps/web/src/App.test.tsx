import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "@/App";
import { mockApi, renderWithProviders } from "@/test/render";

class FakeEventSource {
  static readonly CLOSED = 2;
  readyState = 0;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  addEventListener = vi.fn();
  close = vi.fn();
}

describe("App", () => {
  it("shows the GitHub sign-in when there is no session", async () => {
    mockApi({ "/auth/me": 401, "/healthz": { status: "ok", version: "0", env: "development" } });
    renderWithProviders(<App />);
    expect(await screen.findByRole("link", { name: "Sign in with GitHub" })).toHaveAttribute(
      "href",
      "/auth/github/login",
    );
  });

  it("shows incidents for a signed-in user and opens the live stream", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    mockApi({
      "/auth/me": {
        user: { login: "devghule", name: null, avatar_url: null },
        auth_mode: "github",
      },
      "/healthz": { status: "ok", version: "0", env: "development" },
      "/api/incidents": { items: [], next_cursor: null },
    });
    renderWithProviders(<App />);
    expect(await screen.findByText("devghule")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Incidents" })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});

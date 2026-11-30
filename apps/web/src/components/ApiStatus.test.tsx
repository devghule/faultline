import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiStatus } from "@/components/ApiStatus";

function renderWithClient() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ApiStatus />
    </QueryClientProvider>,
  );
}

describe("ApiStatus", () => {
  it("shows API version and environment when healthy", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      Response.json({ status: "ok", version: "0.0.0", env: "development" }),
    );

    renderWithClient();

    expect(await screen.findByText("API ok · v0.0.0 · development")).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith("/api/healthz", expect.anything());
  });

  it("shows an alert when the API is unreachable", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 503 }));

    renderWithClient();

    expect(await screen.findByRole("alert")).toHaveTextContent("API unreachable");
  });
});

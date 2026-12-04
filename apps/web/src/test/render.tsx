import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";

export function renderWithProviders(ui: ReactElement, { route = "/" } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Route fetch calls to canned JSON responses by path prefix (longest match wins). */
export function mockApi(routes: Record<string, unknown>) {
  return vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const path = url.split("?")[0] ?? url;
    const match = Object.keys(routes)
      .filter((k) => path === k)
      .sort((a, b) => b.length - a.length)[0];
    if (match === undefined) return Promise.resolve(new Response(null, { status: 404 }));
    const body = routes[match];
    if (typeof body === "number") return Promise.resolve(new Response(null, { status: body }));
    return Promise.resolve(Response.json(body));
  });
}

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { IncidentsPage } from "@/pages/IncidentsPage";
import { incident } from "@/test/fixtures";
import { mockApi, renderWithProviders } from "@/test/render";

describe("IncidentsPage", () => {
  it("lists incidents and loads the next page with the cursor", async () => {
    const fetchMock = mockApi({ "/api/incidents": { items: [incident], next_cursor: "c1" } });
    renderWithProviders(<IncidentsPage />);

    expect(await screen.findByRole("link", { name: incident.title })).toHaveAttribute(
      "href",
      `/incidents/${incident.id}`,
    );
    expect(screen.getByText("2 firing / 2")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/incidents?limit=25&cursor=c1",
      expect.anything(),
    );
  });

  it("passes filters to the API", async () => {
    const fetchMock = mockApi({ "/api/incidents": { items: [], next_cursor: null } });
    renderWithProviders(<IncidentsPage />);
    expect(await screen.findByText("No incidents match these filters.")).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Status"), "resolved");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/incidents?limit=25&status=resolved",
      expect.anything(),
    );
  });
});

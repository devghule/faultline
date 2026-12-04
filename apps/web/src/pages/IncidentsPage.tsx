import { useState } from "react";

import { IncidentFiltersBar } from "@/components/IncidentFiltersBar";
import { IncidentTable } from "@/components/IncidentTable";
import { useIncidentList } from "@/hooks/useIncidents";
import type { IncidentFilters } from "@/types/incident";

export function IncidentsPage() {
  const [filters, setFilters] = useState<IncidentFilters>({});
  const query = useIncidentList(filters);
  const incidents = query.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <h1>Incidents</h1>
      <IncidentFiltersBar value={filters} onChange={setFilters} />
      {query.isPending && <p role="status">Loading incidents…</p>}
      {query.isError && <p role="alert">Could not load incidents.</p>}
      {query.isSuccess && <IncidentTable incidents={incidents} />}
      {query.hasNextPage && (
        <button
          type="button"
          className="button secondary"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more"}
        </button>
      )}
    </>
  );
}

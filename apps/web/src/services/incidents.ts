import { getJson, postJson } from "@/lib/http";
import type {
  Evidence,
  IncidentDetail,
  IncidentFilters,
  IncidentPage,
  IncidentSummary,
  ServiceGraph,
  TimelineEvent,
} from "@/types/incident";

const BASE = "/api/incidents";

export function fetchIncidents(
  filters: IncidentFilters,
  cursor: string | null,
): Promise<IncidentPage> {
  const params = new URLSearchParams({ limit: "25" });
  if (filters.status) params.set("status", filters.status);
  if (filters.service) params.set("service", filters.service);
  if (filters.q) params.set("q", filters.q);
  if (cursor) params.set("cursor", cursor);
  return getJson<IncidentPage>(`${BASE}?${params.toString()}`);
}

export const fetchIncident = (id: string) => getJson<IncidentDetail>(`${BASE}/${id}`);
export const fetchTimeline = (id: string) => getJson<TimelineEvent[]>(`${BASE}/${id}/timeline`);
export const fetchEvidence = (id: string) => getJson<Evidence[]>(`${BASE}/${id}/evidence`);
export const fetchGraph = (id: string) => getJson<ServiceGraph>(`${BASE}/${id}/graph`);
export const resolveIncident = (id: string) => postJson<IncidentSummary>(`${BASE}/${id}/resolve`);

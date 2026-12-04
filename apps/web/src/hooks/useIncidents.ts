import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchEvidence,
  fetchGraph,
  fetchIncident,
  fetchIncidents,
  fetchTimeline,
  resolveIncident,
} from "@/services/incidents";
import type { IncidentFilters } from "@/types/incident";

export const incidentKeys = {
  all: ["incidents"] as const,
  list: (filters: IncidentFilters) => ["incidents", "list", filters] as const,
  detail: (id: string) => ["incidents", id] as const,
  part: (id: string, part: "timeline" | "evidence" | "graph") => ["incidents", id, part] as const,
};

export function useIncidentList(filters: IncidentFilters) {
  return useInfiniteQuery({
    queryKey: incidentKeys.list(filters),
    queryFn: ({ pageParam }) => fetchIncidents(filters, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
}

export const useIncident = (id: string) =>
  useQuery({ queryKey: incidentKeys.detail(id), queryFn: () => fetchIncident(id) });

export const useTimeline = (id: string) =>
  useQuery({ queryKey: incidentKeys.part(id, "timeline"), queryFn: () => fetchTimeline(id) });

export const useEvidence = (id: string) =>
  useQuery({ queryKey: incidentKeys.part(id, "evidence"), queryFn: () => fetchEvidence(id) });

export const useServiceGraph = (id: string) =>
  useQuery({
    queryKey: incidentKeys.part(id, "graph"),
    queryFn: () => fetchGraph(id),
    staleTime: 60_000,
  });

export function useResolveIncident(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => resolveIncident(id),
    onSuccess: () => client.invalidateQueries({ queryKey: incidentKeys.all }),
  });
}

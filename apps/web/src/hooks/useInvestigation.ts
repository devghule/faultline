import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchLatestInvestigation,
  fetchLlmStatus,
  fetchSimilar,
  rerunInvestigation,
  sendFeedback,
} from "@/services/investigations";

const key = (incidentId: string) => ["incidents", incidentId, "investigation"] as const;

export function useLatestInvestigation(incidentId: string) {
  return useQuery({
    queryKey: key(incidentId),
    queryFn: () => fetchLatestInvestigation(incidentId),
    // SSE invalidates on changes; polling is the fallback while a run is in flight.
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      return status === "queued" || status === "running" ? 4000 : false;
    },
  });
}

export function useRerunInvestigation(incidentId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => rerunInvestigation(incidentId),
    onSettled: () => client.invalidateQueries({ queryKey: key(incidentId) }),
  });
}

export function useHypothesisFeedback(incidentId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ hypothesisId, vote }: { hypothesisId: string; vote: 1 | -1 }) =>
      sendFeedback(hypothesisId, vote),
    onSuccess: () => client.invalidateQueries({ queryKey: key(incidentId) }),
  });
}

export const useSimilarIncidents = (incidentId: string) =>
  useQuery({
    queryKey: ["incidents", incidentId, "similar"],
    queryFn: () => fetchSimilar(incidentId),
  });

export const useLlmStatus = () =>
  useQuery({ queryKey: ["llm", "status"], queryFn: fetchLlmStatus, staleTime: 60_000 });

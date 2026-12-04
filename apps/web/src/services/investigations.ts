import { getJson, postJson } from "@/lib/http";
import type { Investigation, LlmStatus, SimilarIncident } from "@/types/investigation";

export const fetchLatestInvestigation = (incidentId: string) =>
  getJson<Investigation | null>(`/api/incidents/${incidentId}/investigation`);

export const rerunInvestigation = (incidentId: string) =>
  postJson<{ investigation_id: string }>(`/api/incidents/${incidentId}/investigations`);

export const sendFeedback = (hypothesisId: string, vote: 1 | -1) =>
  postJson<undefined>(`/api/hypotheses/${hypothesisId}/feedback`, { vote });

export const fetchSimilar = (incidentId: string) =>
  getJson<SimilarIncident[]>(`/api/incidents/${incidentId}/similar`);

export const fetchLlmStatus = () => getJson<LlmStatus>("/api/llm/status");

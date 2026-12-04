/** Mirrors faultline_api/schemas.py (investigations). */

export type InvestigationStatus = "queued" | "running" | "succeeded" | "degraded" | "failed";

export interface Hypothesis {
  id: string;
  rank: number;
  title: string;
  service: string | null;
  category: string;
  confidence: number;
  evidence_ids: string[];
  reasoning: string;
  next_checks: string[];
  votes_up: number;
  votes_down: number;
  my_vote: -1 | 1 | null;
}

export interface Investigation {
  id: string;
  incident_id: string;
  status: InvestigationStatus;
  trigger: "opened" | "grew" | "manual";
  requested_by: string | null;
  summary: string | null;
  error: string | null;
  usage: { llm_calls?: number; tokens?: number; tool_calls?: number };
  calls: { provider: string; model: string; ok: boolean; cached: boolean }[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  hypotheses: Hypothesis[];
}

export interface SimilarIncident {
  id: string;
  title: string;
  services: string[];
  similarity: number;
  root_cause: string | null;
}

export interface LlmStatus {
  mode: string;
  providers: string[];
  tokens_today: number;
  max_daily_tokens: number;
  auto_investigate: boolean;
}

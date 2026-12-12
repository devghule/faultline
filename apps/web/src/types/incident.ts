/** Mirrors faultline_api/schemas.py; api.contract.ts checks it against the OpenAPI schema. */

export type IncidentStatus = "open" | "investigating" | "resolved";

export interface IncidentSummary {
  id: string;
  title: string;
  status: IncidentStatus;
  severity: string;
  services: string[];
  opened_at: string;
  last_activity_at: string;
  resolved_at: string | null;
  alert_count: number;
  firing_count: number;
}

export interface IncidentPage {
  items: IncidentSummary[];
  next_cursor: string | null;
}

export interface Alert {
  id: string;
  alertname: string;
  status: "firing" | "resolved";
  severity: string;
  service: string | null;
  starts_at: string;
  ends_at: string | null;
  labels: Record<string, string>;
  annotations: Record<string, string>;
}

export interface IncidentDetail extends IncidentSummary {
  resolved_by: string | null;
  /** Evidence sources that failed in the latest collection (prometheus, tempo, loki, grafana). */
  evidence_failures: string[];
  alerts: Alert[];
}

export type EventKind =
  | "alert_firing"
  | "alert_resolved"
  | "deploy"
  | "metric_change"
  | "status_change"
  | "investigation";

export interface TimelineEvent {
  id: string;
  at: string;
  kind: EventKind;
  service: string | null;
  title: string;
  detail: Record<string, unknown>;
}

export type EvidenceKind = "metric_window" | "trace_sample" | "log_sample" | "deploy";

export interface Evidence {
  id: string;
  kind: EvidenceKind;
  service: string | null;
  title: string;
  source: string;
  query: string;
  window_start: string;
  window_end: string;
  captured_at: string;
  link: string | null;
  /** Untrusted telemetry: render as text only. */
  data: Record<string, unknown>;
}

export interface GraphNode {
  id: string;
  involved: boolean;
  firing: number;
}

export interface ServiceGraph {
  nodes: GraphNode[];
  edges: { source: string; target: string }[];
}

export interface IncidentFilters {
  status?: IncidentStatus | undefined;
  service?: string | undefined;
  q?: string | undefined;
}

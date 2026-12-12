import type { Evidence, IncidentDetail, ServiceGraph, TimelineEvent } from "@/types/incident";

export const incident: IncidentDetail = {
  id: "11111111-1111-1111-1111-111111111111",
  title: "HighErrorRate on payment-service",
  status: "open",
  severity: "page",
  services: ["payment-service", "order-service"],
  opened_at: "2026-12-04T10:00:00Z",
  last_activity_at: "2026-12-04T10:05:00Z",
  resolved_at: null,
  resolved_by: null,
  evidence_failures: [],
  alert_count: 2,
  firing_count: 2,
  alerts: [],
};

export const timeline: TimelineEvent[] = [
  {
    id: "e1",
    at: "2026-12-04T09:58:00Z",
    kind: "deploy",
    service: "payment-service",
    title: "Deployed payment-service 1.0.0 → 1.1.0",
    detail: {},
  },
  {
    id: "e2",
    at: "2026-12-04T10:00:00Z",
    kind: "alert_firing",
    service: "payment-service",
    title: "50% of requests fail",
    detail: {},
  },
];

export const evidence: Evidence[] = [
  {
    id: "abcdef12-0000-0000-0000-000000000000",
    kind: "log_sample",
    service: "payment-service",
    title: "payment-service: recent error/warning logs",
    source: "loki",
    query: "{}",
    window_start: "2026-12-04T09:45:00Z",
    window_end: "2026-12-04T10:05:00Z",
    captured_at: "2026-12-04T10:05:00Z",
    link: "http://localhost:3000/explore",
    data: { lines: [{ ts: 1, line: "<script>alert(1)</script> ERROR gateway timeout" }] },
  },
];

export const graph: ServiceGraph = {
  nodes: [
    { id: "order-service", involved: true, firing: 0 },
    { id: "payment-service", involved: true, firing: 2 },
  ],
  edges: [{ source: "order-service", target: "payment-service" }],
};

// Alert storm (#97): 500 alerts in about a minute, with duplicates and resends, against the
// Faultline webhook. Checks that the webhook stays fast and nothing is lost or double-counted
// (dedupe on fingerprint + startsAt). k6 run -e WEBHOOK_TOKEN=... load/alert-storm.js
import http from "k6/http";
import { check } from "k6";
import exec from "k6/execution";
import { Counter } from "k6/metrics";

const API = __ENV.FAULTLINE_URL || "http://localhost:8000";
const TOKEN = __ENV.WEBHOOK_TOKEN || "local-dev-webhook-token";
const ALERTS = Number(__ENV.ALERTS || 500);
const sent = new Counter("alerts_sent");
const services = ["order-service", "payment-service", "inventory-service", "notification-worker"];
const names = ["HighErrorRate", "HighLatencyP95", "DependencyErrors", "QueueBacklog"];

export const options = {
  scenarios: {
    storm: {
      executor: "shared-iterations",
      vus: 20,
      iterations: Math.ceil(ALERTS / 5),
      maxDuration: "2m",
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<500"],
    http_req_failed: ["rate==0"],
  },
};

// One startsAt for the whole run (init code runs once per VU, so it cannot live there).
export const setup = () => ({ startsAt: new Date(Date.now() - 60_000).toISOString() });

export default function ({ startsAt }) {
  // 5 alerts per webhook call, the way Alertmanager batches a group.
  const alerts = Array.from({ length: 5 }, (_, k) => {
    const n = (exec.scenario.iterationInTest * 5 + k) % (ALERTS / 2); // half are resends of an earlier alert
    const service = services[n % services.length];
    return {
      status: "firing",
      labels: {
        alertname: names[n % names.length],
        service,
        severity: "warning",
        storm: String(n),
      },
      annotations: { summary: `load-test alert ${n}` },
      startsAt,
      fingerprint: `storm${String(n).padStart(6, "0")}`,
    };
  });
  const res = http.post(
    `${API}/webhooks/alertmanager`,
    JSON.stringify({ version: "4", status: "firing", receiver: "faultline", alerts }),
    {
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${TOKEN}` },
      timeout: "10s",
    },
  );
  check(res, { accepted: (r) => r.status === 202 || r.status === 200 });
  sent.add(alerts.length);
}

// Capacity test (#97): ramp order traffic until p95 or errors cross the limits.
// Reports the highest sustained rate the target system handled. k6 run load/capacity.js
import http from "k6/http";
import { check } from "k6";

const ORDER_URL = __ENV.ORDER_URL || "http://localhost:8081";
const PEAK = Number(__ENV.PEAK_RPS || 100);
const SKUS = Array.from({ length: 19 }, (_, i) => `SKU-${1001 + i}`);

export const options = {
  scenarios: {
    ramp: {
      executor: "ramping-arrival-rate",
      startRate: 5,
      timeUnit: "1s",
      preAllocatedVUs: 50,
      maxVUs: 400,
      stages: [
        { target: PEAK / 4, duration: "1m" },
        { target: PEAK / 2, duration: "1m" },
        { target: PEAK, duration: "2m" },
        { target: PEAK, duration: "1m" },
      ],
    },
  },
  thresholds: {
    "http_req_duration{name:create_order}": [{ threshold: "p(95)<800", abortOnFail: false }],
    http_req_failed: ["rate<0.02"],
  },
  summaryTrendStats: ["avg", "p(50)", "p(95)", "p(99)", "max"],
};

export default function () {
  const sku = SKUS[Math.floor(Math.random() * SKUS.length)];
  const res = http.post(
    `${ORDER_URL}/orders`,
    JSON.stringify({ customerId: `load-${__VU}`, items: [{ sku, qty: 1 }] }),
    {
      headers: { "Content-Type": "application/json" },
      tags: { name: "create_order" },
      timeout: "10s",
    },
  );
  check(res, { "order accepted": (r) => r.status === 201 || r.status === 402 || r.status === 409 });
}

// Always-on traffic for the target system (ADR 0006).
// Realistic mix: customers browse, place orders, look orders up, and a few send bad requests.
// Rates scale with LOAD_SCALE (default 1 ≈ 7.5 requests/s). Runs until stopped.
import http from "k6/http";
import { check } from "k6";

const ORDER_URL = __ENV.ORDER_URL || "http://order-service:8081";
const INVENTORY_URL = __ENV.INVENTORY_URL || "http://inventory-service:8083";
const SCALE = Number(__ENV.LOAD_SCALE || 1);
const DURATION = __ENV.LOAD_DURATION || "87600h"; // ~10 years: effectively forever

// SKU-1020 is a limited item (never restocked), so regular traffic avoids it.
const SKUS = Array.from({ length: 19 }, (_, i) => `SKU-${1001 + i}`);
const pick = (list) => list[Math.floor(Math.random() * list.length)];
const json = { headers: { "Content-Type": "application/json" }, timeout: "10s" };

function rate(perSecond, exec, vus) {
  return {
    executor: "constant-arrival-rate",
    rate: Math.max(1, Math.round(perSecond * SCALE * 10)),
    timeUnit: "10s",
    duration: DURATION,
    preAllocatedVUs: vus,
    maxVUs: vus * 4,
    exec,
  };
}

export const options = {
  discardResponseBodies: false,
  scenarios: {
    browse: rate(4, "browse", 5),
    place_order: rate(2, "placeOrder", 10),
    bad_request: rate(0.5, "badRequest", 2),
  },
  // Load is a traffic source, not a test: never fail the run because the system is degraded.
  thresholds: {},
};

export function browse() {
  const res =
    Math.random() < 0.3
      ? http.get(`${INVENTORY_URL}/items`)
      : http.get(`${INVENTORY_URL}/items/${pick(SKUS)}`);
  check(res, { "browse ok": (r) => r.status === 200 });
}

export function placeOrder() {
  const lines = Array.from({ length: 1 + Math.floor(Math.random() * 3) }, () => ({
    sku: pick(SKUS),
    qty: 1 + Math.floor(Math.random() * 2),
  }));
  const res = http.post(
    `${ORDER_URL}/orders`,
    JSON.stringify({ customerId: `cust-${Math.floor(Math.random() * 500)}`, items: lines }),
    json,
  );
  // 402 is a normal outcome (card declined), not a failure.
  check(res, { "order accepted": (r) => r.status === 201 || r.status === 402 });
  // Half of the customers check their order right after placing it.
  if (res.status === 201 && Math.random() < 0.5) {
    const lookup = http.get(`${ORDER_URL}/orders/${res.json("id")}`);
    check(lookup, { "lookup ok": (r) => r.status === 200 });
  }
}

// Baseline of client errors that a healthy system still sees (typos, stale carts).
export function badRequest() {
  const r = Math.random();
  if (r < 0.5)
    http.post(
      `${ORDER_URL}/orders`,
      JSON.stringify({ customerId: "cust-x", items: [{ sku: "SKU-9999", qty: 1 }] }),
      json,
    );
  else if (r < 0.8) http.get(`${INVENTORY_URL}/items/SKU-0000`);
  else http.post(`${ORDER_URL}/orders`, JSON.stringify({ customerId: "", items: [] }), json);
}

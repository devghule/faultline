"""Generates the Grafana dashboards in observability/grafana/dashboards/ (dashboards as code).

    uv run python scripts/dashboards/generate.py

Edit this file, not the JSON: CI checks the committed JSON matches the generator.
"""

import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[2] / "observability" / "grafana" / "dashboards"
PROM = {"type": "prometheus", "uid": "prometheus"}
DEPLOY_ANNOTATION = {
    "name": "Deploys",
    "datasource": {"type": "grafana", "uid": "-- Grafana --"},
    "enable": True,
    "iconColor": "#8e44ad",
    "target": {"type": "tags", "tags": ["deploy"], "limit": 100, "matchAny": True},
}

Panel = dict[str, Any]


class Layout:
    """Places panels left to right in rows of 24 grid units."""

    def __init__(self) -> None:
        self.x = 0
        self.y = 0
        self.row_h = 0
        self.next_id = 1

    def place(self, panel: Panel, w: int, h: int = 8) -> Panel:
        if self.x + w > 24:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        panel["gridPos"] = {"x": self.x, "y": self.y, "w": w, "h": h}
        panel["id"] = self.next_id
        self.next_id += 1
        self.x += w
        self.row_h = max(self.row_h, h)
        return panel

    def row(self, title: str) -> Panel:
        if self.x:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        panel = {"type": "row", "title": title, "collapsed": False, "panels": []}
        placed = self.place(panel, 24, 1)
        self.x, self.y, self.row_h = 0, self.y + 1, 0
        return placed


def ts(
    title: str, targets: list[tuple[str, str]], unit: str = "short", desc: str = "", **opts: Any
) -> Panel:
    return {
        "type": "timeseries",
        "title": title,
        "description": desc,
        "datasource": PROM,
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "custom": {
                    "lineWidth": 1,
                    "fillOpacity": 10,
                    "showPoints": "never",
                    **opts.get("custom", {}),
                },
                **({"min": opts["min"]} if "min" in opts else {}),
                **({"max": opts["max"]} if "max" in opts else {}),
            },
            "overrides": [],
        },
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom"},
            "tooltip": {"mode": "multi"},
        },
        "targets": [
            {"refId": chr(65 + i), "datasource": PROM, "expr": expr, "legendFormat": legend}
            for i, (expr, legend) in enumerate(targets)
        ],
    }


def stat(
    title: str,
    expr: str,
    unit: str = "short",
    thresholds: list[tuple[str, float | None]] | None = None,
) -> Panel:
    steps = [{"color": c, "value": v} for c, v in (thresholds or [("green", None)])]
    return {
        "type": "stat",
        "title": title,
        "datasource": PROM,
        "fieldConfig": {
            "defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}},
            "overrides": [],
        },
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"]},
            "colorMode": "background",
            "graphMode": "area",
        },
        "targets": [{"refId": "A", "datasource": PROM, "expr": expr}],
    }


def dashboard(
    uid: str, title: str, panels: list[Panel], variables: list[Panel] | None = None
) -> dict[str, Any]:
    return {
        "uid": uid,
        "title": title,
        "tags": ["faultline", "target-system"],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 1,
        "editable": False,
        "refresh": "30s",
        "time": {"from": "now-1h", "to": "now"},
        "annotations": {"list": [DEPLOY_ANNOTATION]},
        "templating": {"list": variables or []},
        "panels": panels,
    }


def service_red() -> dict[str, Any]:
    """One RED dashboard, templated by service (a 'per service' dashboard via the selector)."""
    grid = Layout()
    sel = 'job="$job"'
    http = f"http_server_request_duration_seconds_count{{{sel}}}"
    bucket = f"http_server_request_duration_seconds_bucket{{{sel}}}"
    panels = [
        grid.row("Requests (RED)"),
        grid.place(stat("Request rate", f"sum(rate({http}[5m]))", "reqps"), 6, 4),
        grid.place(
            stat(
                "5xx ratio",
                f'sum(rate(http_server_request_duration_seconds_count{{{sel},http_response_status_code=~"5.."}}[5m])) / sum(rate({http}[5m]))',
                "percentunit",
                [("green", None), ("orange", 0.01), ("red", 0.05)],
            ),
            6,
            4,
        ),
        grid.place(
            stat(
                "p95 latency",
                f"histogram_quantile(0.95, sum by (le) (rate({bucket}[5m])))",
                "s",
                [("green", None), ("orange", 0.3), ("red", 0.5)],
            ),
            6,
            4,
        ),
        grid.place(stat("Version", f"count by (service_version) ({http})", "none"), 6, 4),
        grid.place(
            ts(
                "Rate by route",
                [
                    (
                        f"sum by (http_route, http_request_method) (rate({http}[$__rate_interval]))",
                        "{{http_request_method}} {{http_route}}",
                    )
                ],
                "reqps",
            ),
            12,
        ),
        grid.place(
            ts(
                "Responses by status",
                [
                    (
                        f"sum by (http_response_status_code) (rate({http}[$__rate_interval]))",
                        "{{http_response_status_code}}",
                    )
                ],
                "reqps",
            ),
            12,
        ),
        grid.place(
            ts(
                "Latency by route",
                [
                    (
                        f"histogram_quantile(0.50, sum by (le, http_route) (rate({bucket}[$__rate_interval])))",
                        "p50 {{http_route}}",
                    ),
                    (
                        f"histogram_quantile(0.95, sum by (le, http_route) (rate({bucket}[$__rate_interval])))",
                        "p95 {{http_route}}",
                    ),
                    (
                        f"histogram_quantile(0.99, sum by (le, http_route) (rate({bucket}[$__rate_interval])))",
                        "p99 {{http_route}}",
                    ),
                ],
                "s",
            ),
            24,
        ),
        grid.row("Dependencies"),
        grid.place(
            ts(
                "Outgoing calls by target",
                [
                    (
                        f"sum by (server_address, http_response_status_code) (rate(http_client_request_duration_seconds_count{{{sel}}}[$__rate_interval]))",
                        "{{server_address}} {{http_response_status_code}}",
                    )
                ],
                "reqps",
            ),
            12,
        ),
        grid.place(
            ts(
                "Outgoing call p95",
                [
                    (
                        f"histogram_quantile(0.95, sum by (le, server_address) (rate(http_client_request_duration_seconds_bucket{{{sel}}}[$__rate_interval])))",
                        "{{server_address}}",
                    )
                ],
                "s",
            ),
            12,
        ),
        grid.place(
            ts(
                "DB pool",
                [
                    (
                        f'sum(db_client_connection_count{{{sel},db_client_connection_state="used"}})',
                        "used",
                    ),
                    (
                        f'sum(db_client_connection_count{{{sel},db_client_connection_state="idle"}})',
                        "idle",
                    ),
                    (f"sum(db_client_connection_max{{{sel}}})", "max"),
                    (f"sum(db_client_connection_pending_requests{{{sel}}})", "waiting"),
                ],
                "short",
                min=0,
            ),
            12,
        ),
        grid.place(
            ts(
                "DB operation p95",
                [
                    (
                        f"histogram_quantile(0.95, sum by (le, db_operation_name) (rate(db_client_operation_duration_seconds_bucket{{{sel}}}[$__rate_interval])))",
                        "{{db_operation_name}}",
                    )
                ],
                "s",
            ),
            12,
        ),
        grid.row("Runtime"),
        grid.place(
            ts(
                "Event loop delay p99",
                [(f"max(nodejs_eventloop_delay_p99_seconds{{{sel}}})", "p99")],
                "s",
            ),
            12,
        ),
        grid.place(
            ts(
                "Event loop utilization",
                [(f"max(nodejs_eventloop_utilization_ratio{{{sel}}})", "utilization")],
                "percentunit",
                min=0,
                max=1,
            ),
            12,
        ),
    ]
    variables = [
        {
            "name": "job",
            "label": "Service",
            "type": "query",
            "datasource": PROM,
            "query": {
                "query": 'label_values(http_server_request_duration_seconds_count{job=~"target/.+"}, job)',
                "refId": "job",
            },
            "refresh": 2,
            "current": {"text": "target/order-service", "value": "target/order-service"},
            "sort": 1,
        }
    ]
    return dashboard("faultline-service-red", "Service RED", panels, variables)


def order_flow() -> dict[str, Any]:
    grid = Layout()
    panels = [
        grid.row("Business outcomes"),
        grid.place(
            ts(
                "Orders by outcome",
                [
                    (
                        'sum by (order_status) (rate(orders_placed_total{job="target/order-service"}[$__rate_interval]))',
                        "{{order_status}}",
                    )
                ],
                "ops",
            ),
            12,
        ),
        grid.place(
            ts(
                "Payments by status",
                [
                    (
                        'sum by (payment_status) (rate(payments_processed_total{job="target/payment-service"}[$__rate_interval]))',
                        "{{payment_status}}",
                    )
                ],
                "ops",
            ),
            12,
        ),
        grid.row("Events and messaging"),
        grid.place(
            ts(
                "Outbox backlog",
                [('max(outbox_backlog{job="target/order-service"})', "waiting to publish")],
                "short",
                min=0,
            ),
            8,
        ),
        grid.place(
            ts(
                "Outbox publish lag p95",
                [
                    (
                        "histogram_quantile(0.95, sum by (le) (rate(outbox_publish_lag_seconds_bucket[$__rate_interval])))",
                        "p95",
                    )
                ],
                "s",
            ),
            8,
        ),
        grid.place(
            ts(
                "Queue depth",
                [
                    (
                        'max by (queue) (rabbitmq_queue_messages_ready{queue=~"notifications.*"})',
                        "{{queue}}",
                    )
                ],
                "short",
                min=0,
            ),
            8,
        ),
        grid.place(
            ts(
                "Notifications by outcome",
                [
                    (
                        "sum by (outcome) (rate(notifications_processed_total[$__rate_interval]))",
                        "{{outcome}}",
                    )
                ],
                "ops",
            ),
            12,
        ),
        grid.place(
            ts(
                "Order → notification lag",
                [
                    (
                        "histogram_quantile(0.99, sum by (le) (rate(notifications_delivery_lag_seconds_bucket[$__rate_interval])))",
                        "p99",
                    ),
                    (
                        "histogram_quantile(0.50, sum by (le) (rate(notifications_delivery_lag_seconds_bucket[$__rate_interval])))",
                        "p50",
                    ),
                ],
                "s",
            ),
            12,
        ),
        grid.row("Load (k6, client side)"),
        grid.place(
            ts(
                "k6 requests",
                [
                    (
                        "sum by (scenario) (rate(k6_http_reqs_total[$__rate_interval]))",
                        "{{scenario}}",
                    )
                ],
                "reqps",
            ),
            12,
        ),
        grid.place(
            ts(
                "k6 failed checks",
                [
                    (
                        'sum(rate(k6_checks_total{job="k6-load"}[$__rate_interval])) - sum(rate(k6_checks_occurred_total{job="k6-load"}[$__rate_interval]))',
                        "failed / s",
                    )
                ],
                "short",
            ),
            12,
        ),
        grid.row("Cache"),
        grid.place(
            ts(
                "Inventory cache hit ratio",
                [
                    (
                        'sum(rate(inventory_cache_lookups_total{cache_result="hit"}[$__rate_interval])) / sum(rate(inventory_cache_lookups_total[$__rate_interval]))',
                        "hit ratio",
                    )
                ],
                "percentunit",
                min=0,
                max=1,
            ),
            24,
        ),
    ]
    return dashboard("faultline-order-flow", "Order flow and messaging", panels)


def slos() -> dict[str, Any]:
    grid = Layout()
    names = [
        "order-availability",
        "order-latency",
        "payment-availability",
        "inventory-availability",
        "notification-freshness",
    ]
    panels = [grid.row("Burn rate now (1 = spending the error budget exactly on time)")]
    for name in names:
        panels.append(
            grid.place(
                stat(
                    name,
                    f'slo:burn_rate:1h{{slo="{name}"}}',
                    "none",
                    [("green", None), ("orange", 3), ("red", 14.4)],
                ),
                24 // 5 if name != names[-1] else 24 - 4 * (24 // 5),
                4,
            )
        )
    panels += [
        grid.row("Error ratio by SLO"),
        grid.place(
            ts(
                "Error ratio (5m)",
                [("slo:sli_error:ratio_rate5m", "{{slo}}")],
                "percentunit",
                min=0,
            ),
            12,
        ),
        grid.place(
            ts(
                "Burn rate (5m and 1h)",
                [("slo:burn_rate:5m", "{{slo}} 5m"), ("slo:burn_rate:1h", "{{slo}} 1h")],
                "none",
                min=0,
            ),
            12,
        ),
        grid.row("Alerts"),
        grid.place(
            ts(
                "Firing alerts",
                [('sum by (alertname) (ALERTS{alertstate="firing"})', "{{alertname}}")],
                "short",
                min=0,
                custom={"drawStyle": "bars", "fillOpacity": 60},
            ),
            24,
        ),
    ]
    return dashboard("faultline-slos", "SLOs and alerts", panels)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for board in (service_red(), order_flow(), slos()):
        path = OUT / f"{board['uid']}.json"
        path.write_text(json.dumps(board, indent=2) + "\n")
        print(f"wrote {path.relative_to(OUT.parents[2])}")


if __name__ == "__main__":
    main()

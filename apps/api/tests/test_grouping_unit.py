import uuid
from datetime import UTC, datetime, timedelta

from faultline_api.grouping import OpenIncident, choose_incident
from faultline_api.service_graph import ServiceGraph
from faultline_api.service_map import service_from_labels

T0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
GRAPH = ServiceGraph(
    frozenset({("order-service", "payment-service"), ("order-service", "inventory-service")})
)
WINDOW = timedelta(minutes=10)


def inc(services: list[str], minutes_ago: int = 1) -> OpenIncident:
    return OpenIncident(uuid.uuid4(), services, T0 - timedelta(minutes=minutes_ago))


def test_service_mapping() -> None:
    assert service_from_labels({"job": "target/payment-service"}) == "payment-service"
    assert (
        service_from_labels({"slo": "order-latency", "service": "order-service"}) == "order-service"
    )
    assert service_from_labels({"queue": "notifications.order-placed.dlq"}) == "notification-worker"
    assert service_from_labels({"job": "rabbitmq"}) == "rabbitmq"
    assert service_from_labels({"alertname": "X"}) is None


def test_joins_incident_on_same_service() -> None:
    i = inc(["payment-service"])
    assert choose_incident("payment-service", T0, [i], GRAPH, WINDOW) == i.id


def test_joins_incident_one_hop_away() -> None:
    i = inc(["payment-service"])
    assert choose_incident("order-service", T0, [i], GRAPH, WINDOW) == i.id


def test_two_hops_is_unrelated() -> None:
    # inventory and payment are both called by order-service but don't call each other
    i = inc(["payment-service"])
    assert choose_incident("inventory-service", T0, [i], GRAPH, WINDOW) is None


def test_outside_the_window_opens_a_new_incident() -> None:
    i = inc(["payment-service"], minutes_ago=30)
    assert choose_incident("payment-service", T0, [i], GRAPH, WINDOW) is None


def test_prefers_the_most_recently_active_candidate() -> None:
    older, newer = inc(["payment-service"], 8), inc(["order-service"], 1)
    assert choose_incident("order-service", T0, [older, newer], GRAPH, WINDOW) == newer.id


def test_unknown_service_joins_only_a_single_active_incident() -> None:
    a, b = inc(["payment-service"]), inc(["inventory-service"])
    assert choose_incident(None, T0, [a], GRAPH, WINDOW) == a.id
    assert choose_incident(None, T0, [a, b], GRAPH, WINDOW) is None

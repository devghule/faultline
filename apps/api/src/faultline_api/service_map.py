"""Maps an alert's labels to the target-system service it is about."""

from collections.abc import Mapping

# Queue-level alerts (RabbitMQ) belong to the queue's consumer.
QUEUE_OWNERS = {"notifications.order-placed": "notification-worker"}


def service_from_labels(labels: Mapping[str, str]) -> str | None:
    job = labels.get("job", "")
    if job.startswith("target/"):
        return job.removeprefix("target/")
    if service := labels.get("service"):  # SLO rules
        return service
    queue = labels.get("queue", "")
    for prefix, owner in QUEUE_OWNERS.items():
        if queue.startswith(prefix):
            return owner
    if job in ("rabbitmq", "otel-collector"):
        return job
    return None

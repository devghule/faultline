from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    port: int = 8084
    service_name: str = "notification-worker"
    service_version: str = "0.0.0"
    service_namespace: str = "target"
    deployment_env: str = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"
    otel_sdk_disabled: bool = False

    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"
    exchange: str = "orders"
    queue: str = "notifications.order-placed"
    prefetch: int = Field(default=20, ge=1)
    max_retries: int = Field(default=3, ge=0)
    retry_delay_ms: int = Field(default=5000, ge=0)
    send_latency_ms: int = Field(default=30, ge=0)

    @property
    def retry_queue(self) -> str:
        return f"{self.queue}.retry"

    @property
    def dead_letter_queue(self) -> str:
        return f"{self.queue}.dlq"


@lru_cache
def get_settings() -> Settings:
    return Settings()

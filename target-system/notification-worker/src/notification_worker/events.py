from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class OrderLine(BaseModel):
    sku: str
    qty: int = Field(gt=0)


class OrderSummary(BaseModel):
    id: str
    customer_id: str = Field(alias="customerId")
    total_cents: int = Field(alias="totalCents")
    items: list[OrderLine]


class OrderPlaced(BaseModel):
    """Contract for `order.placed`, published by order-service (OrderPlacedEvent)."""

    event_id: str = Field(alias="eventId")
    type: Literal["order.placed"]
    occurred_at: datetime = Field(alias="occurredAt")
    order: OrderSummary

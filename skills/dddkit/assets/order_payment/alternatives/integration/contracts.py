from __future__ import annotations

from decimal import Decimal

from dddkit.pydantic import DomainEvent
from pydantic import Field


class OrderConfirmedV1(DomainEvent):
    """Order confirmation in major currency units, independent of the local model."""

    version: int = Field(default=1, strict=True, ge=1, le=1)
    order_id: str
    amount: Decimal
    currency: str

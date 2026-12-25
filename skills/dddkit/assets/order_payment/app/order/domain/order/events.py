from __future__ import annotations

from decimal import Decimal

from dddkit.pydantic import DomainEvent

from ..identifiers import OrderId  # noqa: TID252 - stay within the domain layer
from .aggregate import CancellationReason


class OrderCreated(DomainEvent):
    order_id: OrderId


class OrderPlaced(DomainEvent):
    order_id: OrderId


class OrderPicked(DomainEvent):
    order_id: OrderId
    amount: Decimal
    currency: str


class OrderCancelled(DomainEvent):
    order_id: OrderId
    reason: CancellationReason


OrderDomainEvent = OrderCreated | OrderPlaced | OrderPicked | OrderCancelled

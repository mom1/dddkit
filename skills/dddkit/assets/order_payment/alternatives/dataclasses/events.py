from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from dddkit.dataclasses import DomainEvent

from alternatives.draft.order.domain import Currency, OrderId


@dataclass(frozen=True, kw_only=True)
class OrderConfirmed(DomainEvent):
    order_id: OrderId
    amount: Decimal
    currency: Currency

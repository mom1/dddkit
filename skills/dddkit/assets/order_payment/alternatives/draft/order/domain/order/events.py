from __future__ import annotations

from decimal import Decimal

from dddkit.pydantic import DomainEvent

from .currency import Currency
from .ids import OrderId


class OrderConfirmed(DomainEvent):
    order_id: OrderId
    amount: Decimal
    currency: Currency

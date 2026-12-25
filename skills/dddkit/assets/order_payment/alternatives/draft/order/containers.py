from __future__ import annotations

from dishka import Provider, Scope

from alternatives.draft.order.application import ConfirmOrder, Orders
from alternatives.draft.order.domain import Order


def confirmation(orders: Orders[Order]) -> ConfirmOrder:
    return ConfirmOrder(orders)


def order_provider() -> Provider:
    provider = Provider(scope=Scope.REQUEST)
    _ = provider.from_context(Orders[Order])
    _ = provider.provide(confirmation)
    return provider

from __future__ import annotations

from dddkit.pydantic import EventBroker

from .domain import OrderPicked

ORDER_PICKED = 'order.picked'
broker = EventBroker()

__all__ = ('ORDER_PICKED', 'OrderPicked')

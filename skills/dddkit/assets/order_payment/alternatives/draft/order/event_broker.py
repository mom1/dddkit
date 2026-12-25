from __future__ import annotations

from dddkit.pydantic import EventBroker

from .domain import OrderConfirmed


def order_broker(shared: EventBroker) -> EventBroker:
    local = EventBroker()
    # Subclasses can carry private fields that are not part of the public contract.
    local.subscribe(lambda event: type(event) is OrderConfirmed, shared.publish)
    return local

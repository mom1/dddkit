from __future__ import annotations

from dataclasses import dataclass

from dddkit.pydantic import EventBroker
from dishka import Container

from alternatives.draft.order.event_broker import order_broker

from .payment import subscribe


@dataclass(frozen=True, slots=True)
class Brokers:
    local: EventBroker
    shared: EventBroker


def wire(container: Container) -> Brokers:
    shared = EventBroker()
    local = order_broker(shared)
    subscribe(shared, container)
    return Brokers(local, shared)

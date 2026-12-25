from __future__ import annotations

from dddkit.pydantic import EventBroker

from alternatives.draft.order.domain import OrderConfirmed

from .contracts import OrderConfirmedV1


def order_broker(shared: EventBroker) -> EventBroker:
    local = EventBroker()

    def export_confirmation(event: OrderConfirmed) -> None:
        message = OrderConfirmedV1(
            id=event.id,
            occurred_on=event.occurred_on,
            order_id=str(event.order_id),
            amount=event.amount,
            currency=event.currency.value,
        )
        shared.publish(message)

    local.subscribe(lambda event: type(event) is OrderConfirmed, export_confirmation)
    return local

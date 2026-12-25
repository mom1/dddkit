from __future__ import annotations

from dddkit.pydantic import EventBroker
from dishka import Container

from alternatives.draft.order import OrderConfirmed
from app.payment.contracts import Currency, Money, OrderReference, PaymentRequest


def translate(event: OrderConfirmed) -> PaymentRequest:
    return PaymentRequest(OrderReference(event.order_id), Money(event.amount, Currency(event.currency.value)))


def subscribe(broker: EventBroker, container: Container) -> None:
    def on_confirmation(event: OrderConfirmed) -> None:
        with container() as scope:
            scope.get(list[PaymentRequest]).append(translate(event))

    _ = broker.instance(OrderConfirmed)(on_confirmation)

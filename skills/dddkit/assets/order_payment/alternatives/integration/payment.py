from __future__ import annotations

from collections.abc import Callable

from dddkit.pydantic import EventBroker

from app.payment.contracts import Currency, Money, OrderReference, PaymentRequest

from .contracts import OrderConfirmedV1


def subscribe(shared: EventBroker, submit: Callable[[PaymentRequest], None]) -> None:
    def on_confirmation(event: OrderConfirmedV1) -> None:
        submit(PaymentRequest(OrderReference(event.order_id), Money(event.amount, Currency(event.currency))))

    _ = shared.instance(OrderConfirmedV1)(on_confirmation)

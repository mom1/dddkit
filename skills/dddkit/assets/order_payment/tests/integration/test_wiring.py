from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest
from dddkit.pydantic import DomainEvent
from dishka import Provider, Scope

from alternatives.draft.containers import build_container
from alternatives.draft.event_broker import Brokers, wire
from alternatives.draft.order import OrderConfirmed as PublicConfirmation
from alternatives.draft.order.domain import Currency as OrderCurrency, OrderConfirmed, OrderId
from app.payment.contracts import Currency as PaymentCurrency, Money, OrderReference, PaymentRequest


@pytest.fixture
def confirmation() -> OrderConfirmed:
    return OrderConfirmed(order_id=OrderId('order-1'), amount=Decimal('125.50'), currency=OrderCurrency.USD)


@pytest.fixture
def closed() -> list[list[PaymentRequest]]:
    return []


@pytest.fixture
def brokers(closed: list[list[PaymentRequest]]) -> Iterator[Brokers]:
    def payments() -> Iterator[list[PaymentRequest]]:
        requests: list[PaymentRequest] = []
        try:
            yield requests
        finally:
            closed.append(requests)

    tracing = Provider()
    _ = tracing.provide(payments, scope=Scope.REQUEST, override=True)
    container = build_container(tracing)
    try:
        yield wire(container)
    finally:
        container.close()


def test_two_deliveries_close_independent_scopes(
    brokers: Brokers, confirmation: OrderConfirmed, closed: list[list[PaymentRequest]]
) -> None:
    brokers.local.publish(confirmation)
    assert len(closed) == 1
    brokers.local.publish(confirmation)
    assert len(closed) == 2
    assert closed[0] is not closed[1]


def test_each_delivery_translates_the_payment_values(
    brokers: Brokers, confirmation: OrderConfirmed, closed: list[list[PaymentRequest]]
) -> None:
    brokers.local.publish(confirmation)
    brokers.local.publish(confirmation)
    expected = PaymentRequest(OrderReference('order-1'), Money(Decimal('125.50'), PaymentCurrency.USD))
    assert closed == [[expected], [expected]]


def test_each_delivery_forwards_the_original_fact(brokers: Brokers, confirmation: OrderConfirmed) -> None:
    exported: list[DomainEvent] = []
    _ = brokers.shared.instance(DomainEvent)(exported.append)

    brokers.local.publish(confirmation)
    brokers.local.publish(confirmation)

    first, second = exported
    assert PublicConfirmation is OrderConfirmed
    assert first is confirmation
    assert second is confirmation


class InternalConfirmation(OrderConfirmed):
    internal_note: str


@pytest.mark.parametrize(
    'internal',
    [
        DomainEvent(),
        InternalConfirmation(
            order_id=OrderId('order-1'), amount=Decimal(10), currency=OrderCurrency.USD, internal_note='x'
        ),
    ],
    ids=['unrelated-event', 'private-subclass'],
)
def test_local_facts_stay_private(internal: DomainEvent) -> None:
    container = build_container()
    try:
        brokers = wire(container)

        exported: list[DomainEvent] = []
        _ = brokers.shared.instance(DomainEvent)(exported.append)
        with pytest.raises(NotImplementedError, match='No suitable event handlers'):
            brokers.local.publish(internal)
        assert not exported
    finally:
        container.close()

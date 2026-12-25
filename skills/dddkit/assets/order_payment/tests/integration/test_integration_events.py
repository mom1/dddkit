from __future__ import annotations

from decimal import Decimal
from json import loads

import pytest
from dddkit.pydantic import DomainEvent, EventBroker
from pydantic import ValidationError

from alternatives.draft.order.domain import Currency, OrderConfirmed, OrderId
from alternatives.integration.contracts import OrderConfirmedV1
from alternatives.integration.order import order_broker
from alternatives.integration.payment import subscribe
from app.payment.contracts import Currency as PaymentCurrency, Money, OrderReference, PaymentRequest


@pytest.fixture
def confirmed() -> OrderConfirmed:
    return OrderConfirmed(order_id=OrderId('order-1'), amount=Decimal('125.50'), currency=Currency.USD, version=7)


def test_export_preserves_identity_but_versions_the_message_independently(confirmed: OrderConfirmed) -> None:
    shared = EventBroker()
    exported: list[DomainEvent] = []
    _ = shared.instance(DomainEvent)(exported.append)
    local = order_broker(shared)

    local.publish(confirmed)
    local.publish(confirmed)

    first, replay = exported
    assert type(first) is OrderConfirmedV1
    assert first == replay
    assert first.id == confirmed.id
    assert first.occurred_on == confirmed.occurred_on
    assert first.version == 1
    payload = first.model_dump_json()
    assert loads(payload)['amount'] == '125.50'
    assert OrderConfirmedV1.model_validate_json(payload) == first


def test_confirmation_reads_exact_json_string_amount() -> None:
    payload = '{"order_id":"order-1","amount":"9007199254740992.01","currency":"USD","version":1}'

    event = OrderConfirmedV1.model_validate_json(payload)

    assert event.amount == Decimal('9007199254740992.01')


def test_unsupported_schema_is_rejected() -> None:
    with pytest.raises(ValidationError, match='version'):
        _ = OrderConfirmedV1(order_id='order-1', amount=Decimal(5), currency='USD', version=2)


def test_private_confirmation_is_not_exported() -> None:
    class InternalConfirmation(OrderConfirmed):
        internal_note: str

    shared = EventBroker()
    exported: list[DomainEvent] = []
    _ = shared.instance(DomainEvent)(exported.append)
    internal = InternalConfirmation(
        order_id=OrderId('order-1'), amount=Decimal(5), currency=Currency.USD, internal_note='private'
    )
    with pytest.raises(NotImplementedError, match='No suitable event handlers'):
        order_broker(shared).publish(internal)
    assert not exported


def test_payment_receives_only_its_own_types(confirmed: OrderConfirmed) -> None:
    requests: list[PaymentRequest] = []

    shared = EventBroker()
    subscribe(shared, requests.append)
    order_broker(shared).publish(confirmed)

    assert requests == [PaymentRequest(OrderReference('order-1'), Money(Decimal('125.50'), PaymentCurrency.USD))]


def test_payment_rejects_an_unsupported_currency() -> None:
    shared = EventBroker()
    requests: list[PaymentRequest] = []
    subscribe(shared, requests.append)
    event = OrderConfirmedV1(order_id='order-1', amount=Decimal('125.50'), currency='EUR')
    with pytest.raises(ValueError, match='EUR'):
        shared.publish(event)

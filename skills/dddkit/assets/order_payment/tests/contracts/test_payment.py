from __future__ import annotations

from dataclasses import FrozenInstanceError
from decimal import Decimal, Inexact, localcontext

import pytest
from pydantic import ValidationError

from alternatives.draft.order import OrderConfirmed
from alternatives.draft.order.domain import Currency as OrderCurrency, OrderId
from alternatives.draft.payment import translate
from app.payment.contracts import Currency, Money, OrderReference, PaymentRequest


def mutate(target: object, field: str, replacement: object) -> None:
    setattr(target, field, replacement)


def test_order_confirmation_rejects_an_unsupported_currency() -> None:
    with pytest.raises(ValidationError, match='currency'):
        _ = OrderConfirmed.model_validate({'order_id': 'order-1', 'amount': '125.50', 'currency': 'EUR'})


def test_payment_uses_the_original_amount_on_every_delivery() -> None:
    event = OrderConfirmed(order_id=OrderId('order-1'), amount=Decimal('125.50'), currency=OrderCurrency.USD)
    expected = PaymentRequest(OrderReference('order-1'), Money(Decimal('125.50'), Currency.USD))

    first = translate(event)
    second = translate(event)

    assert first == second == expected
    assert first.total.amount.as_tuple() == Decimal('125.50').as_tuple()
    with pytest.raises(ValidationError):
        mutate(event, 'order_id', 'other')
    with pytest.raises(FrozenInstanceError):
        mutate(first.total, 'amount', Decimal(0))
    with pytest.raises(FrozenInstanceError):
        mutate(first, 'reference', 'other')


@pytest.mark.parametrize('amount', ['NaN', 'Infinity', '-Infinity', '-0.01', '1.005'])
def test_money_rejects_invalid_usd(amount: str) -> None:
    with pytest.raises(ValueError, match='USD'):
        _ = Money(Decimal(amount), Currency.USD)


@pytest.mark.parametrize('amount', ['0', '1.2300', '123456789.01'])
def test_money_preserves_whole_cents_without_rounding(amount: str) -> None:
    with localcontext() as context:
        context.prec = 3
        context.traps[Inexact] = True
        money = Money(Decimal(amount), Currency.USD)
    assert money.amount.as_tuple() == Decimal(amount).as_tuple()

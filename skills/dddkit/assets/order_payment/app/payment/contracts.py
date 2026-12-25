from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import NewType

OrderReference = NewType('OrderReference', str)
_CENT_EXPONENT = -2


class Currency(Enum):
    USD = 'USD'


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: Currency

    def __post_init__(self) -> None:
        if not self.amount.is_finite() or self.amount < 0:
            raise ValueError('USD amount must be finite and nonnegative')
        # Inspect digits without rounding under the caller's decimal context.
        _, digits, exponent = self.amount.as_tuple()
        if isinstance(exponent, int) and exponent < _CENT_EXPONENT and any(digits[exponent - _CENT_EXPONENT :]):
            raise ValueError('USD amount must be whole cents')


@dataclass(frozen=True, slots=True)
class PaymentRequest:
    reference: OrderReference
    total: Money

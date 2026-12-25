from __future__ import annotations

from collections.abc import Iterable
from decimal import MAX_PREC, Context, Decimal, Inexact, InvalidOperation, Overflow, localcontext
from enum import Enum

_CENT_EXPONENT = -2


class Currency(Enum):
    USD = 'USD'


def confirmation_total(subtotals: Iterable[Decimal]) -> Decimal:
    """Sum lazily calculated subtotals without rounding away nonzero digits."""
    try:
        with localcontext(Context(prec=MAX_PREC, traps=[InvalidOperation, Overflow, Inexact])):
            total = sum(subtotals, Decimal(0))
    except (InvalidOperation, Overflow, Inexact) as error:
        raise ValueError('USD total must be finite and nonnegative and exactly representable') from error

    if not total.is_finite() or total < 0:
        raise ValueError('USD total must be finite and nonnegative')
    _, digits, exponent = total.as_tuple()
    if isinstance(exponent, int) and exponent < _CENT_EXPONENT and any(digits[exponent - _CENT_EXPONENT :]):
        raise ValueError('USD total must be whole cents')
    return total

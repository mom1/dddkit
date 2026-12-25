from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from dddkit.pydantic import ValueObject
from pydantic import AfterValidator, Field

from .identifiers import ProductId

PositiveQuantity = Annotated[int, Field(gt=0, strict=True)]
StockQuantity = Annotated[int, Field(ge=0, strict=True)]
_CENT_EXPONENT = -2


def _whole_cents(price: Decimal) -> Decimal:
    # Inspect the digits directly: normalizing under the caller's precision can hide fractional cents.
    _, digits, exponent = price.as_tuple()
    if isinstance(exponent, int) and exponent < _CENT_EXPONENT and any(digits[exponent - _CENT_EXPONENT :]):
        raise ValueError('USD prices must be whole cents')
    return price


Price = Annotated[Decimal, Field(ge=0, allow_inf_nan=False), AfterValidator(_whole_cents)]


class Offer(ValueObject):
    price: Price
    available: StockQuantity


class StockShortfall(ValueObject):
    requested: PositiveQuantity
    available: StockQuantity


class Shortage(ValueError):
    """Current stock cannot fulfill the confirmed cart."""

    def __init__(self, items: dict[ProductId, StockShortfall]) -> None:
        self.items: dict[ProductId, StockShortfall] = items
        super().__init__(f'Insufficient stock for {", ".join(items)}')

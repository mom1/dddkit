from __future__ import annotations

from enum import Enum

from dddkit.pydantic import ValueObject
from pydantic import model_validator
from typing_extensions import Self, override

from ..offers import PositiveQuantity, StockQuantity  # noqa: TID252 - stay within the domain layer


class AdjustmentReason(str, Enum):
    DISCONTINUED = 'discontinued'
    SOLD_OUT = 'sold out'
    QUANTITY_REDUCED = 'quantity reduced'


class Adjustment(ValueObject):
    reason: AdjustmentReason
    requested: PositiveQuantity
    accepted: StockQuantity

    @model_validator(mode='after')
    def check_quantity(self) -> Self:
        if self.reason is AdjustmentReason.QUANTITY_REDUCED:
            valid = 0 < self.accepted < self.requested
        else:
            valid = self.accepted == 0
        if not valid:
            raise ValueError('Invalid accepted quantity for adjustment reason')
        return self

    @override
    def __str__(self) -> str:
        if self.reason is AdjustmentReason.QUANTITY_REDUCED:
            return f'{self.requested} -> {self.accepted}'
        return self.reason.value

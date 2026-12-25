from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, TypeVar

from dddkit.stories import I, Input, Output, Result, Story

from alternatives.dataclasses import Order as DataclassOrder
from alternatives.draft.order.application import Orders
from alternatives.draft.order.domain import Order as PydanticOrder, OrderId, OrderNotFound

T = TypeVar('T', bound=PydanticOrder | DataclassOrder)


@dataclass(kw_only=True, slots=True)
class Confirmation(Output[T]):
    order_id: Input[OrderId]

    order: Result[T] = field(init=False, repr=False)


@dataclass(frozen=True, slots=True)
class SharedConfirmation(Story, Generic[T]):
    """Confirm a draft and save the confirmed order."""

    I.load_order
    I.confirm_order
    I.save_order

    State: type[Confirmation[T]] = field(init=False, default=Confirmation, repr=False)

    def load_order(self, state: Confirmation[T]) -> None:
        order_id = state.order_id
        order = self.orders.get(order_id)
        if order is None:
            raise OrderNotFound(order_id)
        state.order = order

    def confirm_order(self, state: Confirmation[T]) -> None:
        state.order.confirm()

    def save_order(self, state: Confirmation[T]) -> None:
        self.orders.save(state.order)

    orders: Orders[T]

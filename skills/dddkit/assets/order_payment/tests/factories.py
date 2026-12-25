from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

from polyfactory.factories.pydantic_factory import ModelFactory

from alternatives.draft.order.domain import Order, OrderId, ProductId, Quantity


class RestoredOrder(ModelFactory[Order]):
    __check_model__: bool = True
    __model__: type[Order] = Order
    __use_defaults__: ClassVar[bool] = True


class OrderFactory:
    @staticmethod
    def build(order_id: OrderId) -> Order:
        return RestoredOrder.build(order_id=order_id)

    @classmethod
    def created(cls, order_id: OrderId) -> Order:
        return Order.new(order_id)

    @classmethod
    def confirmed(cls, order_id: OrderId, *, pending: bool) -> Order:
        order = cls.created(order_id)
        order.add_line(ProductId('book'), Quantity(value=2), Decimal('62.75'))
        order.confirm()
        if not pending:
            order.clear_events()
        return order

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from dddkit.pydantic import Aggregate, AggregateEvent, Entity, ValueObject
from pydantic import Field, model_validator
from typing_extensions import Self

from .currency import Currency, confirmation_total
from .exceptions import AlreadyConfirmed, DuplicateProduct, EmptyOrder, LineNotFound
from .ids import OrderId, ProductId, new_order_id


class Quantity(ValueObject):
    value: int = Field(gt=0, strict=True)


class Line(Entity):
    product_id: ProductId
    quantity: Quantity
    unit_price: Decimal

    def change_quantity(self, quantity: Quantity) -> bool:
        if self.quantity == quantity:
            return False
        self.quantity = quantity
        return True

    def subtotal(self) -> Decimal:
        return self.unit_price * self.quantity.value


class Order(Aggregate):
    order_id: OrderId = Field(default_factory=new_order_id)
    lines: dict[ProductId, Line] = Field(default_factory=dict)
    confirmed: bool = False
    modified_at: datetime | None = None

    class Created(AggregateEvent):
        order_id: OrderId

    class LineAdded(AggregateEvent):
        product_id: ProductId
        quantity: Quantity
        unit_price: Decimal

    class LineRemoved(AggregateEvent):
        product_id: ProductId

    class LineQuantityChanged(AggregateEvent):
        product_id: ProductId
        quantity: Quantity

    class Confirmed(AggregateEvent):
        order_id: OrderId
        amount: Decimal
        currency: Currency

    @model_validator(mode='after')
    def validate_state(self) -> Self:
        if self.confirmed and not self.lines:
            raise ValueError('Confirmed order must contain a line')
        if any(key != line.product_id for key, line in self.lines.items()):
            raise ValueError('Line key must match its product ID')
        return self

    @classmethod
    def new(cls, order_id: OrderId | None = None) -> Order:
        order = cls() if order_id is None else cls(order_id=order_id)
        order.add_event(cls.Created(order_id=order.order_id))
        return order

    def check_not_confirmed(self) -> None:
        if self.confirmed:
            raise AlreadyConfirmed(self.order_id)

    def check_nonempty(self) -> None:
        if not self.lines:
            raise EmptyOrder(self.order_id)

    def add_line(self, product_id: ProductId, quantity: Quantity, unit_price: Decimal) -> None:
        self.check_not_confirmed()
        if product_id in self.lines:
            raise DuplicateProduct(self.order_id, product_id)
        line = Line(product_id=product_id, quantity=quantity, unit_price=unit_price)
        self.lines[product_id] = line
        self.add_event(self.LineAdded(product_id=product_id, quantity=quantity, unit_price=unit_price))

    def change_quantity(self, product_id: ProductId, quantity: Quantity) -> None:
        self.check_not_confirmed()
        line = self.lines.get(product_id)
        if line is None:
            raise LineNotFound(self.order_id, product_id)
        if line.change_quantity(quantity):
            self.add_event(self.LineQuantityChanged(product_id=product_id, quantity=line.quantity))

    def remove_line(self, product_id: ProductId) -> None:
        self.check_not_confirmed()
        if product_id not in self.lines:
            raise LineNotFound(self.order_id, product_id)
        del self.lines[product_id]
        self.add_event(self.LineRemoved(product_id=product_id))

    def confirm(self) -> None:
        self.check_not_confirmed()
        self.check_nonempty()
        total = confirmation_total(line.subtotal() for line in self.lines.values())
        fact = self.Confirmed(order_id=self.order_id, amount=total, currency=Currency.USD)
        self.confirmed = True
        self.add_event(fact)

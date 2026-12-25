from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from dddkit.dataclasses import Aggregate, AggregateEvent, Entity, ValueObject

from alternatives.draft.order.domain import (
    AlreadyConfirmed,
    Currency,
    DuplicateProduct,
    EmptyOrder,
    LineNotFound,
    OrderId,
    ProductId,
    confirmation_total,
    new_order_id,
)


@dataclass(frozen=True, kw_only=True)
class Quantity(ValueObject):
    value: int

    def __post_init__(self) -> None:
        if type(self.value) is not int or self.value <= 0:
            raise ValueError('Quantity must be a positive integer')


@dataclass(kw_only=True)
class Line(Entity):
    product_id: ProductId
    quantity: Quantity
    unit_price: Decimal

    def __post_init__(self) -> None:
        if not self.unit_price.is_finite():
            raise ValueError('Unit price must be finite')

    def change_quantity(self, quantity: Quantity) -> bool:
        if self.quantity == quantity:
            return False
        self.quantity = quantity
        return True

    def subtotal(self) -> Decimal:
        return self.unit_price * self.quantity.value


@dataclass(kw_only=True)
class Order(Aggregate):
    order_id: OrderId = field(default_factory=new_order_id)
    lines: dict[ProductId, Line] = field(default_factory=dict)
    confirmed: bool = False
    modified_at: datetime | None = None

    @dataclass(frozen=True, kw_only=True)
    class Created(AggregateEvent):
        order_id: OrderId

    @dataclass(frozen=True, kw_only=True)
    class LineAdded(AggregateEvent):
        product_id: ProductId
        quantity: Quantity
        unit_price: Decimal

    @dataclass(frozen=True, kw_only=True)
    class LineRemoved(AggregateEvent):
        product_id: ProductId

    @dataclass(frozen=True, kw_only=True)
    class LineQuantityChanged(AggregateEvent):
        product_id: ProductId
        quantity: Quantity

    @dataclass(frozen=True, kw_only=True)
    class Confirmed(AggregateEvent):
        order_id: OrderId
        amount: Decimal
        currency: Currency

    def __post_init__(self) -> None:
        if self.confirmed and not self.lines:
            raise ValueError('Confirmed order must contain a line')
        if any(key != line.product_id for key, line in self.lines.items()):
            raise ValueError('Line key must match its product ID')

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

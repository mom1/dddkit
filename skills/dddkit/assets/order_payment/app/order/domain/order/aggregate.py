from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Context, Decimal, DecimalException, localcontext
from enum import Enum

from dddkit.pydantic import Aggregate, AggregateEvent, ValueObject
from pydantic import AwareDatetime, Field, TypeAdapter, model_validator
from typing_extensions import Self, override

from ..cart.offer import CartOffer, CartOfferItem  # noqa: TID252 - stay within the domain layer
from ..identifiers import (  # noqa: TID252 - stay within the domain layer
    CartId,
    CustomerId,
    NonEmptyProductId,
    OrderId,
    ProductId,
    new_order_id,
)
from ..offers import (  # noqa: TID252 - stay within the domain layer
    PositiveQuantity,
    Price,
    Shortage,
    StockQuantity,
)

_stock_quantities = TypeAdapter(dict[ProductId, StockQuantity])
_USD_CONTEXT = Context(prec=28, rounding=ROUND_HALF_UP)
_CENT = Decimal('0.01')


class OrderLine(ValueObject):
    requested_quantity: PositiveQuantity
    actual_quantity: StockQuantity
    unit_price: Price

    @classmethod
    def from_offer(cls, item: CartOfferItem) -> Self:
        if item.offer is None or not item.sufficient:
            raise Shortage({item.product_id: item.shortfall})
        return cls(requested_quantity=item.requested, actual_quantity=item.requested, unit_price=item.offer.price)

    @model_validator(mode='after')
    def _validate_actual(self) -> Self:
        if self.actual_quantity > self.requested_quantity:
            raise ValueError('Actual quantity cannot exceed requested quantity')
        return self


class CancellationReason(str, Enum):
    TIMEOUT = 'timeout'
    FAILED = 'failed'
    OUT_OF_STOCK = 'out_of_stock'

    @override
    def __str__(self) -> str:
        return self.value


class Order(Aggregate):
    order_id: OrderId
    cart_id: CartId
    customer_id: CustomerId
    lines: dict[NonEmptyProductId, OrderLine]
    created_at: AwareDatetime
    modified_at: AwareDatetime | None = None
    placed_at: AwareDatetime | None = None
    picked_at: AwareDatetime | None = None
    cancelled_at: AwareDatetime | None = None
    cancellation_reason: CancellationReason | None = None

    class Created(AggregateEvent):
        order_id: OrderId = Field(default_factory=new_order_id)

    class Placed(AggregateEvent):
        order_id: OrderId
        changes: dict[ProductId, int] = Field(default_factory=dict)

    class Picked(AggregateEvent):
        order_id: OrderId
        amount: Price
        currency: str
        changes: dict[ProductId, int] = Field(default_factory=dict)

    class Cancelled(AggregateEvent):
        order_id: OrderId
        reason: CancellationReason
        changes: dict[ProductId, int] = Field(default_factory=dict)

    @classmethod
    def create(cls, offer: CartOffer) -> Self:
        if not offer.items:
            raise ValueError('Cannot create an empty order')
        if shortages := offer.shortages:
            raise Shortage(shortages)

        lines = {item.product_id: OrderLine.from_offer(item) for item in offer.items}
        # Reservation and picking can only reduce nonnegative line totals.
        try:
            _ = cls._calculate_total(lines)
        except DecimalException as error:
            raise ValueError('Order total cannot be represented in USD cents') from error
        created = cls.Created()
        order = cls(
            order_id=created.order_id,
            cart_id=offer.cart_id,
            customer_id=offer.customer_id,
            lines=lines,
            created_at=created.occurred_on,
        )
        order.add_event(created)
        return order

    @property
    def requested(self) -> dict[ProductId, int]:
        return {product: line.requested_quantity for product, line in self.lines.items()}

    @property
    def actual(self) -> dict[ProductId, int]:
        return {product: line.actual_quantity for product, line in self.lines.items()}

    @property
    def total(self) -> Decimal:
        return self._calculate_total(self.lines)

    def expired(self, now: datetime) -> bool:
        if now.utcoffset() is None:
            raise ValueError('Expected a timezone-aware datetime')
        # Compare instants even when a local clock repeats an hour.
        elapsed = now.astimezone(timezone.utc) - self.created_at.astimezone(timezone.utc)
        return self._pending and elapsed >= timedelta(hours=1)

    def reserve(self, quantities: dict[ProductId, int]) -> None:
        if not self._pending:
            raise ValueError('Only a pending order can be placed')
        lines, changes = self._count_stock(quantities)
        self.lines = lines
        if any(quantities.values()):
            placed = self.Placed(order_id=self.order_id, changes=changes)
            self.placed_at = placed.occurred_on
            self.add_event(placed)
        else:
            self._cancel(CancellationReason.OUT_OF_STOCK, changes)

    def pick(self, quantities: dict[ProductId, int]) -> None:
        if self.placed_at is None or self.picked_at is not None or self.cancelled_at is not None:
            raise ValueError('Only a placed order awaiting picking can be picked')
        lines, changes = self._count_stock(quantities)
        if not any(quantities.values()):
            self.lines = lines
            self._cancel(CancellationReason.OUT_OF_STOCK, changes)
            return
        picked = self.Picked(
            order_id=self.order_id, amount=self._calculate_total(lines), currency='USD', changes=changes
        )
        self.lines = lines
        self.picked_at = picked.occurred_on
        self.add_event(picked)

    def cancel(self, reason: CancellationReason) -> None:
        if not self._pending:
            raise ValueError('Only a pending order can be cancelled for timeout or failure')
        if reason not in (CancellationReason.TIMEOUT, CancellationReason.FAILED):
            raise ValueError('Expected timeout or failed cancellation reason')
        self._cancel(reason, {})

    @property
    def _pending(self) -> bool:
        return self.placed_at is None and self.cancelled_at is None

    @staticmethod
    def _calculate_total(lines: dict[ProductId, OrderLine]) -> Decimal:
        with localcontext(_USD_CONTEXT):
            total = sum((line.unit_price * line.actual_quantity for line in lines.values()), Decimal(0))
            return total.quantize(_CENT)

    def _count_stock(self, quantities: dict[ProductId, int]) -> tuple[dict[ProductId, OrderLine], dict[ProductId, int]]:
        """Prepare a complete count; omitted lines have no stock at this stage."""
        stock = _stock_quantities.validate_python(quantities)
        for product, quantity in stock.items():
            line = self.lines.get(product)
            if line is None or quantity > line.actual_quantity:
                raise ValueError(f'Unexpected stock quantity for {product}')
        lines: dict[ProductId, OrderLine] = {}
        changes: dict[ProductId, int] = {}
        for product, line in self.lines.items():
            quantity = stock.get(product, 0)
            if quantity == line.actual_quantity:
                lines[product] = line
                continue
            lines[product] = OrderLine(
                requested_quantity=line.requested_quantity,
                actual_quantity=quantity,
                unit_price=line.unit_price,
            )
            changes[product] = quantity
        return lines, changes

    def _cancel(self, reason: CancellationReason, changes: dict[ProductId, int]) -> None:
        cancelled = self.Cancelled(order_id=self.order_id, reason=reason, changes=changes)
        self.cancelled_at = cancelled.occurred_on
        self.cancellation_reason = reason
        self.add_event(cancelled)

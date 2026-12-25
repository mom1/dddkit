from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from functools import singledispatch
from sqlite3 import Row
from typing import cast

from alternatives.draft.order.domain import Line, Order, OrderId, ProductId, Quantity

from .memory import MemoryOrder


@singledispatch
def to_line(source: object) -> Line | None:
    raise TypeError(f'Cannot map {type(source).__name__} to Line')


@to_line.register(Row)
def _(row: Row) -> Line | None:
    if row['product_id'] is None:
        return None
    return Line(
        product_id=ProductId(cast('str', row['product_id'])),
        quantity=Quantity(value=cast('int', row['quantity'])),
        unit_price=Decimal(cast('str', row['price'])),
    )


@singledispatch
def to_order(source: object) -> Order:
    raise TypeError(f'Cannot map {type(source).__name__} to Order')


@to_order.register(list)
def _(rows: list[Row]) -> Order:
    if not rows:
        raise ValueError('Missing order row')
    root = rows[0]
    lines: dict[ProductId, Line] = {}
    for row in rows:
        line = to_line(row)
        if row['order_id'] != root['order_id']:
            raise ValueError('Different order in joined rows')
        if line is None:
            continue
        if line.product_id in lines:
            raise ValueError('Duplicate stored product')
        lines[line.product_id] = line
    return Order(
        order_id=OrderId(cast('str', root['order_id'])),
        confirmed=bool(cast('int', root['confirmed'])),
        lines=lines,
        modified_at=datetime.fromisoformat(cast('str', root['modified_at'])),
    )


@to_order.register(dict)
def _(record: MemoryOrder) -> Order:
    if not MemoryOrder.__required_keys__.issubset(record):
        raise TypeError('Cannot map incomplete dict to Order')
    lines = {
        ProductId(product): Line(
            product_id=ProductId(product),
            quantity=Quantity(value=cast('int', row['quantity'])),
            unit_price=Decimal(cast('str', row['price'])),
        )
        for product, row in record['lines'].items()
    }
    return Order(
        order_id=OrderId(record['order_id']),
        confirmed=record['confirmed'],
        lines=lines,
        modified_at=datetime.fromisoformat(record['modified_at']),
    )

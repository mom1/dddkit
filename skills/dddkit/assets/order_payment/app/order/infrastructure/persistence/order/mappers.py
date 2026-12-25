from __future__ import annotations

from functools import singledispatch
from json import loads
from sqlite3 import Row

from app.order.domain import Order

from .records import OrderRecord


@singledispatch
def to_order(source: object) -> Order:
    raise TypeError(f'Cannot map {type(source).__name__} to Order')


@to_order.register(list)
def _(rows: list[Row]) -> Order:
    root = rows[0]
    record: OrderRecord = {
        'order_id': root['order_id'],
        'cart_id': root['cart_id'],
        'header': root['header'],
        'modified_at': root['modified_at'],
        'lines': {
            row['product']: {
                'order_id': row['order_id'],
                'product': row['product'],
                'quantity': row['quantity'],
                'requested': row['requested'],
                'price': row['price'],
            }
            for row in rows
            if row['product'] is not None
        },
    }
    return to_order(record)


@to_order.register(dict)
def _(record: OrderRecord) -> Order:
    lines = {
        product: {
            'requested_quantity': row['requested'],
            'actual_quantity': row['quantity'],
            'unit_price': row['price'],
        }
        for product, row in record['lines'].items()
    }
    return Order.model_validate({**loads(record['header']), 'modified_at': record['modified_at'], 'lines': lines})

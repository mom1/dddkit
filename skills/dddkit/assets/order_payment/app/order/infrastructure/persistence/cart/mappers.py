from __future__ import annotations

from functools import singledispatch
from sqlite3 import Row

from app.order.domain import ShoppingCart

from .records import CartRecord


@singledispatch
def to_cart(source: object) -> ShoppingCart:
    raise TypeError(f'Cannot map {type(source).__name__} to ShoppingCart')


@to_cart.register(list)
def _(rows: list[Row]) -> ShoppingCart:
    root = rows[0]
    return ShoppingCart.model_validate(
        {
            'cart_id': root['cart_id'],
            'customer_id': root['customer_id'],
            'modified_at': root['modified_at'],
            'checked_out': root['checked_out'],
            'items': {row['product']: row['quantity'] for row in rows if row['product'] is not None},
        }
    )


@to_cart.register(dict)
def _(record: CartRecord) -> ShoppingCart:
    return ShoppingCart.model_validate(record)

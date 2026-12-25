from __future__ import annotations

from typing import NamedTuple

LineParams = dict[str, str | int | None]


class LineWrites(NamedTuple):
    additions: tuple[LineParams, ...] = ()
    updates: tuple[LineParams, ...] = ()
    removals: tuple[LineParams, ...] = ()

    def __bool__(self) -> bool:
        return any(self)

    def check_order(self, key: str) -> None:
        if any(row['order_id'] != key for batch in self for row in batch):
            raise ValueError('Different order in line batch')


class LineChanges:
    """The first event tells us whether the row existed.

    Keep only its final recorded values.
    """

    def __init__(self) -> None:
        self._new: dict[str, LineParams] = {}
        self._stored: dict[str, LineParams] = {}

    def add(self, order_id: str, product_id: str, quantity: int, price: str) -> None:
        batch = self._stored if product_id in self._stored else self._new
        batch[product_id] = {'order_id': order_id, 'product_id': product_id, 'quantity': quantity, 'price': price}

    def change_quantity(self, order_id: str, product_id: str, quantity: int) -> None:
        batch = self._new if product_id in self._new else self._stored
        previous = batch.get(product_id, {'order_id': order_id, 'product_id': product_id, 'price': None})
        batch[product_id] = {**previous, 'quantity': quantity}

    def remove(self, order_id: str, product_id: str) -> None:
        if product_id in self._new:
            del self._new[product_id]
        else:
            self._stored[product_id] = {'order_id': order_id, 'product_id': product_id}

    def snapshot(self) -> LineWrites:
        return LineWrites(
            additions=tuple(self._new.values()),
            updates=tuple(row for row in self._stored.values() if 'quantity' in row),
            removals=tuple(row for row in self._stored.values() if 'quantity' not in row),
        )

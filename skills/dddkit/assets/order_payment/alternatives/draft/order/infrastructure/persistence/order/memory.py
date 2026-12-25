from __future__ import annotations

from copy import deepcopy
from typing import TypedDict, cast

from typing_extensions import override

from .changes_handler import OrderParams
from .line_changes import LineParams, LineWrites
from .repository import OrderStore, SaveConflict


class MemoryOrder(TypedDict):
    order_id: str
    confirmed: bool
    modified_at: str
    lines: dict[str, LineParams]


class InMemoryOrderDAO(OrderStore[MemoryOrder]):
    """Apply one plan to a private copy before replacing the stored order."""

    def __init__(self) -> None:
        self._orders: dict[str, MemoryOrder] = {}

    @override
    def load(self, key: str) -> MemoryOrder | None:
        return deepcopy(self._orders.get(key))

    @override
    def create(self, order: OrderParams, lines: LineWrites) -> None:
        key = order['order_id']
        if key in self._orders:
            raise SaveConflict(key)
        self._write(order, lines, {})

    @override
    def save(self, order: OrderParams, lines: LineWrites) -> None:
        key = order['order_id']
        stored = self._current(key, order.get('expected_modified_at'))
        if stored['confirmed']:
            raise SaveConflict(key)
        self._write(order, lines, stored['lines'].copy())

    @override
    def delete(self, order: dict[str, str]) -> None:
        key = order['order_id']
        _ = self._current(key, order['expected_modified_at'])
        del self._orders[key]

    def _current(self, key: str, expected: str | None) -> MemoryOrder:
        stored = self._orders.get(key)
        if stored is None or stored['modified_at'] != expected:
            raise SaveConflict(key)
        return stored

    def _write(self, order: OrderParams, lines: LineWrites, products: dict[str, LineParams]) -> None:
        key = order['order_id']
        lines.check_order(key)
        for row in lines.additions:
            product = cast('str', row['product_id'])
            if product in products:
                raise SaveConflict(key)
            products[product] = row.copy()
        for row in lines.updates:
            product = cast('str', row['product_id'])
            if product not in products:
                raise SaveConflict(key)
            updated = products[product].copy()
            updated['quantity'] = row['quantity']
            if row['price'] is not None:
                updated['price'] = row['price']
            products[product] = updated
        for row in lines.removals:
            if products.pop(cast('str', row['product_id']), None) is None:
                raise SaveConflict(key)
        self._orders[key] = {
            'order_id': key,
            'confirmed': order['confirmed'],
            'modified_at': order['modified_at'],
            'lines': products,
        }

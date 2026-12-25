from __future__ import annotations

from sqlite3 import Row
from typing import NamedTuple

from typing_extensions import TypedDict


class CartRow(TypedDict):
    cart_id: str
    customer_id: str
    modified_at: str


class CartChange(CartRow):
    expected: str | None


class ItemKey(TypedDict):
    cart_id: str
    product: str


class ItemRow(ItemKey):
    quantity: int


class HistoryRow(TypedDict):
    cart_id: str
    kind: str
    payload: str


class CartWrite(NamedTuple):
    root: CartChange
    additions: list[ItemRow]
    updates: list[ItemRow]
    removals: list[ItemKey]
    history: list[HistoryRow]

    @classmethod
    def check_version(cls, cart_id: str, customer_id: str, expected: str) -> CartWrite:
        root = CartChange(cart_id=cart_id, customer_id=customer_id, modified_at=expected, expected=expected)
        return cls(root=root, additions=[], updates=[], removals=[], history=[])

    def validate_owner(self) -> None:
        for rows in (self.additions, self.updates, self.removals, self.history):
            if any(row['cart_id'] != self.root['cart_id'] for row in rows):
                raise ValueError('Mismatched cart_id in cart write')


class StoredCart(CartRow):
    items: dict[str, int]


class CartRecord(StoredCart):
    checked_out: bool


CartSource = list[Row] | CartRecord

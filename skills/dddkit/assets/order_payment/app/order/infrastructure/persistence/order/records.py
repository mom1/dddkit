from __future__ import annotations

from sqlite3 import Row
from typing import NamedTuple

from typing_extensions import TypedDict


class OrderRow(TypedDict):
    order_id: str
    cart_id: str
    header: str
    modified_at: str


class OrderChange(OrderRow):
    expected: str | None
    customer_id: str
    cart_stamp: str | None


class QuantityChange(TypedDict):
    order_id: str
    product: str
    quantity: int


class LineRow(QuantityChange):
    requested: int
    price: str


class OutboxRow(TypedDict):
    event_id: str
    kind: str
    payload: str
    order_id: str


class OrderWrite(NamedTuple):
    root: OrderChange
    additions: list[LineRow]
    updates: list[QuantityChange]
    outbox: list[OutboxRow]

    def validate_owner(self) -> None:
        for rows in (self.additions, self.updates, self.outbox):
            if any(row['order_id'] != self.root['order_id'] for row in rows):
                raise ValueError('Mismatched order_id in order write')


class OrderRecord(OrderRow):
    lines: dict[str, LineRow]


OrderSource = list[Row] | OrderRecord

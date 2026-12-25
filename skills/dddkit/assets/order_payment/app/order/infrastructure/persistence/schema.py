from __future__ import annotations

from sqlite3 import Connection

from .cart.schema import create_cart_schema
from .order.schema import create_order_schema
from .sqlite import transaction


def create_schema(connection: Connection) -> None:
    with transaction(connection) as db:
        create_cart_schema(db)
        create_order_schema(db)

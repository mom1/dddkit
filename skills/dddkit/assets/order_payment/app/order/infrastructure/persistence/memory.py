from __future__ import annotations

from .cart.records import HistoryRow, StoredCart
from .order.records import OrderRecord, OutboxRow


class MemoryStorage:
    """Shared collections for sequential tests.

    Each DAO owns its queries and writes.
    """

    def __init__(self) -> None:
        self.carts: dict[str, StoredCart] = {}
        self.orders: dict[str, OrderRecord] = {}
        self.history: list[HistoryRow] = []
        self.outbox: dict[tuple[str, str], OutboxRow] = {}
        self.event_ids: set[str] = set()
        self.acknowledged: set[str] = set()

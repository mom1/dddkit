from __future__ import annotations

from collections.abc import Callable

from app.order.domain import Offer, ProductId

Offers = Callable[[dict[ProductId, int]], dict[ProductId, Offer]]


class WriteConflict(RuntimeError):
    """The guarded write was rejected without committing any changes."""

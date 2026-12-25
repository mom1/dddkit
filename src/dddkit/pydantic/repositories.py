"""Repository protocols.

Repositories may use a changes handler to translate aggregate events into persistence changes and messages. The
protocol does not prescribe transaction scope or when to publish those messages.
"""

from typing import Protocol, TypeVar

from .aggregates import Aggregate

T = TypeVar('T', bound=Aggregate)
T_ID_contra = TypeVar('T_ID_contra', contravariant=True)


class Repository(Protocol[T, T_ID_contra]):
    """DDD repository protocol.

    Focused on the persistence mechanism.
    """

    async def save(self, aggregate: T) -> None:
        """Saves aggregate to repository."""

    async def get(self, aggregate_id: T_ID_contra) -> T | None:
        """Returns aggregate by its identifier."""

    async def delete(self, aggregate: T) -> None:
        """Deletes aggregate from repository."""

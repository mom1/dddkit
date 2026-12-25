from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import ParamSpec, TypeVar

from dishka import Container
from dishka.integrations.base import wrap_injection

P = ParamSpec('P')
T = TypeVar('T')
_root: ContextVar[Container] = ContextVar('bookstore_root')


@contextmanager
def dishka_context(container: Container) -> Generator[None, None, None]:
    token = _root.set(container)
    try:
        yield
    finally:
        _root.reset(token)


def _container(_args: tuple[object, ...], _kwargs: dict[str, object]) -> Container:
    try:
        return _root.get()
    except LookupError as error:
        raise RuntimeError('Publish events inside dishka_context(root)') from error


def inject(handler: Callable[P, T]) -> Callable[P, T]:
    """Resolve sync and async handler dependencies from the active app container."""
    return wrap_injection(func=handler, container_getter=_container)

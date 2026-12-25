from __future__ import annotations

from asyncio import CancelledError, Event, Future, Task, create_task, get_running_loop, shield, wait_for
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from gc import collect
from inspect import CORO_CLOSED, CORO_SUSPENDED, getcoroutinestate
from threading import Event as ThreadEvent
from types import CoroutineType, ModuleType
from unittest.mock import Mock

import pytest

from dddkit import dataclasses as dc, pydantic as pd


@pytest.fixture(params=[dc, pd], ids=['dataclasses', 'pydantic'])
def model(request: pytest.FixtureRequest) -> ModuleType:
    return request.param


class StartPayment:
    def __init__(self) -> None:
        self.received: list[object] = []

    async def __call__(self, event: object) -> None:
        self.received.append(event)


@pytest.mark.parametrize('parallel', [False, True])
async def test_publish_awaits_callable_subscriber_once(model: ModuleType, parallel: bool) -> None:
    broker = model.EventBroker(parallel=parallel)
    event = model.DomainEvent()
    payment = StartPayment()
    broker.subscribe(bool, payment)

    await broker.async_publish(event)

    assert payment.received == [event]


@pytest.fixture
async def occupied_default_executor() -> AsyncIterator[Future[bool]]:
    loop = get_running_loop()
    started, release = Event(), ThreadEvent()

    def occupy_worker() -> bool:
        loop.call_soon_threadsafe(started.set)
        return release.wait()

    loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
    occupied = loop.run_in_executor(None, occupy_worker)
    try:
        await wait_for(started.wait(), timeout=5)
        yield occupied
    finally:
        release.set()
        await occupied
        await loop.shutdown_default_executor()


async def test_parallel_publish_delivers_async_callable_while_executor_is_busy(
    model: ModuleType, occupied_default_executor: Future[bool]
) -> None:
    broker = model.EventBroker(parallel=True)
    event = model.DomainEvent()
    payment = StartPayment()
    broker.subscribe(bool, payment)

    await wait_for(broker.async_publish(event), timeout=1)

    assert payment.received == [event]
    assert not occupied_default_executor.done()


@pytest.mark.parametrize('parallel', [False, True])
async def test_publish_propagates_failure_from_returned_future(model: ModuleType, parallel: bool) -> None:
    failed: Future[None] = get_running_loop().create_future()
    failed.set_exception(ValueError('payment failed'))

    def start_payment(_: object) -> Awaitable[None]:
        return failed

    broker = model.EventBroker(parallel=parallel)
    broker.subscribe(bool, start_payment)
    with pytest.raises(ValueError, match='payment failed'):
        await broker.async_publish(model.DomainEvent())


def test_sync_publish_rejects_async_subscriber(model: ModuleType) -> None:
    broker = model.EventBroker()
    broker.subscribe(bool, StartPayment())

    with pytest.raises(TypeError, match='synchronous'):
        broker.publish(model.DomainEvent())


async def test_sync_publish_does_not_cancel_borrowed_future(model: ModuleType) -> None:
    pending: Future[None] = get_running_loop().create_future()
    broker = model.EventBroker()

    def subscriber(_: object) -> Awaitable[None]:
        return pending

    broker.subscribe(bool, subscriber)

    with pytest.raises(TypeError, match='synchronous'):
        broker.publish(model.DomainEvent())
    assert not pending.done()


async def cancel_publication(publication: Task[None]) -> None:
    publication.cancel()
    with pytest.raises(CancelledError):
        await wait_for(shield(publication), timeout=5)


async def cancel_publication_before_subscriber_returns(
    model: ModuleType, subscriber: Callable[[], Awaitable[None]]
) -> None:
    loop = get_running_loop()
    started, release = Event(), ThreadEvent()

    def blocked_subscriber(_: object) -> Awaitable[None]:
        loop.call_soon_threadsafe(started.set)
        release.wait()
        return subscriber()

    broker = model.EventBroker(parallel=True)
    broker.subscribe(bool, blocked_subscriber)
    publication = create_task(broker.async_publish(model.DomainEvent()))
    try:
        await wait_for(started.wait(), timeout=5)
        await cancel_publication(publication)
    finally:
        release.set()
        await loop.shutdown_default_executor()


async def test_cancelled_parallel_publish_closes_late_coroutine(model: ModuleType) -> None:
    delivered = Event()
    returned: list[CoroutineType[None, None, None]] = []

    async def deliver() -> None:
        delivered.set()

    def subscriber() -> Awaitable[None]:
        delivery = deliver()
        returned.append(delivery)
        return delivery

    try:
        await cancel_publication_before_subscriber_returns(model, subscriber)

        assert [getcoroutinestate(delivery) for delivery in returned] == [CORO_CLOSED]
        assert not delivered.is_set()
    finally:
        for delivery in returned:
            delivery.close()


async def test_cancelled_parallel_publish_leaves_late_borrowed_future_pending(model: ModuleType) -> None:
    pending: Future[None] = get_running_loop().create_future()

    await cancel_publication_before_subscriber_returns(model, lambda: pending)

    assert not pending.done()


async def test_cancelled_parallel_publish_does_not_close_a_started_coroutine(model: ModuleType) -> None:
    pending: Future[None] = get_running_loop().create_future()

    async def deliver() -> None:
        await pending

    delivery = deliver()
    try:
        assert delivery.send(None) is pending

        await cancel_publication_before_subscriber_returns(model, lambda: delivery)

        assert getcoroutinestate(delivery) == CORO_SUSPENDED
    finally:
        delivery.close()


async def test_cancelled_parallel_publish_consumes_late_subscriber_error(model: ModuleType) -> None:
    loop = get_running_loop()
    previous_handler = loop.get_exception_handler()
    exception_handler = Mock()
    loop.set_exception_handler(exception_handler)

    def subscriber() -> Awaitable[None]:
        raise ValueError('late subscriber failure')

    try:
        await cancel_publication_before_subscriber_returns(model, subscriber)
        collect()

        exception_handler.assert_not_called()
    finally:
        loop.set_exception_handler(previous_handler)


async def test_cancelled_parallel_publish_skips_queued_subscriber(model: ModuleType) -> None:
    loop = get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
    release, delivered = ThreadEvent(), ThreadEvent()
    occupied = loop.run_in_executor(None, release.wait)
    dispatched = Event()

    async def peer(_: object) -> None:
        dispatched.set()

    def subscriber(_: object) -> None:
        delivered.set()

    broker = model.EventBroker(parallel=True)
    broker.subscribe(bool, peer)
    broker.subscribe(bool, subscriber)
    publication = create_task(broker.async_publish(model.DomainEvent()))
    try:
        # Both invocations are scheduled by gather before this waiter resumes.
        await wait_for(dispatched.wait(), timeout=5)
        await cancel_publication(publication)
    finally:
        release.set()
        await occupied
        await loop.shutdown_default_executor()

    assert not delivered.is_set()

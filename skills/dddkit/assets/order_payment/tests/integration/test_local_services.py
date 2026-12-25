from __future__ import annotations

from contextlib import closing
from decimal import Decimal
from pathlib import Path
from sqlite3 import Connection, OperationalError, connect

import pytest
from pydantic import ValidationError

from app.integrations.transport import Transport
from app.order import ORDER_PICKED, OrderPicked
from app.order.domain import OrderId, ProductId
from app.payment.contracts import Currency, Money, OrderReference, PaymentRequest
from app.payment.simulator import Payment
from app.warehouse.contracts import ReleaseStock, ReserveStock, StartPicking
from app.warehouse.simulator import Warehouse

BOOK = ProductId('book')
FIRST = OrderId('first')
LATE = OrderId('late')


@pytest.mark.parametrize(
    ('order_id', 'items'),
    [
        pytest.param(FIRST, {BOOK: -1}, id='negative'),
        pytest.param(FIRST, {BOOK: 0}, id='zero'),
        pytest.param(FIRST, {BOOK: True}, id='boolean'),
        pytest.param(FIRST, {}, id='empty-items'),
        pytest.param(FIRST, {'': 1}, id='empty-product'),
        pytest.param('', {BOOK: 1}, id='empty-order'),
    ],
)
def test_invalid_reservation_leaves_stock_and_claims_unchanged(
    connection: Connection, order_id: str, items: dict[str, int]
) -> None:
    stock = Warehouse(Transport(connection))
    stock.receive(BOOK, 2)
    writes = connection.total_changes

    with pytest.raises(ValidationError):
        _ = stock.reserve(order_id, items)

    assert connection.total_changes == writes
    assert stock.available(BOOK) == 2
    assert stock.reserve(FIRST, {BOOK: 1}) == {BOOK: 1}
    assert stock.available(BOOK) == 1


def test_last_copy_survives_redelivery_and_restart(tmp_path: Path) -> None:
    path = tmp_path / 'warehouse.db'
    with closing(connect(path)) as connection:
        stock = Warehouse(Transport(connection))
        stock.receive(BOOK, 1)
        assert stock.reserve(FIRST, {BOOK: 2}) == {BOOK: 1}

    with closing(connect(path)) as fresh:
        reopened = Warehouse(Transport(fresh))
        assert reopened.reserve(FIRST, {BOOK: 2}) == {BOOK: 1}
        assert reopened.reserve(OrderId('second'), {BOOK: 1}) == {BOOK: 0}
        for source in ('release', 'again'):
            with reopened.transport.transaction():
                reopened.transport.enqueue('warehouse', source, ReleaseStock(order_id=FIRST).model_dump_json())
            reopened.process()
        assert reopened.reserve(FIRST, {BOOK: 2}) == {}
        assert reopened.available(BOOK) == 1


def test_cancellation_arrives_before_reservation(connection: Connection) -> None:
    stock = Warehouse(Transport(connection))
    with stock.transport.transaction():
        stock.transport.enqueue('warehouse', 'early', ReleaseStock(order_id=LATE).model_dump_json())
    stock.process()
    stock.receive(BOOK, 2)
    assert stock.reserve(LATE, {BOOK: 1}) == {}
    assert stock.available(BOOK) == 2


@pytest.fixture
def payment(connection: Connection) -> Payment:
    return Payment(Transport(connection))


def enqueue_pick(payment: Payment, amount: str) -> OrderPicked:
    event = OrderPicked(order_id=FIRST, amount=Decimal(amount), currency='USD')
    with payment.transport.transaction():
        payment.transport.enqueue(ORDER_PICKED, str(event.id), event.model_dump_json())
    return event


@pytest.fixture
async def existing_hold(payment: Payment) -> PaymentRequest:
    _ = enqueue_pick(payment, '12.50')
    await payment.process()
    expected = PaymentRequest(OrderReference(FIRST), Money(Decimal('12.50'), Currency.USD))
    assert payment.holds == [expected]
    return expected


async def test_payment_reserves_only_the_picked_amount_once(payment: Payment, existing_hold: PaymentRequest) -> None:
    _ = enqueue_pick(payment, '12.50')

    await payment.process()

    assert payment.holds == [existing_hold]
    assert not payment.transport.pending(ORDER_PICKED)


async def test_conflicting_pick_leaves_only_the_conflict_pending(payment: Payment) -> None:
    _ = enqueue_pick(payment, '12.50')
    _ = enqueue_pick(payment, '12.50')
    conflict = enqueue_pick(payment, '25.00')

    with pytest.raises(ValueError, match='different amount'):
        await payment.process()

    assert payment.holds == [PaymentRequest(OrderReference(FIRST), Money(Decimal('12.50'), Currency.USD))]
    assert payment.transport.pending(ORDER_PICKED) == [(str(conflict.id), conflict.model_dump_json())]


async def test_mismatched_event_id_cannot_start_a_hold(payment: Payment) -> None:
    queue = payment.transport
    event = OrderPicked(order_id=FIRST, amount=Decimal(1), currency='USD')
    with queue.transaction():
        queue.enqueue(ORDER_PICKED, 'wrong', event.model_dump_json())
    with pytest.raises(ValueError, match='Invalid OrderPicked'):
        await payment.process()
    assert not payment.holds
    assert queue.pending(ORDER_PICKED)


async def test_payment_holds_the_exact_json_string_amount(payment: Payment) -> None:
    _ = enqueue_pick(payment, '9007199254740992.01')

    await payment.process()

    assert payment.holds == [PaymentRequest(OrderReference(FIRST), Money(Decimal('9007199254740992.01'), Currency.USD))]
    assert not payment.transport.pending(ORDER_PICKED)


def test_warehouse_rejects_picking_after_release(connection: Connection) -> None:
    queue = Transport(connection)
    stock = Warehouse(queue)
    stock.receive(BOOK, 1)
    _ = stock.reserve(FIRST, {BOOK: 1})
    with queue.transaction():
        queue.enqueue('warehouse', 'cancel', ReleaseStock(order_id=FIRST).model_dump_json())
        queue.enqueue('warehouse', 'late', StartPicking(order_id=FIRST).model_dump_json())
    stock.process()
    with pytest.raises(ValueError, match='has not started'):
        stock.complete(FIRST, {BOOK: 1})
    assert stock.available(BOOK) == 1


def test_excess_count_leaves_picking_open(connection: Connection) -> None:
    queue = Transport(connection)
    stock = Warehouse(queue)
    stock.receive(BOOK, 1)
    _ = stock.reserve(FIRST, {BOOK: 1})
    with queue.transaction():
        queue.enqueue('warehouse', 'job', StartPicking(order_id=FIRST).model_dump_json())
    stock.process()
    with pytest.raises(ValueError, match='Invalid picking count'):
        stock.complete(FIRST, {BOOK: 2})
    stock.complete(FIRST, {BOOK: 1})
    assert len(queue.pending('order')) == 1


def test_conflicting_message_does_not_replace_original(connection: Connection) -> None:
    queue = Transport(connection)
    with queue.transaction():
        queue.enqueue('order', 'id', 'original')
    with pytest.raises(ValueError, match='Conflicting message'), queue.transaction():
        queue.enqueue('order', 'id', 'changed')
    assert queue.pending('order') == [('id', 'original')]
    with pytest.raises(ValueError, match='Unknown response'):
        _ = queue.original('warehouse', 'id')


def test_queue_does_not_commit_an_existing_transaction(connection: Connection) -> None:
    queue = Transport(connection)
    _ = connection.execute('BEGIN')
    with pytest.raises(RuntimeError, match='idle connection'), queue.transaction():
        pytest.fail('Nested transaction')
    assert connection.in_transaction
    connection.rollback()
    with pytest.raises(OperationalError, match='no such table'), queue.transaction():
        _ = connection.execute('DELETE FROM missing_table')


def test_busy_database_retains_command(tmp_path: Path) -> None:
    path = tmp_path / 'services.db'
    with closing(connect(path, timeout=0)) as db, closing(connect(path)) as other:
        queue = Transport(db)
        stock = Warehouse(queue)
        with queue.transaction():
            queue.enqueue('warehouse', 'reserve', ReserveStock(order_id=FIRST, items={BOOK: 1}).model_dump_json())
        _ = other.execute('BEGIN IMMEDIATE')
        with pytest.raises(TimeoutError, match='Transport busy'):
            stock.process()
        other.rollback()
        stock.process()
        assert not queue.pending('warehouse')
        assert len(queue.pending('order')) == 1


def test_timeout_does_not_block_independent_command(connection: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    queue = Transport(connection)
    stock = Warehouse(queue)
    stock.receive(BOOK, 2)
    with queue.transaction():
        for key in (FIRST, LATE):
            queue.enqueue('warehouse', key, ReserveStock(order_id=key, items={BOOK: 1}).model_dump_json())
    acknowledge = queue.acknowledge

    def lose_first_ack(recipient: str, source: str) -> None:
        if source == FIRST:
            raise TimeoutError('first ack')
        acknowledge(recipient, source)

    with monkeypatch.context() as patch:
        patch.setattr(queue, 'acknowledge', lose_first_ack)
        with pytest.raises(TimeoutError, match='first ack'):
            stock.process()
    assert [key for key, _ in queue.pending('warehouse')] == [FIRST]
    assert [key for key, _ in queue.pending('order')] == [LATE]
    assert stock.available(BOOK) == 1
    stock.process()
    assert stock.available(BOOK) == 0


async def test_consume_isolates_recipients_and_retries_only_timeouts(connection: Connection) -> None:
    queue = Transport(connection)
    with queue.transaction():
        queue.enqueue('reports', 'first', 'daily')
        queue.enqueue('reports', 'second', 'weekly')
        queue.enqueue('archive', 'first', 'copy')
    seen: list[tuple[str, str]] = []

    async def collect(source: str, payload: str) -> None:
        assert not connection.in_transaction
        seen.append((source, payload))
        if len(seen) == 1:
            raise TimeoutError('busy')

    with pytest.raises(TimeoutError, match='busy'):
        await queue.consume('reports', collect)
    assert queue.pending('reports') == [('first', 'daily')]
    await queue.consume('reports', collect)
    assert seen == [('first', 'daily'), ('second', 'weekly'), ('first', 'daily')]
    assert queue.pending('reports') == []
    assert queue.pending('archive') == [('first', 'copy')]
    assert queue.original('reports', 'first') == 'daily'


def test_consume_atomic_rolls_back_failed_effect_and_defers_new_messages(connection: Connection) -> None:
    queue = Transport(connection)
    with queue.transaction():
        queue.enqueue('jobs', 'first', 'daily')
        queue.enqueue('jobs', 'second', 'weekly')

    def process(source: str, payload: str) -> None:
        queue.enqueue('jobs', f'{source}-next', payload)
        if source == 'first':
            raise TimeoutError('busy')

    with pytest.raises(TimeoutError, match='busy'):
        queue.consume_atomic('jobs', process)
    assert queue.pending('jobs') == [('first', 'daily'), ('second-next', 'weekly')]
    assert queue.original('jobs', 'second') == 'weekly'


@pytest.mark.parametrize('amount', ['-1.00', '1.005'])
async def test_invalid_hold_amount_stays_pending(payment: Payment, amount: str) -> None:
    event = enqueue_pick(payment, amount)

    with pytest.raises(ValueError, match='USD'):
        await payment.process()

    assert payment.holds == []
    assert payment.transport.pending(ORDER_PICKED) == [(str(event.id), event.model_dump_json())]

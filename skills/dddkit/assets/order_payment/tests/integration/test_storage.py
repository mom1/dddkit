from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from sqlite3 import Connection, Cursor, IntegrityError, OperationalError, Row, connect
from typing import TYPE_CHECKING

import pytest
from dddkit.pydantic import DomainEvent
from typing_extensions import override

from alternatives.dataclasses import OrderConfirmed as DataclassConfirmed
from alternatives.draft.order.domain import (
    AlreadyConfirmed,
    EmptyOrder,
    Order as MainOrder,
    OrderConfirmed,
    OrderId,
    ProductId,
)
from alternatives.draft.order.infrastructure import (
    CommitUnknown,
    InMemoryOrderDAO,
    LineWrites,
    OrderChanges,
    OrderDAO,
    OrderParams,
    OrderRepository,
    SaveConflict,
    create_schema,
    fold,
    to_order,
)
from tests.factories import OrderFactory
from tests.orders import ConfirmOrderCall, E, Repository, S, SqliteOrders, add_book, change_book_quantity

if TYPE_CHECKING:
    from _typeshed import SupportsLenAndGetItem


def test_schema_creation_preserves_the_callers_transaction() -> None:
    with closing(connect(':memory:')) as connection:
        _ = connection.execute('CREATE TABLE drafts (id INTEGER)')
        _ = connection.execute('BEGIN')
        _ = connection.execute('INSERT INTO drafts VALUES (1)')

        with pytest.raises(RuntimeError, match='idle connection'):
            create_schema(connection)

        assert connection.in_transaction
        connection.rollback()
        assert connection.execute('SELECT id FROM drafts').fetchone() is None


def book_params(order_id: str, quantity: int = 1) -> dict[str, str | int | None]:
    return {'price': '12.00', 'quantity': quantity, 'product_id': 'book', 'order_id': order_id}


def draft_params(key: str) -> OrderParams:
    return {'modified_at': '2026-01-01T00:00:00+00:00', 'confirmed': False, 'order_id': key}


def test_dao_rolls_back_the_whole_plan_on_invalid_line(dao: OrderDAO, connection: Connection) -> None:
    line = book_params('order-1')
    with pytest.raises(IntegrityError, match='UNIQUE'):
        dao.create(draft_params('order-1'), LineWrites(additions=(line, line)))
    assert not connection.in_transaction
    assert dao.load('order-1') is None


def test_line_batch_cannot_delete_from_another_order(dao: OrderDAO) -> None:
    lines = LineWrites(removals=({'order_id': 'other', 'product_id': 'book'},))

    with pytest.raises(ValueError, match='Different order'):
        dao.create(draft_params('order-1'), lines)

    assert dao.load('order-1') is None


def test_dao_commits_each_write_before_returning(dao: OrderDAO, connection: Connection) -> None:
    params = draft_params('order-1')
    dao.create(params, LineWrites())
    assert not connection.in_transaction
    dao.delete({'order_id': 'order-1', 'expected_modified_at': params['modified_at']})
    assert not connection.in_transaction
    assert dao.load('order-1') is None


def test_load_returns_named_rows_without_changing_other_cursors(dao: OrderDAO, connection: Connection) -> None:
    line = book_params('draft', quantity=2)
    dao.create(draft_params('draft'), LineWrites(additions=(line,)))

    rows = dao.load('draft')

    assert rows is not None
    assert isinstance(rows[0], Row)
    assert rows[0]['order_id'] == 'draft'
    assert rows[0]['product_id'] == 'book'
    assert connection.execute('SELECT 1').fetchone() == (1,)


def test_draft_edits_remain_exclusive_when_the_clock_moves_back(dao: OrderDAO, connection: Connection) -> None:
    future = datetime(2099, 1, 1, tzinfo=timezone.utc)
    _ = connection.execute("INSERT INTO orders VALUES ('draft', 0, ?)", (future.isoformat(),))
    connection.commit()
    first = dao.load('draft')
    second = dao.load('draft')
    assert first is not None
    assert second is not None

    draft = to_order(first)
    add_book(draft)
    plan = fold(draft)
    assert plan.order is not None
    dao.save(plan.order, plan.lines)

    stamp = datetime.fromisoformat(plan.order['modified_at'])
    assert stamp > future
    stale = to_order(second)
    add_book(stale, product='second-book')
    stale.confirm()
    conflict = fold(stale)
    assert conflict.order is not None
    with pytest.raises(SaveConflict):
        dao.save(conflict.order, conflict.lines)
    saved = dao.load('draft')
    assert saved is not None
    restored = to_order(saved)
    assert restored.modified_at == stamp
    assert not restored.confirmed


def test_delete_cascades_after_reopening_database(tmp_path: Path) -> None:
    path = tmp_path / 'orders.db'
    with closing(connect(path)) as first:
        create_schema(first)
        line = book_params('order-1')
        params = draft_params('order-1')
        OrderDAO(first).create(params, LineWrites(additions=(line,)))
    with closing(connect(path)) as second:
        _ = second.execute('PRAGMA foreign_keys = OFF')
        assert second.execute('SELECT COUNT(*) FROM order_lines').fetchone() == (1,)
        OrderDAO(second).delete({'order_id': 'order-1', 'expected_modified_at': params['modified_at']})
        assert second.execute('SELECT COUNT(*) FROM order_lines').fetchone() == (0,)


def test_dao_refuses_connection_when_foreign_keys_cannot_be_enabled(connection: Connection) -> None:
    _ = connection.execute('PRAGMA foreign_keys = OFF')
    _ = connection.execute('BEGIN')
    with pytest.raises(RuntimeError, match='foreign keys'):
        _ = OrderDAO(connection)
    assert connection.in_transaction


def test_fractional_quantity_cannot_be_restored(
    sqlite_orders: SqliteOrders[S, E], connection: Connection, saved_draft: S
) -> None:
    _ = connection.execute('UPDATE order_lines SET quantity = 1.5 WHERE order_id = ?', (saved_draft.order_id,))
    with pytest.raises(ValueError, match=r'int_type|Quantity must be a positive integer'):
        _ = sqlite_orders.get(saved_draft.order_id)


def test_invalid_snapshot_is_not_a_confirmation_refusal(
    sqlite_orders: SqliteOrders[S, E], order: S, connection: Connection
) -> None:
    key = order.order_id
    sqlite_orders.save(order)
    draft = sqlite_orders.get(key)
    assert draft is not None
    with pytest.raises(EmptyOrder):
        draft.confirm()

    _ = connection.execute('UPDATE orders SET confirmed = 1 WHERE order_id = ?', (key,))
    connection.commit()
    with pytest.raises(ValueError, match='Confirmed order must contain a line'):
        _ = sqlite_orders.get(key)


def test_confirmation_is_published_once_after_save(
    repository: Repository[S, E], pending_confirmation: S, received: list[E]
) -> None:
    repository.save(pending_confirmation)
    repository.save(pending_confirmation)

    (fact,) = received
    assert isinstance(fact, OrderConfirmed | DataclassConfirmed)
    assert fact.order_id == pending_confirmation.order_id
    assert repository.get(fact.order_id) == pending_confirmation


def test_cancelled_line_edit_does_not_advance_the_stamp(repository: Repository[S, E], order: S) -> None:
    repository.save(order)
    stamp = order.modified_at
    add_book(order)
    order.remove_line(ProductId('book'))

    repository.save(order)

    assert order.modified_at == stamp
    assert not order.get_events()
    assert repository.get(order.order_id) == order


def test_only_recorded_line_edits_are_saved(repository: Repository[S, E], order: S) -> None:
    add_book(order)
    repository.save(order)
    order.lines[ProductId('book')].unit_price = Decimal(1)
    change_book_quantity(order, 3)

    repository.save(order)

    saved = repository.get(order.order_id)
    assert saved is not None
    assert saved.lines[ProductId('book')].unit_price == Decimal('62.75')
    assert saved.lines[ProductId('book')].quantity.value == 3


def test_stale_confirmation_neither_overwrites_nor_publishes(
    repository: Repository[S, E], order: S, received: list[E]
) -> None:
    add_book(order)
    repository.save(order)
    stale = repository.get(order.order_id)
    assert stale is not None
    change_book_quantity(order, 3)
    repository.save(order)
    stale.confirm()

    with pytest.raises(SaveConflict):
        repository.save(stale)

    assert not received
    assert repository.get(order.order_id) == order


def test_memory_rejects_duplicate_creation_without_replacing_the_order() -> None:
    dao = InMemoryOrderDAO()
    draft = draft_params('draft')
    dao.create(draft, LineWrites())
    before = dao.load('draft')

    with pytest.raises(SaveConflict):
        dao.create(draft, LineWrites(additions=(book_params('draft'),)))

    assert dao.load('draft') == before


def test_memory_refuses_edits_to_a_confirmed_snapshot() -> None:
    dao = InMemoryOrderDAO()
    params = draft_params('draft')
    params['confirmed'] = True
    dao.create(params, LineWrites(additions=(book_params('draft'),)))
    params['expected_modified_at'] = params['modified_at']
    params['confirmed'] = False

    with pytest.raises(SaveConflict):
        dao.save(params, LineWrites())

    saved = dao.load('draft')
    assert saved is not None
    assert saved['confirmed']


@pytest.mark.parametrize(
    'invalid',
    [
        pytest.param(LineWrites(additions=(book_params('draft'),)), id='duplicate'),
        pytest.param(
            LineWrites(updates=({'order_id': 'draft', 'product_id': 'missing', 'quantity': 1},)), id='missing'
        ),
        pytest.param(LineWrites(removals=({'order_id': 'draft', 'product_id': 'missing'},)), id='missing-delete'),
    ],
)
def test_memory_discards_partial_batch_on_conflict(invalid: LineWrites) -> None:
    dao = InMemoryOrderDAO()
    params = draft_params('draft')
    dao.create(params, LineWrites(additions=(book_params('draft'),)))
    before = dao.load('draft')
    params['expected_modified_at'] = params['modified_at']
    params['modified_at'] = '2026-01-02T00:00:00+00:00'
    extra = book_params('draft')
    extra['product_id'] = 'extra'
    batch = invalid._replace(additions=(extra, *invalid.additions))

    with pytest.raises(SaveConflict):
        dao.save(params, batch)

    assert dao.load('draft') == before


def test_removing_a_stored_line_preserves_the_other_product(repository: Repository[S, E], order: S) -> None:
    add_book(order)
    add_book(order, product='second-book')
    repository.save(order)
    order.remove_line(ProductId('book'))

    repository.save(order)

    assert repository.get(order.order_id) == order


def test_payment_failure_leaves_the_confirmed_order_readable(
    repository: Repository[S, E], pending_confirmation: S
) -> None:
    def fail_delivery(_event: E) -> None:
        assert pending_confirmation.modified_at is not None
        assert repository.get(pending_confirmation.order_id) == pending_confirmation
        raise RuntimeError('payment unavailable')

    failing = replace(repository, publish=fail_delivery)
    with pytest.raises(RuntimeError, match='payment unavailable'):
        failing.save(pending_confirmation)

    assert repository.get(pending_confirmation.order_id) == pending_confirmation
    assert not pending_confirmation.get_events()


def test_replacing_a_stored_line_changes_its_price(repository: Repository[S, E], order: S) -> None:
    add_book(order)
    repository.save(order)
    order.remove_line(ProductId('book'))
    add_book(order, price=Decimal('7.50'))

    repository.save(order)

    assert repository.get(order.order_id) == order


def test_unsaved_lines_stay_private(repository: Repository[S, E], order: S) -> None:
    assert repository.get(order.order_id) is None
    repository.save(order)

    add_book(order)

    draft = repository.get(order.order_id)
    assert draft is not None
    assert not draft.lines


def test_loaded_order_is_a_detached_snapshot(repository: Repository[S, E], order: S) -> None:
    repository.save(order)
    add_book(order)
    repository.save(order)

    loaded = repository.get(order.order_id)

    assert loaded is not None
    assert loaded == order
    assert loaded is not order
    assert not loaded.get_events()
    loaded.lines.clear()
    assert repository.get(order.order_id) == order


def test_only_saving_advances_modified_at(repository: Repository[S, E], order: S) -> None:
    initial = order.modified_at
    assert initial is None
    repository.save(order)
    created = order.modified_at
    assert created is not None
    assert created.tzinfo == timezone.utc

    add_book(order)
    assert order.modified_at == created
    repository.save(order)

    assert order.modified_at is not None
    assert order.modified_at > created
    assert repository.get(order.order_id) == order


def test_same_quantity_does_not_write(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S, connection: Connection
) -> None:
    stamp = saved_draft.modified_at
    writes = connection.total_changes
    change_book_quantity(saved_draft, 2)
    assert not saved_draft.get_events()

    sqlite_orders.save(saved_draft)

    assert connection.total_changes == writes
    assert saved_draft.modified_at == stamp
    assert not received


def test_quantity_change_updates_only_the_selected_line(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S, connection: Connection
) -> None:
    add_book(saved_draft, product='second-book')
    sqlite_orders.save(saved_draft)
    stamp = saved_draft.modified_at
    change_book_quantity(saved_draft, 3)

    sqlite_orders.save(saved_draft)

    saved = sqlite_orders.get(saved_draft.order_id)
    assert saved is not None
    assert saved.modified_at == saved_draft.modified_at
    assert stamp is not None
    assert saved.modified_at is not None
    assert saved.modified_at > stamp
    assert saved.lines[ProductId('book')].quantity.value == 3
    assert saved.lines[ProductId('second-book')].quantity.value == 2
    assert not saved_draft.get_events()

    writes = connection.total_changes
    change_book_quantity(saved, 3)
    assert not saved.get_events()
    sqlite_orders.save(saved)
    assert connection.total_changes == writes
    assert saved.modified_at == saved_draft.modified_at
    assert not received


def test_add_edit_and_confirm_in_one_save(sqlite_orders: SqliteOrders[S, E], order: S, received: list[E]) -> None:
    add_book(order)
    change_book_quantity(order, 3)
    change_book_quantity(order, 1)
    order.confirm()

    sqlite_orders.save(order)

    saved = sqlite_orders.get(order.order_id)
    assert saved is not None
    assert saved.confirmed
    assert saved.lines[ProductId('book')].quantity.value == 1
    (fact,) = received
    assert isinstance(fact, OrderConfirmed | DataclassConfirmed)
    assert fact.amount == Decimal('62.75')


def test_new_line_is_inserted_once_with_final_quantity(
    sqlite_orders: SqliteOrders[S, E], order: S, connection: Connection
) -> None:
    add_book(order)
    change_book_quantity(order, 3)
    writes = connection.total_changes

    sqlite_orders.save(order)

    assert connection.total_changes - writes == 2  # One order and one line.
    assert sqlite_orders.get(order.order_id) == order


def test_removing_a_pending_addition_leaves_the_stored_draft_untouched(
    sqlite_orders: SqliteOrders[S, E], saved_draft: S, connection: Connection
) -> None:
    stamp = saved_draft.modified_at
    writes = connection.total_changes
    add_book(saved_draft, product='second-book')
    saved_draft.remove_line(ProductId('second-book'))

    sqlite_orders.save(saved_draft)

    assert connection.total_changes == writes
    assert saved_draft.modified_at == stamp
    assert not saved_draft.get_events()
    assert sqlite_orders.get(saved_draft.order_id) == saved_draft


def test_removal_supersedes_a_pending_quantity_change(
    sqlite_orders: SqliteOrders[S, E], saved_draft: S, connection: Connection
) -> None:
    change_book_quantity(saved_draft, 3)
    saved_draft.remove_line(ProductId('book'))
    writes = connection.total_changes

    sqlite_orders.save(saved_draft)

    assert connection.total_changes - writes == 2  # Advance the stamp and delete the line.
    assert sqlite_orders.get(saved_draft.order_id) == saved_draft
    assert not saved_draft.lines


def test_readding_a_stored_product_replaces_the_line_once(
    sqlite_orders: SqliteOrders[S, E], saved_draft: S, connection: Connection
) -> None:
    saved_draft.remove_line(ProductId('book'))
    add_book(saved_draft, price=Decimal('7.50'))
    change_book_quantity(saved_draft, 4)
    writes = connection.total_changes

    sqlite_orders.save(saved_draft)

    assert connection.total_changes - writes == 2
    assert sqlite_orders.get(saved_draft.order_id) == saved_draft


def test_partial_delete_batch_rolls_back_the_other_line_and_stamp(
    sqlite_orders: SqliteOrders[S, E], saved_draft: S, connection: Connection
) -> None:
    add_book(saved_draft, product='second-book')
    sqlite_orders.save(saved_draft)
    _ = connection.execute("DELETE FROM order_lines WHERE product_id = 'second-book'")
    connection.commit()
    before = sqlite_orders.get(saved_draft.order_id)
    saved_draft.remove_line(ProductId('book'))
    saved_draft.remove_line(ProductId('second-book'))

    with pytest.raises(SaveConflict):
        sqlite_orders.save(saved_draft)

    assert before is not None
    assert sqlite_orders.get(saved_draft.order_id) == before
    assert saved_draft.modified_at == before.modified_at


def test_missing_stored_line_rolls_back_quantity_change(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S, connection: Connection
) -> None:
    _ = connection.execute('DELETE FROM order_lines WHERE order_id = ?', (saved_draft.order_id,))
    connection.commit()
    stamp = saved_draft.modified_at
    change_book_quantity(saved_draft, 3)

    with pytest.raises(SaveConflict):
        sqlite_orders.save(saved_draft)

    saved = sqlite_orders.get(saved_draft.order_id)
    assert saved is not None
    assert saved.modified_at == saved_draft.modified_at == stamp
    assert not saved_draft.get_events()
    assert not received


def test_save_without_changes_cannot_overwrite_a_newer_snapshot(repository: Repository[S, E], order: S) -> None:
    repository.save(order)
    stale = repository.get(order.order_id)
    assert stale is not None
    add_book(order)
    repository.save(order)

    repository.save(stale)

    assert repository.get(order.order_id) == order


def test_resaving_confirmation_is_a_no_op(repository: Repository[S, E], saved_confirmation: S) -> None:
    stamp = saved_confirmation.modified_at
    repository.save(saved_confirmation)

    assert saved_confirmation.modified_at == stamp
    assert repository.get(saved_confirmation.order_id) == saved_confirmation
    assert not saved_confirmation.get_events()


def test_resave_skips_sql_and_publication(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S, connection: Connection
) -> None:
    saved_draft.confirm()
    sqlite_orders.save(saved_draft)
    stamp = saved_draft.modified_at
    writes = connection.total_changes
    (notification,) = received

    sqlite_orders.save(saved_draft)

    assert saved_draft.modified_at == stamp
    assert connection.total_changes == writes
    assert received == [notification]


def test_delete_before_first_save_cancels_pending_creation(
    repository: Repository[S, E], pending_confirmation: S
) -> None:
    repository.delete(pending_confirmation)
    repository.save(pending_confirmation)

    assert not pending_confirmation.get_events()
    assert pending_confirmation.modified_at is None
    assert repository.get(pending_confirmation.order_id) is None


def test_cancelled_creation_never_writes_or_notifies_payment(
    sqlite_orders: SqliteOrders[S, E], pending_confirmation: S, connection: Connection, received: list[E]
) -> None:
    writes = connection.total_changes

    sqlite_orders.delete(pending_confirmation)
    sqlite_orders.save(pending_confirmation)

    assert connection.total_changes == writes
    assert received == []


def test_delete_removes_confirmed_order(repository: Repository[S, E], saved_confirmation: S) -> None:
    repository.delete(saved_confirmation)

    assert repository.get(saved_confirmation.order_id) is None


@contextmanager
def reject_confirmation_update(connection: Connection, action: str) -> Generator[None, None, None]:
    _ = connection.execute(
        f"CREATE TRIGGER reject_confirmation BEFORE UPDATE ON orders BEGIN SELECT RAISE({action}, 'no'); END"
    )
    try:
        yield
    finally:
        _ = connection.execute('DROP TRIGGER reject_confirmation')


@pytest.mark.parametrize('action', ['ABORT', 'ROLLBACK'])
def test_rollback_allows_restarting_confirmation_with_the_latest_draft(
    sqlite_orders: SqliteOrders[S, E],
    confirm_order: ConfirmOrderCall,
    received: list[E],
    saved_draft: S,
    connection: Connection,
    *,
    action: str,
) -> None:
    with reject_confirmation_update(connection, action), pytest.raises(IntegrityError, match='no'):
        _ = confirm_order(order_id=saved_draft.order_id)
    assert not connection.in_transaction
    assert sqlite_orders.get(saved_draft.order_id) == saved_draft
    assert not received

    change_book_quantity(saved_draft, 1)
    sqlite_orders.save(saved_draft)

    confirmed = confirm_order(order_id=saved_draft.order_id)

    assert confirmed.confirmed
    assert confirmed == sqlite_orders.get(saved_draft.order_id)
    assert not confirmed.get_events()
    (fact,) = received
    assert isinstance(fact, OrderConfirmed | DataclassConfirmed)
    assert fact.amount == Decimal('62.75')


def assert_stale_save_rejected(sqlite_orders: SqliteOrders[S, E], stale: S, winner: S) -> None:
    original_stamp = stale.modified_at
    with pytest.raises(SaveConflict):
        sqlite_orders.save(stale)

    assert not stale.get_events()
    assert stale.modified_at == original_stamp
    assert sqlite_orders.get(winner.order_id) == winner


def test_confirmation_blocks_stale_line_edit(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S, second_draft: S
) -> None:
    saved_draft.confirm()
    add_book(second_draft, product='second-book')
    sqlite_orders.save(saved_draft)

    assert_stale_save_rejected(sqlite_orders, stale=second_draft, winner=saved_draft)
    assert len(received) == 1


def test_line_edit_blocks_stale_confirmation(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S, second_draft: S
) -> None:
    saved_draft.confirm()
    add_book(second_draft, product='second-book')
    sqlite_orders.save(second_draft)

    assert_stale_save_rejected(sqlite_orders, stale=saved_draft, winner=second_draft)
    assert not received


def test_stale_delete_preserves_new_lines(repository: Repository[S, E], order: S) -> None:
    repository.save(order)
    stale = repository.get(order.order_id)
    assert stale is not None
    add_book(order)
    repository.save(order)
    with pytest.raises(SaveConflict):
        repository.delete(stale)
    assert repository.get(order.order_id) == order


def test_publish_all_planned_events_in_order_after_commit(dao: OrderDAO, connection: Connection) -> None:
    order = OrderFactory.confirmed(OrderId('order-1'), pending=True)
    received: list[DomainEvent] = []
    created = DomainEvent()

    def with_creation_notice(aggregate: MainOrder) -> OrderChanges[DomainEvent]:
        plan = fold(aggregate)
        return plan._replace(domain_events=(created, *plan.domain_events))

    def publish(event: DomainEvent) -> None:
        assert not connection.in_transaction
        assert order.modified_at is not None
        received.append(event)

    orders = OrderRepository(dao, to_order, with_creation_notice, publish)
    orders.save(order)

    first, second = received
    assert first is created
    assert isinstance(second, OrderConfirmed)
    assert second.order_id == order.order_id


def test_message_only_plan_does_not_write(dao: OrderDAO, connection: Connection) -> None:
    notice = DomainEvent()
    received: list[DomainEvent] = []

    def notification(aggregate: MainOrder) -> OrderChanges[DomainEvent]:
        return fold(aggregate)._replace(domain_events=(notice,))

    def publish(event: DomainEvent) -> None:
        received.append(event)

    order = OrderFactory.confirmed(OrderId('order-1'), pending=False)
    orders = OrderRepository(dao, to_order, notification, publish)
    writes = connection.total_changes
    orders.save(order)

    assert received == [notice]
    assert connection.total_changes == writes
    assert order.modified_at is None


def test_confirmation_is_saved_without_notification(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S
) -> None:
    def without_notification(order: S) -> OrderChanges[E]:
        return sqlite_orders.fold(order)._replace(domain_events=())

    orders = replace(sqlite_orders, fold=without_notification)
    stamp = saved_draft.modified_at
    saved_draft.confirm()

    orders.save(saved_draft)

    saved = orders.get(saved_draft.order_id)
    assert saved is not None
    assert saved.confirmed
    assert saved.modified_at == saved_draft.modified_at
    assert stamp is not None
    assert saved.modified_at is not None
    assert saved.modified_at > stamp
    assert saved.lines == saved_draft.lines
    assert not saved_draft.get_events()
    assert not received


def test_one_confirmation_wins(
    sqlite_orders: SqliteOrders[S, E], received: list[E], saved_draft: S, second_draft: S
) -> None:
    saved_draft.confirm()
    second_draft.confirm()
    sqlite_orders.save(saved_draft)

    with pytest.raises(SaveConflict):
        sqlite_orders.save(second_draft)

    assert len(received) == 1
    assert not second_draft.get_events()
    assert sqlite_orders.get(saved_draft.order_id) == saved_draft


def test_subscriber_failure_does_not_repeat_the_command(
    sqlite_orders: SqliteOrders[S, E],
    confirm_order: ConfirmOrderCall,
    saved_draft: S,
    fail_first_delivery: list[E],
    connection: Connection,
) -> None:
    with pytest.raises(RuntimeError, match='delivery failed'):
        _ = confirm_order(order_id=saved_draft.order_id)

    saved = sqlite_orders.get(saved_draft.order_id)
    assert saved is not None
    assert saved.confirmed
    assert not saved.get_events()
    writes = connection.total_changes
    (fact,) = fail_first_delivery

    sqlite_orders.publish(fact)

    assert [event.id for event in fail_first_delivery] == [fact.id, fact.id]
    assert connection.total_changes == writes


def test_confirmation_returns_saved_order_and_rejects_repetition(
    sqlite_orders: SqliteOrders[S, E], confirm_order: ConfirmOrderCall, received: list[E], saved_draft: S
) -> None:
    result = confirm_order(order_id=saved_draft.order_id)

    assert type(result) is type(saved_draft)
    assert result.confirmed
    assert result == sqlite_orders.get(saved_draft.order_id)
    assert not result.get_events()

    with pytest.raises(AlreadyConfirmed):
        _ = confirm_order(order_id=saved_draft.order_id)
    assert len(received) == 1


class LostReply(Connection):
    attempts: int = 0

    @override
    def execute(self, sql: str, parameters: SupportsLenAndGetItem[object] | Mapping[str, object] = (), /) -> Cursor:
        cursor = super().execute(sql, parameters)
        if sql == 'COMMIT':
            self.attempts += 1
            raise OperationalError('commit response lost')
        return cursor


def read_committed_order(path: Path, orders: SqliteOrders[S, E], order_id: OrderId) -> S:
    with closing(connect(path)) as fresh:
        saved = replace(orders, dao=OrderDAO(fresh)).get(order_id)
    assert saved is not None
    return saved


def test_unacknowledged_commit_is_not_replayed(
    sqlite_orders: SqliteOrders[S, E], received: list[E], pending_confirmation: S, tmp_path: Path
) -> None:
    path = tmp_path / 'orders.db'
    assert pending_confirmation.modified_at is None
    with closing(connect(path, factory=LostReply)) as writer:
        create_schema(writer)
        orders = replace(sqlite_orders, dao=OrderDAO(writer))

        with pytest.raises(CommitUnknown):
            orders.save(pending_confirmation)
        assert writer.attempts == 1

    assert pending_confirmation.modified_at is None
    assert not pending_confirmation.get_events()
    assert not received
    saved = read_committed_order(path, sqlite_orders, pending_confirmation.order_id)
    assert saved.confirmed
    assert saved.modified_at is not None
    assert saved.lines == pending_confirmation.lines


@contextmanager
def block_commit(path: Path) -> Generator[None, None, None]:
    # In rollback journal mode this read lock permits writes but prevents COMMIT.
    with closing(connect(path)) as reader:
        _ = reader.execute('BEGIN')
        assert reader.execute('SELECT confirmed FROM orders').fetchall() == [(0,)]
        yield


def test_blocked_commit_leaves_the_original_draft(
    sqlite_orders: SqliteOrders[S, E], order: S, received: list[E], tmp_path: Path
) -> None:
    path = tmp_path / 'orders.db'
    add_book(order)
    with closing(connect(path, timeout=0)) as writer:
        assert writer.execute('PRAGMA journal_mode = DELETE').fetchone() == ('delete',)
        create_schema(writer)
        orders = replace(sqlite_orders, dao=OrderDAO(writer))
        orders.save(order)
        stamp = order.modified_at
        order.confirm()

        with block_commit(path), pytest.raises(CommitUnknown):
            orders.save(order)
        assert writer.in_transaction

    assert order.modified_at == stamp
    assert not order.get_events()
    assert not received
    saved = read_committed_order(path, sqlite_orders, order.order_id)
    assert not saved.confirmed
    assert saved.modified_at == stamp
    assert saved.lines == order.lines


@pytest.fixture
def outer_transaction(connection: Connection) -> Connection:
    _ = connection.execute("INSERT INTO orders VALUES ('pending', 0, ?)", (datetime.now(timezone.utc).isoformat(),))
    return connection


def test_save_leaves_the_outer_transaction_to_the_caller(
    sqlite_orders: SqliteOrders[S, E], order: S, outer_transaction: Connection
) -> None:
    with pytest.raises(RuntimeError, match='DAO owns its transaction'):
        sqlite_orders.save(order)

    assert outer_transaction.in_transaction
    outer_transaction.rollback()
    assert sqlite_orders.dao.load('pending') is None
    assert not order.get_events()


def test_delete_leaves_the_outer_transaction_to_the_caller(
    sqlite_orders: SqliteOrders[S, E], saved_draft: S, outer_transaction: Connection
) -> None:
    change_book_quantity(saved_draft, 3)
    with pytest.raises(RuntimeError, match='DAO owns its transaction'):
        sqlite_orders.delete(saved_draft)

    assert outer_transaction.in_transaction
    outer_transaction.rollback()
    assert sqlite_orders.dao.load('pending') is None
    assert saved_draft.get_events()

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from copy import deepcopy
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from sqlite3 import Connection, IntegrityError, connect
from types import ModuleType
from typing import Any, NamedTuple, cast, get_type_hints

import pytest
from pytest_mock import MockerFixture

import dddkit

SKILL_PATH = Path(__file__).resolve().parents[1] / 'skills' / 'dddkit'
STORAGE = 'alternatives.draft.order.infrastructure'
PRICE = Decimal('62.75')


@pytest.fixture(autouse=True)
def import_example_copy(order_payment_project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, 'path', [str(order_payment_project), *sys.path])


class ModelVariant(NamedTuple):
    domain: str
    persistence: str
    family: str
    application: str
    story: str


def variant_id(model: ModelVariant) -> str:
    return model.domain


@pytest.fixture(
    params=[
        ModelVariant(
            'alternatives.draft.order.domain.order',
            f'{STORAGE}.persistence.order',
            'pydantic',
            'alternatives.draft.order.application',
            'ConfirmOrder',
        ),
        ModelVariant(
            'alternatives.dataclasses',
            'alternatives.dataclasses',
            'dataclasses',
            'alternatives.shared_confirmation',
            'SharedConfirmation',
        ),
    ],
    ids=variant_id,
)
def variant(request: pytest.FixtureRequest) -> ModelVariant:
    return cast('ModelVariant', request.param)


@pytest.fixture
def example(variant: ModelVariant) -> ModuleType:
    return import_module(f'{variant.domain}.aggregate')


@pytest.fixture
def changes(variant: ModelVariant) -> ModuleType:
    return import_module(f'{variant.persistence}.changes_handler')


@pytest.fixture
def broker(variant: ModelVariant) -> Any:
    return import_module(f'dddkit.{variant.family}').EventBroker(parallel=False)


@pytest.fixture
def received(changes: ModuleType, broker: Any) -> list[Any]:
    facts: list[Any] = []
    broker.instance(changes.OrderConfirmed)(facts.append)
    return facts


@pytest.fixture
def storage() -> ModuleType:
    return import_module(STORAGE)


@pytest.fixture
def connection(storage: ModuleType) -> Iterator[Connection]:
    with closing(connect(':memory:')) as db:
        storage.create_schema(db)
        yield db


@pytest.fixture
def repository_factory(
    variant: ModelVariant, storage: ModuleType, changes: ModuleType, broker: Any, received: list[Any]
) -> Callable[[object], Any]:
    mapper = import_module(f'{variant.persistence}.mappers')

    def repository(dao: object) -> Any:
        return storage.OrderRepository(dao, mapper.to_order, changes.fold, broker.publish)

    return repository


@pytest.fixture
def sql_orders(connection: Connection, storage: ModuleType, repository_factory: Callable[[object], Any]) -> Any:
    return repository_factory(storage.OrderDAO(connection))


@pytest.fixture
def orders(storage: ModuleType, repository_factory: Callable[[object], Any]) -> Any:
    return repository_factory(storage.InMemoryOrderDAO())


@pytest.fixture
def confirmation_story(variant: ModelVariant, orders: Any) -> Any:
    story = getattr(import_module(variant.application), variant.story)
    return story(orders=orders)


@pytest.fixture
def saved_book_order(example: ModuleType, orders: Any) -> Any:
    order = example.Order.new(example.OrderId('order-1'))
    order.add_line(example.ProductId('book'), example.Quantity(value=2), PRICE)
    orders.save(order)
    return order


def test_integration_references_are_bundled_and_linked() -> None:
    entry = (SKILL_PATH / 'SKILL.md').read_text(encoding='utf-8')
    linked = set(re.findall(r'\]\((references/[^)#]+)(?:#[^)]*)?\)', entry))
    bundled = {
        path.relative_to(SKILL_PATH).as_posix() for path in (SKILL_PATH / 'references').glob('*.md') if path.is_file()
    }
    assert linked
    assert linked == bundled


def test_example_imports_the_checkout() -> None:
    assert Path(dddkit.__file__).resolve().parent == SKILL_PATH.parents[1] / 'src' / 'dddkit'


def test_example_is_imported_outside_the_skill_bundle(example: ModuleType, order_payment_project: Path) -> None:
    assert example.__file__ is not None
    assert Path(example.__file__).resolve().is_relative_to(order_payment_project.resolve())


def test_order_context_exports_only_the_public_fact() -> None:
    context = import_module('alternatives.draft.order')
    domain = import_module('alternatives.draft.order.domain')
    assert context.__all__ == ('OrderConfirmed',)
    assert context.OrderConfirmed is domain.OrderConfirmed
    assert get_type_hints(context.OrderConfirmed)['order_id'] is domain.OrderId
    assert not hasattr(context, 'Order')
    assert not hasattr(context, 'OrderNotFound')


def test_quantity_is_immutable(example: ModuleType) -> None:
    quantity = example.Quantity(value=2)

    with pytest.raises((AttributeError, ValueError)):
        quantity.value = 3

    assert quantity.value == 2


def test_story_persists_confirmation(
    example: ModuleType, saved_book_order: Any, confirmation_story: Any, orders: Any, received: list[Any]
) -> None:
    state = confirmation_story.State(order_id=saved_book_order.order_id)

    _ = confirmation_story(state)

    saved = orders.get(saved_book_order.order_id)
    assert saved is not None
    assert saved.confirmed
    assert saved.lines[example.ProductId('book')].quantity == example.Quantity(value=2)
    assert not saved.get_events()
    assert not state.order.get_events()
    assert not saved_book_order.confirmed
    (fact,) = received
    assert fact.order_id == saved_book_order.order_id


def test_missing_order_stops_story_without_populating_state(
    example: ModuleType, mocker: MockerFixture, confirmation_story: Any, storage: ModuleType
) -> None:
    save = mocker.spy(storage.OrderRepository, 'save')
    state = confirmation_story.State(order_id=example.OrderId('missing-order'))

    with pytest.raises(import_module('alternatives.draft.order.domain').OrderNotFound, match='Order not found'):
        _ = confirmation_story(state)

    assert not hasattr(state, 'order')
    save.assert_not_called()


def test_repository_snapshots_do_not_share_mutable_lines(
    example: ModuleType, saved_book_order: Any, orders: Any
) -> None:
    loaded = orders.get(saved_book_order.order_id)
    assert loaded is not None

    saved_book_order.lines[example.ProductId('book')].quantity = example.Quantity(value=3)
    loaded.lines[example.ProductId('book')].quantity = example.Quantity(value=4)

    saved = orders.get(saved_book_order.order_id)
    assert saved is not None
    assert saved.lines[example.ProductId('book')].quantity == example.Quantity(value=2)


def test_deleting_an_order_preserves_other_orders(example: ModuleType, orders: Any) -> None:
    order = example.Order.new(example.OrderId('order-1'))
    another_order = example.Order.new(example.OrderId('order-2'))
    orders.save(order)
    orders.save(another_order)

    orders.delete(order)

    assert orders.get(order.order_id) is None
    assert orders.get(another_order.order_id) == another_order


def test_changes_handler_only_acknowledges_the_working_copy(example: ModuleType, changes: ModuleType) -> None:
    order = example.Order.new(example.OrderId('order-1'))
    pending = tuple(order.get_events())
    working_copy = deepcopy(order)

    with changes.OrderChangesHandler() as handler:
        handler(working_copy)

    assert not working_copy.get_events()
    assert tuple(order.get_events()) == pending


def test_changes_handler_reuse_preserves_previous_result(example: ModuleType, changes: ModuleType) -> None:
    order = example.Order.new(example.OrderId('order-1'))
    handler = changes.OrderChangesHandler()

    with handler:
        first_result = handler(order)
    with handler:
        second_result = handler(order)

    assert first_result.create_order
    assert first_result.order['order_id'] == order.order_id
    assert not first_result.order['confirmed']
    assert first_result.lines == changes.LineWrites()
    assert first_result.domain_events == ()
    assert second_result == changes.OrderChanges(False, changes.LineWrites(), None, ())


@pytest.mark.parametrize('order_id', ['order-1', "quote'; DROP TABLE orders; --"])
def test_sql_repository_round_trip(example: ModuleType, sql_orders: Any, order_id: str) -> None:
    order = example.Order.new(example.OrderId(order_id))
    product_id = example.ProductId('book')
    order.add_line(product_id, example.Quantity(value=2), PRICE)
    order.confirm()

    sql_orders.save(order)
    saved = sql_orders.get(order.order_id)

    assert saved == order
    assert not saved.get_events()
    assert not order.get_events()
    assert saved is not order


def test_sql_repository_applies_changes_to_an_existing_order(example: ModuleType, sql_orders: Any) -> None:
    order = example.Order.new(example.OrderId('order-1'))
    sql_orders.save(order)
    order.add_line(example.ProductId('book'), example.Quantity(value=2), PRICE)
    order.confirm()

    sql_orders.save(order)
    sql_orders.save(order)

    assert sql_orders.get(order.order_id) == order
    assert not order.get_events()


def test_sql_repository_rolls_back_partial_writes_before_restarting_creation(
    example: ModuleType, connection: Connection, sql_orders: Any
) -> None:
    order = example.Order.new(example.OrderId('order-1'))
    order.add_line(example.ProductId('book'), example.Quantity(value=2), PRICE)
    connection.execute(
        "CREATE TRIGGER reject_line BEFORE INSERT ON order_lines BEGIN SELECT RAISE(ABORT, 'line rejected'); END"
    )

    with pytest.raises(IntegrityError, match='line rejected'):
        sql_orders.save(order)

    assert sql_orders.get(order.order_id) is None
    assert not order.get_events()
    assert not connection.in_transaction

    connection.execute('DROP TRIGGER reject_line')
    retry = example.Order.new(order.order_id)
    retry.add_line(example.ProductId('book'), example.Quantity(value=2), PRICE)
    sql_orders.save(retry)

    assert sql_orders.get(order.order_id) == retry
    assert not retry.get_events()


def test_sql_repository_rejects_a_missing_order_update(example: ModuleType, sql_orders: Any) -> None:
    order = example.Order.new(example.OrderId('missing-order'))
    order.add_line(example.ProductId('book'), example.Quantity(value=2), PRICE)
    order.clear_events()
    order.confirm()

    with pytest.raises(import_module('alternatives.draft.order.infrastructure').SaveConflict, match='missing-order'):
        sql_orders.save(order)

    assert sql_orders.get(order.order_id) is None
    assert not order.get_events()


def test_sql_repository_deletes_children_without_deleting_other_orders(
    example: ModuleType, connection: Connection, sql_orders: Any
) -> None:
    order = example.Order.new(example.OrderId('order-1'))
    other = example.Order.new(example.OrderId('order-2'))
    order.add_line(example.ProductId('book'), example.Quantity(value=2), PRICE)
    sql_orders.save(order)
    sql_orders.save(other)

    sql_orders.delete(order)

    assert sql_orders.get(order.order_id) is None
    assert sql_orders.get(other.order_id) == other
    assert connection.execute('SELECT COUNT(*) FROM order_lines').fetchone() == (0,)


def test_delete_before_first_save_skips_sql(example: ModuleType, connection: Connection, sql_orders: Any) -> None:
    order = example.Order.new(example.OrderId('order-1'))
    writes = connection.total_changes

    sql_orders.delete(order)
    sql_orders.save(order)

    assert connection.total_changes == writes
    assert sql_orders.get(order.order_id) is None


def test_domain_event_preserves_order_id_type(example: ModuleType, changes: ModuleType) -> None:
    assert get_type_hints(changes.OrderConfirmed)['order_id'] is example.OrderId


def test_domain_event_is_immutable(example: ModuleType, changes: ModuleType) -> None:
    event = changes.OrderConfirmed(order_id=example.OrderId('order-1'), amount=PRICE, currency=example.Currency.USD)
    with pytest.raises((AttributeError, ValueError)):
        event.order_id = 'another-order'
    assert event.order_id == 'order-1'


@pytest.fixture
def draft(example: ModuleType, sql_orders: Any) -> Any:
    order = example.Order.new(example.OrderId('order-1'))
    order.add_line(example.ProductId('book'), example.Quantity(value=2), PRICE)
    sql_orders.save(order)
    return order


def test_outward_event_reaches_both_subscribers_after_commit(
    *, draft: Any, connection: Connection, sql_orders: Any, changes: ModuleType, broker: Any, received: list[Any]
) -> None:
    observed: list[Any] = []
    original_stamp = draft.modified_at

    def inspect_saved_order(event: Any) -> None:
        assert not connection.in_transaction
        assert not draft.get_events()
        saved = sql_orders.get(event.order_id)
        assert saved.confirmed
        assert saved.modified_at == draft.modified_at > original_stamp
        assert not saved.get_events()
        observed.append(event.id)

    broker.instance(changes.OrderConfirmed)(inspect_saved_order)
    draft.confirm()
    sql_orders.save(draft)

    assert len(received) == 1
    assert observed == [received[0].id]


def test_failed_save_prevents_outward_publication(
    draft: Any, connection: Connection, sql_orders: Any, received: list[Any]
) -> None:
    connection.execute(
        "CREATE TRIGGER reject_update BEFORE UPDATE ON orders BEGIN SELECT RAISE(ABORT, 'save failed'); END"
    )
    draft.confirm()
    with pytest.raises(IntegrityError, match='save failed'):
        sql_orders.save(draft)
    assert not received
    saved = sql_orders.get(draft.order_id)
    assert not saved.confirmed


@pytest.fixture
def delivery_attempts(changes: ModuleType, broker: Any, received: list[Any]) -> list[Any]:
    attempts: list[Any] = []

    def notify(event: Any) -> None:
        attempts.append(event)
        if len(attempts) == 1:
            raise RuntimeError('delivery failed')

    broker.instance(changes.OrderConfirmed)(notify)
    return attempts


def test_publication_retry_keeps_event_identity_without_reconfirming_order(
    draft: Any, sql_orders: Any, broker: Any, delivery_attempts: list[Any], received: list[Any]
) -> None:
    draft.confirm()
    with pytest.raises(RuntimeError, match='delivery failed'):
        sql_orders.save(draft)
    saved = sql_orders.get(draft.order_id)
    assert saved.confirmed
    assert not draft.get_events()
    (event,) = delivery_attempts
    broker.publish(event)
    assert [attempt.id for attempt in delivery_attempts] == [event.id, event.id]
    assert received[-1].id == event.id


def test_domain_publication_requires_a_matching_subscriber(
    example: ModuleType, changes: ModuleType, broker: Any
) -> None:
    event = changes.OrderConfirmed(order_id=example.OrderId('order-1'), amount=PRICE, currency=example.Currency.USD)
    with pytest.raises(NotImplementedError, match='No suitable event handlers'):
        broker.publish(event)

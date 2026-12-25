from __future__ import annotations

from decimal import Decimal

from dddkit.stories import Call
from pytest_bdd import given, scenarios, then, when

from alternatives.draft.order.application import ConfirmOrder
from alternatives.draft.order.domain import EmptyOrder, Order, OrderId, ProductId, Quantity
from tests.factories import OrderFactory
from tests.orders import memory_orders

scenarios('../features/confirm_order.feature')


@given('a draft order without items', target_fixture='draft')
def empty_draft() -> Order:
    return OrderFactory.created(OrderId('draft'))


@given('a draft order for two books', target_fixture='draft')
def draft_with_books() -> Order:
    order = empty_draft()
    order.add_line(ProductId('book'), Quantity(value=2), Decimal('62.75'))
    return order


@when('the customer confirms the order', target_fixture='outcome')
def customer_confirms(draft: Order) -> tuple[Order | EmptyOrder, Order | None]:
    orders = memory_orders()
    orders.save(draft)
    runner = Call(ConfirmOrder(orders))
    try:
        result = runner(order_id=draft.order_id)
    except EmptyOrder as error:
        result = error
    return result, orders.get(draft.order_id)


@then('the order is confirmed')
def confirmed(outcome: tuple[Order | EmptyOrder, Order | None]) -> None:
    result, saved = outcome
    assert isinstance(result, Order)
    assert result.confirmed
    assert saved == result


@then('confirmation is refused because the order is empty')
def rejected(outcome: tuple[Order | EmptyOrder, Order | None], draft: Order) -> None:
    result, _ = outcome
    assert isinstance(result, EmptyOrder)
    assert result.order_id == draft.order_id


@then('the order remains a draft')
def still_draft(outcome: tuple[Order | EmptyOrder, Order | None]) -> None:
    _, saved = outcome
    assert saved is not None
    assert not saved.confirmed

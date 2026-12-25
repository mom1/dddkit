from __future__ import annotations

from contextlib import closing
from decimal import Decimal
from sqlite3 import connect

from dddkit.stories import Call

from alternatives.draft.order import OrderConfirmed
from alternatives.draft.order.application import ConfirmOrder, Orders
from alternatives.draft.order.domain import EmptyOrder, Order, OrderId, ProductId, Quantity
from alternatives.draft.order.infrastructure import OrderDAO, OrderRepository, create_schema, fold, to_order

from .containers import build_container
from .event_broker import wire


def report(event: OrderConfirmed) -> None:
    print(f'Confirmed {event.order_id}: {event.amount} {event.currency.value}')


def main() -> None:
    container = build_container()
    try:
        brokers = wire(container)
        _ = brokers.shared.instance(OrderConfirmed)(report)
        with closing(connect(':memory:')) as connection:
            create_schema(connection)
            orders = OrderRepository(OrderDAO(connection), to_order, fold, brokers.local.publish)
            draft = Order.new(OrderId('order-1'))
            draft.add_line(ProductId('book'), Quantity(value=2), Decimal('62.75'))
            orders.save(draft)

            with container(context={Orders[Order]: orders}) as scope:
                confirm = scope.get(Call[ConfirmOrder])
                _ = confirm(order_id=draft.order_id)

                empty = Order.new(OrderId('order-2'))
                orders.save(empty)
                try:
                    _ = confirm(order_id=empty.order_id)
                except EmptyOrder as error:
                    print(f'Rejected: {error}')
    finally:
        container.close()


if __name__ == '__main__':
    main()

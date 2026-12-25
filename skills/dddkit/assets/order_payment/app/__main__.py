from __future__ import annotations

from asyncio import run
from contextlib import closing
from decimal import Decimal
from sqlite3 import connect

from dddkit.stories import AwaitCall

from app.integrations.outbox import OutboxWorker
from app.order.application import AddToCart, Checkout, ExpirePendingOrders, RepeatOrder
from app.order.domain import CustomerId, OrderDomainEvent, OrderId, ProductId
from app.order.infrastructure import OrderRepository
from app.order.infrastructure.integration.warehouse import receive_warehouse_replies
from app.payment.simulator import Payment
from app.warehouse.simulator import Warehouse

from .container import build_container


async def main() -> None:
    book = ProductId('book')
    alice = CustomerId('alice')
    with (
        closing(connect(':memory:')) as orders,
        closing(connect(':memory:')) as services,
        closing(build_container(orders, services, {book: Decimal('12.50')})) as root,
    ):
        stock = root.get(Warehouse)
        add = root.get(AwaitCall[AddToCart])
        checkout = root.get(AwaitCall[Checkout])
        expire = root.get(AwaitCall[ExpirePendingOrders])
        worker = root.get(OutboxWorker[OrderDomainEvent])
        stock.receive(book, 5)
        cart = (await add(customer_id=alice, requested={book: 5})).cart
        order = await checkout(customer_id=alice, cart_id=cart.cart_id)
        print(f'Accepted: {order.requested[book]} requested, processing')

        # Another buyer claimed the last copy between the availability check and the reservation.
        _ = stock.reserve(OrderId('competitor'), {book: 1})
        await expire()
        worker.dispatch()
        stock.process()
        await receive_warehouse_replies(root)
        repository = root.get(OrderRepository)
        placed = repository.by_id(order.order_id)
        print(f'Placed: {placed.actual[book]} reserved')

        worker.dispatch()
        stock.process()
        stock.complete(order.order_id, {book: 3})
        await receive_warehouse_replies(root)
        picked = repository.by_id(order.order_id)
        await expire()
        worker.dispatch()
        payment = root.get(Payment)
        await payment.process()
        (hold,) = payment.holds
        print(f'Picked: {picked.actual[book]} supplied, {hold.total.amount} {hold.total.currency.value} held')

        stock.receive(book, 2)
        repeat = root.get(AwaitCall[RepeatOrder])
        update = await repeat(customer_id=alice, order_id=order.order_id)
        print(f'Repeat: {picked.requested[book]} requested, {update.cart.items[book]} in the new cart')


if __name__ == '__main__':
    run(main())

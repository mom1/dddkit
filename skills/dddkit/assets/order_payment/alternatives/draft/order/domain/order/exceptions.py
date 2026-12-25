from __future__ import annotations

from .ids import OrderId, ProductId


class DomainError(Exception):
    """A business rejection in the order context."""


class OrderError(DomainError):
    def __init__(self, order_id: OrderId, reason: str) -> None:
        self.order_id: OrderId = order_id
        super().__init__(f'{reason}: {order_id}')


class OrderNotFound(OrderError):
    def __init__(self, order_id: OrderId) -> None:
        super().__init__(order_id, 'Order not found')


class EmptyOrder(OrderError):
    def __init__(self, order_id: OrderId) -> None:
        super().__init__(order_id, 'Cannot confirm an empty order')


class AlreadyConfirmed(OrderError):
    def __init__(self, order_id: OrderId) -> None:
        super().__init__(order_id, 'Order is already confirmed')


class LineNotFound(OrderError):
    def __init__(self, order_id: OrderId, product_id: ProductId) -> None:
        self.product_id: ProductId = product_id
        super().__init__(order_id, f'Product {product_id} is not in the order')


class DuplicateProduct(OrderError):
    def __init__(self, order_id: OrderId, product_id: ProductId) -> None:
        self.product_id: ProductId = product_id
        super().__init__(order_id, f'Product {product_id} is already in the order')

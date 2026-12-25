from __future__ import annotations

from typing import TypeVar

from dddkit.stories import Call, Story
from dishka import Container, Provider, Scope, make_container

from alternatives.draft.order.containers import order_provider
from app.payment.contracts import PaymentRequest

ST = TypeVar('ST', bound=Story)


def runner(story: ST) -> Call[ST]:
    return Call(story)


def payment_requests() -> list[PaymentRequest]:
    return []


def build_container(*overrides: Provider) -> Container:
    requests = Provider(scope=Scope.REQUEST)
    _ = requests.provide_all(runner, payment_requests)
    return make_container(order_provider(), requests, *overrides)

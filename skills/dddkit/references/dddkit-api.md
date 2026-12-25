# DDDKit API and runtime constraints

Inspect the DDDKit API actually used by the application before copying a recipe.
The library's public exports and executable code are authoritative; docstrings and examples may lag behind them.

## Public surface

Both `dddkit.dataclasses` and `dddkit.pydantic` export:

- `Aggregate`, `Entity`, `ValueObject`, `AggregateEvent`
- `DomainEvent`, `EventBroker`
- `Repository`, `ChangesHandler`

`dddkit.stories` exports `I`, `Story`, `inject_hooks`, `StoryExecutionContext`, `StepExecutionInfo`,
`StatusTracker`, `ExecutionTimeTracker`, and `LoggingHook`. Check separately for `Call`, `AwaitCall`, `AsyncCall`,
`Input`, `Output` and `Result`. The bundled example uses the
[typed runners](story-runners.md) from the matching checkout.

Python 3.10+ is supported. `dddkit.pydantic` requires `dddkit[pydantic]` (Pydantic 2).
Optional metrics integrations live in `dddkit.stories.prometheus` and `dddkit.stories.aioprometheus`, with matching extras.
Check the imports used by [Checkout](../assets/order_payment/app/order/application/order/checkout.py)
against the installed package. `dddkit.stories.story.Steps` is an implementation detail, not a public export.

## Models

| Type | Dataclasses | Pydantic |
| --- | --- | --- |
| Aggregate | `@dataclass(kw_only=True)` | Mutable; `from_attributes=True`, `validate_assignment=True` |
| Entity | `@dataclass(kw_only=True)` | Mutable; `from_attributes=True` |
| ValueObject | `@dataclass(frozen=True, kw_only=True)` | `from_attributes=True`, `frozen=True` |
| AggregateEvent | `@dataclass(frozen=True, kw_only=True)` | `frozen=True` |
| DomainEvent | `@dataclass(frozen=True, kw_only=True)` | `frozen=True` |

Decorate dataclass subclasses, not only their base classes, so new fields participate in construction.
Pydantic subclasses already inherit from `BaseModel`; do not wrap them with `pydantic.dataclasses.dataclass`.
Use `__post_init__` for dataclass value validation and field/model validators or constraints for Pydantic.
Neither family enforces aggregate encapsulation or identity-based equality automatically.

`Aggregate` and `Entity` have no predefined identity field. Define `order_id`, `reservation_id`, etc. in the domain model.
`NewType` distinguishes IDs statically but does not validate incoming values at runtime.
Frozen models prevent ordinary attribute assignment, not mutation of an enclosed list, dictionary, or mutable entity.

## Aggregate events

- `aggregate.add_event(event)` appends an `AggregateEvent`.
- `aggregate.get_events()` returns the live list, not a copy. Use `tuple(aggregate.get_events())` for a stable collection
  snapshot when the original may be cleared; event payloads still need to be immutable.
- `aggregate.clear_events()` empties the list.
- `AggregateEvent` supplies `occurred_on` as a UTC-aware `datetime`. It has no built-in aggregate ID or event ID.

An event list is not an event store: there is no built-in replay, event-sourced repository, or durable delivery.

## Repository

`Repository[AggregateType, IdType]` is an async protocol, not a storage implementation.
`save(aggregate)` and `delete(aggregate)` return `None`; `get(aggregate_id)` returns an aggregate or `None` when awaited.
DDDKit does not supply an ORM, Unit of Work or database adapter.

## ChangesHandler

`ChangesHandler[AggregateType, ResultType]` maps pending aggregate events into an application-defined `NamedTuple` result.
Read [ChangesHandler](changes-handler.md) for the subclass contract, executable mapping, lifecycle, and handling the
fact that translation clears the input aggregate's events before database commit.

## DomainEvent and EventBroker

`DomainEvent` supplies `id` (UUID), `version=1`, and UTC-aware `occurred_on`.
Read [Domain events and EventBroker](events.md) for payloads, subscriptions, sync/async dispatch, executable Story
integration, and publication/retry boundaries. The broker is in-process, not a durable transport.

## Story

Read [Stories](stories.md) for class layout, execution state, sync/async dispatch, exception behavior, and hooks.
That reference applies to both model families; `Story` is shared through `dddkit.stories`.

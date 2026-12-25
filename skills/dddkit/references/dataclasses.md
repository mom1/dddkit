# Dataclass orders

Use when the project already uses dataclasses or the model should not require Pydantic.
The [dataclass draft model](../assets/order_payment/alternatives/dataclasses/aggregate.py) inherits the `dddkit.dataclasses` bases.
Its constructor restores state; `new` records creation. `__post_init__` checks the line keys and rejects a confirmed
order without lines. Annotations do not parse transport data. Validate incoming types before construction.

Use keyword-only fields, `field(default_factory=dict)` per root, and frozen dataclasses for `Quantity` and nested
facts. Check positive quantities explicitly. Do not freeze the aggregate: `confirm` changes it after checking the
transition. Keep the matching event and handler family throughout. The shared
[confirmation tests](../assets/order_payment/tests/application/test_shared_confirmation.py) exercise the same workflow
as [Pydantic](pydantic.md); the full example installs both families to run them together.

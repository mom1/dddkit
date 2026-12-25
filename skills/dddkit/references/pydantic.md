# Pydantic orders

Use for a new model when declarative parsing, validation and serialization reduce mapping code. Install the `pydantic`
extra in the application. Keep [dataclasses](dataclasses.md) if that is the existing choice.

In the saved-draft alternative, [Order](../assets/order_payment/alternatives/draft/order/domain/order/aggregate.py) inherits `from_attributes` and assignment validation;
`Entity` inherits attribute loading, `ValueObject` adds freezing, and `AggregateEvent` is frozen. Inspect the installed
bases separately. Do not add blanket strictness or forbid extra fields just to enforce a business transition.
`Quantity.value` uses `Field(gt=0)`; `Order.validate_state` checks the restored graph. Assignment validation neither
protects nested dictionaries nor undoes a partially applied change.

Use the creation factory (`Order.create(offer)` in checkout, `Order.new` for drafts) to create and record changes.
[Test the draft round trip](../assets/order_payment/tests/domain/test_order.py) with
`model_validate` on dumped fields and `model_validate_json` on serialized input. A validator or `model_post_init` may
run during restoration: neither should record creation. Validating an existing instance may keep private events.
`model_construct` and unchecked copy updates are not validation. When omission differs from an explicit default on a
command, inspect `model_fields_set` at the boundary before mapping the command.

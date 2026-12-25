# Mapping external data to domain objects

Read this reference when restoring domain objects from storage. A mapper adapts representation; it does not make
business decisions or perform I/O. For commands, events and external clients, see
[translation at the context boundary](structure.md#protect-the-model-at-context-boundaries).

## Location and dependencies

Keep the dispatcher and its registrations together in infrastructure. Do not declare or re-export `to_order` from
`app.domain` merely because it returns an `Order`. The domain knows its types and invariants, not storage formats.

The dependency direction is `infrastructure mapper → domain models`. Infrastructure repositories import the mapper;
Stories receive domain objects through repository interfaces and do not map raw rows themselves.

`typeclass` comes from the third-party [`classes` package](https://classes.readthedocs.io/en/latest/pages/api-docs.html),
not DDDKit. Inspect the application's dependency and type-checker setup before using it; do not add a DDDKit runtime
requirement or silently install another dependency. If the application does not
use type-based dispatch, keep a simple infrastructure mapping function instead of introducing a framework just for it.

## Mapping workflow

1. Identify the storage representation and required fields. Fetch all required fields before entering the mapper.
   A mapper must not trigger lazy ORM reads or fetch missing children.
2. Name mappers `to_<target>` in snake case, for example `to_order` for `Order`.
   For `functools.singledispatch`, use `@to_line.register(Row)` for a SQLite row. With `classes`, use
   `@to_order.instance(dict)` or a concrete DTO/row class. Register a protocol with `protocol=`, not a parameterized generic.
3. Map nested objects through their own mappers. Construct value objects and let the model enforce its invariants.
4. Restore existing aggregates through constructors or Pydantic validation, never through `new`, `add_line`, or another
   command that emits events. The mapped aggregate starts with no pending changes.
5. Call the mapper at the persistence boundary and return a domain object to the caller. Keep outbound serialization
   separate when its contract differs; do not hide a reverse conversion inside the restore mapper.

Dispatch selects by the source's runtime type, not by dictionary keys. Two incompatible source shapes that are both
`dict` need distinct mapper functions or distinct infrastructure DTO types; registering another handler for `dict` on the
same mapper replaces the previous implementation rather than adding a schema-based branch.

## Restore a complete order

In checkout, the infrastructure [`to_order`](../assets/order_payment/app/order/infrastructure/persistence/order/mappers.py)
dispatcher restores orders for the [SQLite DAO](../assets/order_payment/app/order/infrastructure/persistence/order/dao.py)
and [InMemoryOrderDAO](../assets/order_payment/app/order/infrastructure/persistence/order/memory.py). Restore the agreed
price and both quantities (originally requested and currently supplied), including zero supplied. Do not fetch
current offers or replay reservation while restoring history.

### Saved-draft row mapping

[OrderDAO.load](../assets/order_payment/alternatives/draft/order/infrastructure/persistence/order/dao.py) sets `sqlite3.Row`
on its own cursor so other queries on the same connection keep their row format. It returns `None` when the
order is missing. A draft without products still has a root row: the `LEFT JOIN` returns a null `product_id`.

The [SQLite registrations](../assets/order_payment/alternatives/draft/order/infrastructure/persistence/order/mappers.py) read columns
by name. `to_order` receives all rows for one order. It reads the root once, restores the stored `modified_at`
and calls `to_line` for each row. `to_line` returns `None` for the empty side of the join. Otherwise it converts
the decimal price from text and constructs the quantity without coercing it. Use the mapped `line.product_id`
as the key and reject duplicates before they overwrite a line. Reject empty input and rows from different orders.

Within each model family, `to_order` dispatches on `list` for SQLite and `dict` for memory. Register the latter
with `@to_order.register(dict)`, not `MemoryOrder`: a `TypedDict` describes the keys but its instances are ordinary
dictionaries. The handler checks the required keys before restoring the order and its lines, keyed by product ID.
Both registrations return fresh aggregates with no pending events.
The write path uses [named parameters](changes-handler.md#map-order-changes), not the rows returned by the query.

Test the actual dispatcher with SQLite rows, unsupported types and duplicate products. Check that the restored
order has its original ID and no pending events. This example needs no `classes`.

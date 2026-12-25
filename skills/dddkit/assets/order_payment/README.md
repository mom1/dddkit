# Confirm a saved draft

Copy the entire `assets/order_payment/` directory to a fresh working directory outside the skill and the DDDKit checkout.
Before running `uv sync`, check that the copy contains `app/`, `alternatives/`, `tests/`, [pyproject.toml](pyproject.toml)
and [uv.lock](uv.lock). If anything is missing, copy the complete example again.
Run the commands there, not in an installed skill. Reading or copying the skill never installs packages.
Use uv with Python 3.13 (the example targets Python 3.10+). The example imports typed runners from the matching
DDDKit checkout. The lock supplies Pydantic, Dishka and the development tools,
not DDDKit. Set `DDDKIT_ROOT` to the absolute path of the checkout before running these commands in the copy.
No external service is required. On POSIX, the system time zone database must include `UTC` for event timestamps.
Minimal images may need the system `tzdata` package. Start in the copy with an unactivated shell and no custom Python path.
Tested with Python 3.13.7, Pydantic 2.14.4, Dishka 1.10.1, pytest 9.0.3 and pytest-bdd 8.1.0.

```sh
export UV_PYTHON=3.13
uv sync --locked --no-dev
export PYTHONPATH="${DDDKIT_ROOT:?Set DDDKIT_ROOT to the checkout root}/src"
.venv/bin/python -c 'from dddkit.stories import AwaitCall, Call; import dddkit; print(dddkit.__file__)'
.venv/bin/python -m alternatives.draft
```

Expect the checkout's `src/dddkit/__init__.py`, not `site-packages`. Keep this shell for the checks below.

## Alternative: confirm a saved draft

Run `.venv/bin/python -m alternatives.draft` from the same external copy. The
[draft CLI](alternatives/draft/__main__.py) runs a separate workflow with synchronous Dishka scopes and `Call`:

```text
Confirmed order-1: 125.50 USD
Rejected: Cannot confirm an empty order: order-2
```

### Follow order-1 from draft to payment request

1. The demo saves a draft with two books at $62.75 each. It passes only `order_id` to the library's `Call`.
   The runner creates fresh state for [ConfirmOrder](alternatives/draft/order/application/stories/confirm_order.py). The Story
   loads the saved draft through the
   [Orders port](alternatives/draft/order/application/repositories.py). Restoring it does not record another `Order.Created`.
2. [Order.confirm()](alternatives/draft/order/domain/order/aggregate.py) checks that the order is still a draft and has lines.
   It multiplies and adds without rounding in a fresh decimal context, independent of the caller's precision and traps.
   Both draft models check the resulting USD total, not each unit price: a negative, nonfinite or fractional-cent total
   leaves the draft and its pending events unchanged.
   Here the order is marked confirmed and records `Order.Confirmed` for 125.50 USD in major units.
3. The Story saves the order. The [repository](alternatives/draft/order/infrastructure/persistence/order/repository.py) runs
   [OrderChangesHandler](alternatives/draft/order/infrastructure/persistence/order/changes_handler.py) on the original order,
   consuming its pending events. The handler prepares named SQL parameters for the order and its lines, and
   collects `OrderConfirmed` separately. Even without a notification, the write confirms the order and advances
   `modified_at`.
4. [OrderDAO](alternatives/draft/order/infrastructure/persistence/order/dao.py) checks the expected `modified_at` and commits the write.
   Only then does the repository assign the committed stamp to the order and publish the facts in order, best effort.
5. The [Order broker](alternatives/draft/order/event_broker.py) forwards the same `OrderConfirmed` to the shared broker. The
   [payment subscriber](alternatives/draft/payment.py) converts the ID and currency to its own `OrderReference`
   and `Currency`, prepares a request and discards it. There is no charge, durable notification or automatic retry.
6. On success, the runner returns the loaded order via `state.result`. `Result[T]` marks `order` as the answer;
   `field(init=False)` keeps it out of the inputs. The caller never constructs state or selects an attribute by name.

Call `create_schema` on an idle connection to a fresh database. There is no migration for an older demo database.
Schema creation rejects an active transaction so SQLite cannot commit the caller's work. The DAO enables and verifies
foreign keys on each connection. It requires an idle connection and uses explicit
SQL `BEGIN`, `COMMIT` and `ROLLBACK`, including with `autocommit=True`.

### Change a line through the order

Suppose the customer wants three books instead of two. Pass the new total, not the difference, to
[`Order.change_quantity`](alternatives/draft/order/domain/order/aggregate.py). The order checks that it is still a draft and
contains the product. The line changes in place. The order records `LineQuantityChanged` for storage, not payment.
Asking for three again succeeds without another event. If nothing else is pending, the repository skips the write and
`modified_at` stays the same. A confirmed order rejects edits even if the requested quantity matches.

The order's `modified_at` is a UTC-aware `datetime`, `None` until the first save. The stamp strictly advances on
every write, including child-only edits, even if the clock repeats or goes backwards. Deletes compare the expected
stamp too. Updating it records no aggregate event and does not change the domain event's version.

`OrderRepository.save` chooses `dao.create` for a pending creation and `dao.save` for edits.
Deleting an order before its first save cancels creation in both stores. Even if the order already has
lines and a pending confirmation, no rows are written and payment receives no notification.

The [storage tests](tests/integration/test_storage.py) cover an existing line and a line added, edited twice and
confirmed before the first save. In the latter case the stored quantity and the amount sent to payment must agree.
The SQLite DAO inserts the line once with its final quantity. Calling `Order.remove_line` instead cancels
a pending addition. Removing a stored line and adding the same product again replaces its price and quantity
in one update. A missing stored line causes the entire batch to roll back.

### What if confirmation fails?

For `order-2`, the draft exists but has no lines. `Order.confirm()` raises `EmptyOrder` before changing state.
For a missing ID, the Story raises `OrderNotFound` during loading. Neither path reaches `save_order`.
See the [Story rejection tests](tests/application/test_confirmation.py).

Once saving starts, the [storage tests](tests/integration/test_storage.py) distinguish four outcomes:

- **Known rollback:** discard the attempted instance. After a transient failure, replay the whole process only if safe:
  reload the order, validate confirmation again and save the new attempt. Do not rely on retained events.
- **Competing write:** `SaveConflict` means the instance is stale. Discard it, reload and re-evaluate the command.
- **Unknown commit:** `CommitUnknown` can mean a successful commit with a lost reply or a blocked commit. Do not infer
  rollback from the error or lack of publication. Discard the suspect connection and reconcile on a fresh one.
- **Subscriber failure:** the order is already confirmed. If the event is available, retry delivery with the same ID,
  not the command.

### One process, two model families

[OrderRepository](alternatives/draft/order/infrastructure/persistence/order/repository.py) uses the same `to_order`, changes
handler and broker for both stores within a model family. Only the DAO changes: `OrderDAO` returns SQLite rows,
while [InMemoryOrderDAO](alternatives/draft/order/infrastructure/persistence/order/memory.py) returns a dictionary.
The memory adapter checks stale writes and applies each batch as a unit. It does not simulate database isolation.

The [draft model](alternatives/draft/order/domain/order/aggregate.py)
uses Pydantic for parsing. The [dataclass alternative](alternatives/dataclasses/aggregate.py) takes typed inputs and
checks rules explicitly. Both require positive integer quantities without coercing strings, floats or booleans.
They share order identifiers, errors and workflow, not DDDKit model bases or event buffers.
The draft `ConfirmOrder` works with the Pydantic `Order`. Its nested `State` exposes the loaded order as the result.
[SharedConfirmation](alternatives/shared_confirmation.py) shows how to share a workflow across both model families
when callers need the repository's exact order type back. Start with the
[ConfirmOrder tests](tests/application/test_confirmation.py). The
[alternative tests](tests/application/test_shared_confirmation.py) check interchangeability separately.
The SQLite tests use `ConfirmOrder` for Pydantic orders and `SharedConfirmation` for dataclass orders.

### Imports

Inside a layer, import relatively from the defining module. For example, `ConfirmOrder` imports its port from
`..repositories` but gets `OrderNotFound` from [alternatives.draft.order.domain](alternatives/draft/order/domain/__init__.py), the public interface
of another layer. Only [alternatives.draft.order](alternatives/draft/order/__init__.py) defines what payment may import: `OrderConfirmed`.
The [domain event](alternatives/draft/order/domain/order/events.py) is the public contract in this modular monolith.
The [composition root](alternatives/draft/event_broker.py) connects the brokers; Order chooses what to export.
Keep inbound translation in `api/events` or `api/http`; put external clients and their outbound translation in
`infrastructure/integration`. The demo's broker bridge is in-process; it does not call an external client.

### When splitting the application into services

If Order and Payment will deploy independently, introduce a [versioned message](alternatives/integration/contracts.py)
before moving either context. The [exporter](alternatives/integration/order.py) converts the local fact into
`OrderConfirmedV1`. The [subscriber](alternatives/integration/payment.py) needs only that contract and Payment types.
The broker still runs in process. This alternative changes the contract, not the delivery guarantees.
After installing the development tools below, run `.venv/bin/python -m pytest tests/integration/test_integration_events.py`
in the external copy to exercise it.

## Verify the example

```sh
uv sync --locked
.venv/bin/ruff check --no-fix --no-cache .
.venv/bin/ruff format --check --no-cache .
.venv/bin/basedpyright --pythonpath .venv/bin/python
.venv/bin/python -m pytest --cov --cov-branch
```

Expect clean checks, passing tests, zero warnings and full line and branch coverage. The draft SQL, fold and
publication tests run against both draft models. The [draft runner wiring tests](tests/integration/test_runner_wiring.py)
show how to expose `Call[ConfirmOrder]` through a callable port while keeping generic resolution for the
dataclass alternative.

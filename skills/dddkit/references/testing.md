# Test the boundary that makes the promise

Use an example to settle the intended behavior before designing the implementation. Keep it as a regression case.

## From Event Storming to an acceptance example

Pick one decision on the [process timeline](processes.md#find-process-boundaries). Work back from the expected fact
to the action that could produce it. What had to be true beforehand? When could the same action be refused?
Do not assume the success event happened just because someone issued the command.

Trace each acceptance assertion to a confirmed rule, including negative and boundary cases you add.
If one eligibility condition fails, assert only what that rules out. For example, “members get free delivery”
does not justify asserting a delivery fee for nonmembers. Assert refusal only if the rules require it.

Consider a shopper adding a product by its PLU code. The basket must not exceed 30 kg. Suppose the basket already
weighs 29 kg and all other conditions for adding the product hold. Compare two requests:

| Given | When | Then |
| --- | --- | --- |
| The basket weighs 29 kg | The shopper adds a 1 kg item by PLU | The item is added and the basket weighs 30 kg. |
| The basket weighs 29 kg | The shopper adds a 2 kg item by PLU | Rejected for excess weight. The basket is unchanged. |

The first case distinguishes “at most” from “less than”. In the second, an unchanged basket alone could mean the
product was missing. Establish that the PLU resolves and check the reason for refusal as well as the contents.
If the weight is not known until picking, [clarify which weight counts](hot-spots.md) before encoding the rule.

Use those examples to locate the decision. A Story can look up the product by PLU, ask the basket to add it and
save the result. The basket enforces the limit even when a different workflow adds an item. The shopper makes one
request, so keep one `When`. Do not turn the lookup, weight check and save into separate Gherkin steps.

## Protect existing behavior with characterization tests

Before changing shared logic, exercise an affected case outside the requested change. If an observable
outcome or side effect lacks coverage, add a characterization test that passes on the original code and
still passes after the change. Check the effect itself, not just the operation's return value.

Name the behavior you observed without claiming it is policy. Do not freeze the defect you were asked to
fix: the regression test for that defect should fail before the fix and pass afterward.

## Run the example through the business operation

For checkout, contrast a cart the store can accept with a cart that has several shortages. On refusal, check each
shortfall, that the cart remains current and unchanged, and that no order or outbox record is committed. On
acceptance, read the cart back by ID and verify that its saved items and stamp are unchanged and that it is no
longer current. A later reservation shortage is a different outcome: the order was accepted and the worker can
place fewer items or cancel it. See the [checkout flow tests](../assets/order_payment/tests/integration/test_bookstore_flow.py)
for acceptance, later effects and restart recovery.

Use the [checkout storage tests](../assets/order_payment/tests/integration/test_bookstore_store.py) to check both
DAO variants: failed creation leaves the cart current; neither a second order nor another save of the source cart
is allowed after acceptance, even after cancellation; the next addition gets a new cart ID.
In SQLite, exercise competing writes on separate connections. If a cart edit commits first, a checkout with the
old stamp cannot write an order or outbox entry. If checkout commits first, the stale cart save must fail even
though its stamp still matches.

For the draft alternative, use the [order feature](../assets/order_payment/tests/bdd/features/confirm_order.feature): the customer asks
to confirm a draft. With two books the order is confirmed. With no items the customer gets a specific refusal and
the order remains a draft. These answers should still hold if the [Story](stories.md) reorganizes its steps.

Follow the [pytest-bdd bindings](../assets/order_payment/tests/bdd/steps/test_confirm_order.py):

1. `Given` supplies the draft. Keep the deciding data visible and leave unrelated setup to fixtures.
2. `When` invokes `ConfirmOrder` through its runner once. Capture the result or the expected `EmptyOrder` refusal.
   Let unexpected errors fail the test. Do not reproduce the decision in the binding.
3. `Then` checks the result and the order read back from the in-memory repository. On refusal, check the reason
   and that the same order is still a draft. A domain error proves the reason, not the wording shown on a screen.

Use the project's existing test tools. The same examples can guide ordinary pytest tests without adding pytest-bdd.

## Choose the boundary for each assertion

Keep representative outcomes in the acceptance scenarios. Put variations and technical guarantees where a failure
would identify the owner. Choose the mix by risk, not a fixed ratio: a domain-heavy system may need mostly small
tests, while adapter-heavy work may need more integration tests. Use pytest fixtures and parametrization to share
a contract across implementations.

- Test invariant combinations and error fields at the aggregate. Check state and pending changes before and after
  rejection. For the draft model, use [OrderFactory](../assets/order_payment/tests/factories.py) to make setup explicit: `build` restores,
  `created` runs `new`, and `confirmed` asks whether to keep pending events. Polyfactory handles routine fields;
  show values that matter to the decision.
- Run a whole [draft Story](../assets/order_payment/tests/application/test_confirmation.py) with real aggregates and an
  in-memory repository or a mock. For an empty order, assert that `save` is never called. Reading back a draft
  alone cannot distinguish skipping the write from saving an unchanged draft.
- Run the same [draft repository contract tests](../assets/order_payment/tests/integration/test_storage.py) against each
  implementation using a [parametrized `repository` fixture](../assets/order_payment/tests/integration/conftest.py).
  Test absence, writes, fresh reads and promised isolation. Do not create a fake solely for parity.
  Exercise constraints, rollback, lost replies and stale saves and deletes against storage. Check that child-only
  writes strictly advance `modified_at` even with an equal or earlier clock reading, and no-op saves leave it alone.
  Test complex folds by result; for simple ones a repository test often suffices.
- Verify the consumer's arguments and operation result separately. Use real brokers and DI without a database to
  check registration, independent lifetimes and release. A payment request is not a charge. If HTTP exists, test
  transport parsing, output and error mapping there, not the whole domain matrix.

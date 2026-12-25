# From a repeated order to a cart update

Use the [main checkout demo](../assets/order_payment/README.md#checkout-picking-and-repeat-orders) to choose how to
coordinate work. Start with the Stories; the transaction boundary and worker belong to the application.

## Follow the result through two Stories

**Repeat order** fills the current cart. It does not place an order. Read the previous order for its product IDs
and originally requested quantities, even for lines the store could not supply. Leave the old order untouched.

- [RepeatOrder](../assets/order_payment/app/order/application/cart/repeat_order.py) loads the order, extracts the
  request and calls an injected [runner](story-runners.md). Pass the customer and requested items, not the order or
  the parent Story's state.
- [AddToCart](../assets/order_payment/app/order/application/cart/add_to_cart.py) obtains current offers and stock,
  applies the cart rules, saves any changes and returns the cart
  outcome with reasons for skipped or reduced quantities. A catalog action calls the same operation directly.
- `AddToCart` loads the current `ShoppingCart` or starts a new one. Set each eligible product's quantity
  rather than adding to it. Cap it at available stock. Skip discontinued or unavailable items. Adding never
  reserves stock.

Why a runner? The parent needs the adjustments to answer the customer. The child has its own inputs, ordered
work and result. If the step only changed an already loaded cart, [call the root directly](stories.md#choose-between-a-step-a-helper-and-another-story).
An event announcing that someone clicked Repeat would leave the caller waiting for an unspecified result.

Check the boundary by changing storage. Could a replacement adapter persist the cart without knowing how to
repeat an order or cap a quantity? A `CartGateway` that reads order history and chooses quantities in SQL hides
the process just as a repository would. Record changes at the [root](domain.md#record-changes-at-the-root).

If the cart already holds seven copies and only seven are available, asking for ten leaves the cart unchanged.
`CartUpdate` still tells the caller that the store could supply only seven. The repository saves no adjustment.

## Why checkout only writes the order

When a checkout rolls back, the source cart stays current and the customer can retry. On commit, exactly one
order appears in history as **processing**, even if Inventory has not replied. The source cart itself is
unchanged. An order with the cart's ID is the fact that makes the cart no longer current; cancellation does
not undo that fact. The next addition starts a new cart.

A cart can be abandoned; an order has its own identity and fulfillment rules. Keep two roots in the same
[ordering context](evolution.md#question-a-boundary-cart-and-orders). Before adding a cart field or event,
[ask what independent fact it would record](processes.md#derive-state-before-coordinating-writes). Here the
processing order already preserves the accepted prices and tells the customer that checkout succeeded.

[CheckoutAttempt](../assets/order_payment/app/order/application/order/checkout.py) loads the source cart, gets
a `CartOffer` and checks availability. A shortage here requires correction and renewed confirmation, not the
automatic reduction used when adding. If the cart changes before commit, reload and recheck rather than accepting
a different version. Agree with Catalog on price validity; a local transaction cannot freeze an external price.

The Story creates `Order` with its own ID, the source `cart_id`, quantities and prices. Its save step calls
[`NewOrders.create`](../assets/order_payment/app/order/application/order/ports.py). The DAO checks the
persisted source cart's stamp and customer, then inserts the order, its lines and `OrderCreated` outbox entry
atomically. The order's `cart_id` is unique. Cart saves also reject any cart referenced by an order, so an
add command holding an older snapshot cannot write to the source cart after acceptance.

Test two concurrent submissions and a lost reply. Use `NewOrders.by_cart` with the original cart ID, not the
customer's new cart. Report processing, already placed or cancelled with the reason. Never create a second
order from that cart. Repeating a cancelled order is a new cart action, not a retry of checkout.

## Separate acceptance from successful placement

After commit, the [Order handler](../assets/order_payment/app/order/infrastructure/integration/warehouse.py) receives
`OrderCreated` to request stock reservation. Inventory owns the last copy; an availability check
cannot promise it. Only a full or partial reservation allows `OrderPlaced`. Apply any reductions first.
No stock at all cancels the order. A permanent technical failure also cancels it, with a different reason.

On a lost reply, reconcile the same reservation rather than claiming stock twice. Cancel if placement is still
pending one hour after acceptance. Release stock on cancellation, including reservations reported late.
Test that a late success cannot reopen the order. Add a separate process manager only if coordination
needs state the order does not own.

## Let the order decide what remains

At creation, `Order` fixes unit prices and preserves `requested_quantity` separately from `actual_quantity`.
Inventory may report a shortage at reservation; Picking may discover another during assembly. After acceptance,
the order reduces the affected line without renewed consent. Keep a zero-quantity line for history, exclude it
from the payable amount and cancel the order if no items remain. Neither the warehouse adapter nor the DAO
should decide to cancel.

[CompletePicking](../assets/order_payment/app/order/application/order/complete_picking.py) loads the order, asks
it to apply the picking result and saves it. Distinguish the root's
recorded changes from the fact another context needs. For a completed, nonempty order, Payments reacts to
`OrderPicked` with the final amount. An all-items-unavailable cancellation must not start a funds reservation.
Use [durable delivery](processes.md#reliable-outward-events) and idempotent handlers for required reactions,
including stock release and funds reservation. A missed screen refresh can wait for a reread. A delivery
failure is not a payment refusal. The demo has no card refusals; see the
[separate policy example](evolution.md#move-the-trigger-reserve-funds-after-picking) for a refusal and a waiting window.

# What does “Repeat order” repeat?

Use this bookstore case when a familiar action seems to dictate the model. Borrow the questions, not the answers.

## Ask what the customer sees next

We expected two ways to place an order: checkout and repeat. One question ruled that out: **Immediately after
pressing Repeat, does the customer see a new order or their current cart?** They see the cart. Nothing has been
ordered. The comparison to make is now between repeating an order and adding products from the catalog.

Try a case where the plausible meanings give different answers. The customer ordered five copies, received
three and already has two in the cart. With ample stock today, what should the cart show?

- Five. Repeat uses the original request, not the quantity the store supplied. Keep both in order history.
- Five replaces the two already there. Adding from the catalog also sets a quantity rather than incrementing it.
- Unrelated products stay in the cart. The customer still has to check out.

Now change only today's stock. If three copies remain, the cart shows three and explains the reduction. That
answer alone could have fooled us into thinking Repeat copied the delivered quantity. Repeat the test with
ample stock to tell the rules apart. Skip discontinued and out-of-stock products and tell the customer why.

## Find out when an order starts

Leave checkout halfway through and return tomorrow. The cart survives; checkout starts over. Opening checkout
creates no draft order. The customer confirms the whole current cart. If another tab added a book before
confirmation, include it even if the screen is behind. Use current prices without asking again. The store limits
price changes to closing hours to reduce surprises; the cart does not guarantee a price.

Now add a book while the store is already reserving stock. It goes into a new cart. The old one no longer
accepts edits. Submitting the old cart again reports “Order is processing” while reservation is pending and
“Order already placed” after a successful reservation. Neither attempt creates another order.

## Move the same shortage across confirmation

Five copies are wanted and only three are available. Ask who can change the quantity at each point.

| When the shortage becomes known | What the customer sees |
| --- | --- |
| Adding or repeating | The cart takes three and reports the adjustment. No stock is reserved. |
| Before accepting checkout | No order yet. The customer must adjust the cart and confirm again. |
| Reserving stock or picking after acceptance | The store reduces the order line without asking again. History shows “5 → 3”. |

A full removal still leaves a visible line marked “Sold out”. If nothing remains to supply, the store cancels
and keeps the order in history. A zero total alone is not the reason. For a fulfilled order, the final quantity
explains [why the store moved the funds reservation](evolution.md#move-the-trigger-reserve-funds-after-picking).

## Pause before choosing a boundary

Two customers cannot both reserve the last copy. A stock reservation may briefly exist without a saved order
if the system finishes the order or releases the stock. That answer says nothing about a **closed cart** with
no order. [Pause there](domain-modeling.md#pause-the-successful-path): what can the customer see or retry before
anything fails? Then interrupt the process. Who notices and finishes it? Keep those questions open until answered.

---
name: dddkit
description: >-
  Use when designing, implementing or reviewing tactical DDD in a Python application with DDDKit.
  Locate invariant owners, model aggregates, choose persistence and events, or coordinate a business process
  with Stories. Not for generic CRUD, strategic context mapping or DDDKit release work.
license: MIT
metadata:
  author: "MaxST <mstolpasov@gmail.com>"
  tags: "python, domain-driven-design, dddkit"
---

# Tactical DDD with DDDKit

## Start from a business decision

Use the model and examples already available in the conversation or project. For a local change, follow just
one affected action and its consequences. Separate confirmed rules from assumptions and observed behavior.

Before reusing a model for a changed rule, check whether one value, status or event still answers all the
questions callers ask of it. Reuse a contrasting example from discovery if available. If the model covers
both cases, keep it. For business decisions the examples leave open, use
`domain-discovery` if available. Give it the business request and existing knowledge before reading technical
references. Use the resulting rules and examples to decide what is ready.

Working without that skill? Trace the actor's action to its outcome and vary one fact that could change it.
Consult the relevant sources. If two readings still predict different outcomes, ask the expert about that case
before implementing the affected branch. Continue independent work. Treat constraints found only in code or
tests as assumptions until supported by the requirements.

## When to proceed

For the scenario at hand, identify the expected outcome, a contrasting case, who owns the rule and what
supports it. Keep unresolved choices explicit. The conversation is enough; no separate document is required.
For discovery alone, return the model and stop. For design or review, do not edit the application.

Once the relevant behavior is settled, open the [implementation guide](references/implementation.md).
For a purely technical task with unchanged behavior, go directly to that guide. Reopen discovery if a new
business decision arises.

Record every persisted change the aggregate initiates as an [AggregateEvent](references/domain.md#record-changes-at-the-root).
Derive [domain events](references/events.md) only as needed. Choose a [delivery policy](references/processes.md#reliable-outward-events)
and [translate at context boundaries](references/structure.md#protect-the-model-at-context-boundaries).

Keep [ports narrow](references/structure.md#place-ports-beside-their-consumers). Have repositories and DAOs
explicitly inherit the protocols they implement. Mark implementations with `@override` and omit redundant base classes.

Inject a [changes handler](references/changes-handler.md#responsibility-and-lifecycle) alongside the DAO.
Use its context manager for one synchronous translation at a time. If saves can overlap, use a fresh handler per save.

## Follow the checkout example

Default to `AwaitCall` for new Stories and their nested calls. Use `Call` for a fully synchronous workflow.
Choose the runner when wiring dependencies, not by inspecting its type inside a step.

Start with [checkout from a cart](assets/order_payment/README.md#checkout-picking-and-repeat-orders): follow
`Checkout` from current offers to the atomic order and outbox write. See how the order's existence
[determines whether its source cart is still current](references/processes.md#derive-state-before-coordinating-writes).
Then trace stock reservation and picking to the payment hold, or follow
[RepeatOrder to AddToCart](references/repeat-order.md#follow-the-result-through-two-stories)
when the caller needs an immediate result. The separate [saved-draft alternative](assets/order_payment/README.md#alternative-confirm-a-saved-draft)
illustrates `ConfirmOrder`, synchronous Dishka scopes and best-effort publication.
Run either only in a fresh external copy.

## Reference index for use after the guide

Follow the guide to the relevant topic rather than loading this list up front.

- [Processes](references/processes.md), [domain](references/domain.md), [structure](references/structure.md),
  [evolution](references/evolution.md), [hot spots](references/hot-spots.md)
- [Stories](references/stories.md), [runners](references/story-runners.md),
  [Story composition versus event reactions](references/repeat-order.md), [events](references/events.md),
  [dependency injection](references/dependency-injection.md)
- [Repositories](references/repositories.md), [mapping](references/mapping.md),
  [changes handler](references/changes-handler.md)
- [API](references/dddkit-api.md), [Pydantic](references/pydantic.md), [dataclasses](references/dataclasses.md),
  [testing](references/testing.md)

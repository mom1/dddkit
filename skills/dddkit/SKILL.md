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

Record every persisted change the aggregate initiates as an [AggregateEvent](references/domain.md#record-changes-at-the-root).
Inject a [changes handler](references/changes-handler.md#responsibility-and-lifecycle) alongside the DAO.
Use its context manager for one synchronous translation at a time. If saves can overlap, use a fresh handler per save.

Default to `AwaitCall` for new Stories and their nested calls. Use `Call` for a fully synchronous workflow.
Choose the runner when wiring dependencies, not by inspecting its type inside a step.

Follow [order confirmation](assets/order_payment/README.md) with [Pydantic](references/pydantic.md)
or [dataclasses](references/dataclasses.md). Run the example only in a fresh external copy.

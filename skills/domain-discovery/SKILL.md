---
name: domain-discovery
description: >-
  Use for domain discovery, Event Storming, Knowledge Crunching and DDD domain modeling. Before designing,
  implementing or reviewing a feature that creates or changes business rules, clarify the actors, outcomes,
  terminology and invariants. Also use to investigate conflicting requirements or challenge an existing model.
license: MIT
metadata:
  author: "MaxST <mstolpasov@gmail.com>"
  tags: "domain-driven-design, event-storming, knowledge-crunching, domain-modeling, ubiquitous-language, requirements"
---

# Domain discovery

Start with the business process. What did the actor ask for, why, and what outcome would tell them it worked?
Keep a proposed solution distinct from the result it is meant to achieve. Use existing research and decisions.
If you already have a model and need to check or complete it, [refine it](references/refine.md) directly.

## Choose the next question

Find the sources for the affected context. Separate current policy, observed behavior and proposed changes.
Code and tests may repeat the same assumption. For a local change, stay with the affected decision and its
consequences. Read the reference that matches the next decision, then return to the case.

- **New workflow or feature:** start with [Event Storming](references/event-storming.md). Trace the promise to
  its recipient, then use [domain modeling](references/domain-modeling.md) to find what makes that promise true.
- **Changed rule:** start with [evolution](references/evolution.md). What could the business safely treat as
  the same before? If a new actor, wait or handoff changes who can act next, trace that part of the process
  with [Event Storming](references/event-storming.md) too.
- **Unclear vocabulary or competing specs:** use [knowledge sources](references/knowledge.md) to find who owns
  the term or policy. When two readings predict different outcomes, use [Hot Spots](references/hot-spots.md).
- **Apparently obvious design:** trace the decision behind defaults, lookups or error handling in the
  [existing model](references/domain-modeling.md#test-for-hidden-knowledge).
  If an action's name suggests its outcome, ask [what the actor sees next](references/repeat-order.md).
- **Broad or disputed scope:** consider [independent perspectives](references/parallel.md) before settling on a
  model. Investigate alone when delegation is unavailable or unnecessary.

## Trace the business process (Event Storming)

Start with a fact the actor cares about. Use the relevant part of an existing Event Storming model or walk
through the example in words. What action led to that fact? Who made the decision, and what did they know?
Contrast success with refusal or an uncertain outcome. What still exists, and what can happen next?
Follow the result to whoever uses it. Across contexts, check who owns the fact, what it means to the recipient
and when they need to see it. Keep uncertain causes and consequences open as questions.

When a process changes several business concepts, [pause between changes](references/domain-modeling.md#pause-the-successful-path).
Can the first stand while the next is still pending? Ask this separately from what happens on failure.

When requirements change, replay the same case before and after. Find the first decision whose outcome changes.
Check existing commitments and work in progress separately from new cases.

## Hand the model to refinement

Describe the decision in the actor's words: what happened, who decided, which rule applied and what remains
uncertain. Resolve gaps from available sources as you go. Use the conversation or the project's existing format;
no board, new file or separate review session is required.

Once you can walk through a concrete case, open [refinement](references/refine.md) before treating the model
as ready. Use the resulting [acceptance examples](references/acceptance-examples.md) to show what is settled.
For discovery alone, return the model and stop. If implementation was requested, pass on the settled behavior
and examples. Revisit only the affected decision if a new question changes the outcome.

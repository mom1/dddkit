# Skill bundles

Read the [repository rules](../AGENTS.md) and [maintenance checks](README.md#maintain-and-verify).

- Each product starts at `skills/<name>/SKILL.md`. Keep the English entry point portable and link every reference.
  Keep developer instructions here, outside the installed directory. No per-skill CHANGELOG.md or `metadata.version`.
- Put executable examples in `assets/`. For [order_payment](dddkit/assets/order_payment/README.md), follow
  [import boundaries](dddkit/references/structure.md#import-boundaries): relative within a layer, absolute through
  public packages across layers and contexts. Run the example only in a fresh external copy.
- [The fixture](../tests/conftest.py) copies the example for [model tests](../tests/test_skill_examples.py) and
  [runner tests](../tests/test_skill_runners.py) against the checkout. Do not pin DDDKit versions in skill metadata.
- Compare every Git file and byte with the tagged CLI installation and ZIP, including references, tests and locks.
  Reject links, environments, caches and developer instructions instead of silently omitting files. Test missing
  files as well as additions. Agent discovery and model behavior require separate checks.

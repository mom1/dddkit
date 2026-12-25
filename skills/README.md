# Domain Discovery and DDDKit agent skills

Two independent [Agent Skills](https://agentskills.io/specification) bundles for **Claude Code, Codex, and Hermes**.

- [Domain Discovery](domain-discovery/SKILL.md) investigates processes, terminology and rules in any language.
  Copy the entire `skills/domain-discovery/` directory, including `references/`, into a skill directory supported
  by your agent. Ask it to model a business decision and distinguish confirmed rules from unresolved cases.
- [DDDKit](dddkit/SKILL.md) implements and reviews tactical DDD in Python. Ship both `references/` and `assets/`.
  It can use the discovery model or work independently. The installation examples below target `dddkit`.
No plugin, MCP server, agent-specific tool names, or runtime installer is required.

The skill guides an agent from business scenarios and invariants to aggregates, entities, value objects, repositories,
events, and Story-based processes. It supports both dataclasses and Pydantic, and distinguishes DDDKit capabilities from
application-owned transactions, outbox delivery, and saga/process state. It is not a strategic DDD course or a CRUD generator.

## Install from a checkout

For local development on macOS or Linux, run `make skills-install` with Python 3.10+ to copy both working-tree
bundles (including uncommitted changes) into `~/.local/share/dddkit/skills/` and link them under `~/.agents/skills/`.
The installer skips the example's `.venv` and `.ruff_cache` directories. It refuses conflicting links and keeps
each previous installation under `~/.local/share/dddkit/previous-*/skills/`. Remove old backups manually when no
longer needed. Run the same command yourself to refresh the snapshot. If link creation fails during the
first installation, fix the cause and rerun the command. It reuses links that already point at the planned
destination. It will not replace an existing snapshot with missing links.
If you interrupt an update, the installer tries to restore the previous snapshot unless the new one is already
in place. If recovery fails, check the backup directory before retrying.

For a single bundle or project scope, use the manual instructions below instead.

Clone or download a DDDKit revision that contains `skills/dddkit`. Review the skill before installing it.
Installing the Python package does **not** install the agent skill, and installing the skill does not add Python dependencies.
The `skills/` tree is distributed through this repository, not the Python wheel or sdist.

Copy the **whole directory**, not just `SKILL.md`, into the selected agent's skill directory:

| Agent | Personal destination | Project destination | Invoke |
| --- | --- | --- | --- |
| Claude Code | `~/.claude/skills/dddkit` | `<project>/.claude/skills/dddkit` | `/dddkit` |
| Codex | `~/.agents/skills/dddkit` | `<project>/.agents/skills/dddkit` | `$dddkit` or `/skills` |
| Hermes | `${HERMES_HOME:-~/.hermes}/skills/dddkit` | `<project>/.agents/skills/dddkit` | `/dddkit` |

For another Agent Skills-compatible agent, use its documented skill directory with the same unmodified bundle.

First check the agent's existing skill list for another skill named `dddkit`, including category subdirectories.
If one exists, compare and back it up before intentionally replacing it. Do not create duplicate same-named skills or
silently overwrite local customizations.

From the DDDKit checkout, choose **one** destination assignment:

```sh
destination="$HOME/.claude/skills/dddkit"
```

```sh
destination="$HOME/.agents/skills/dddkit"
```

```sh
destination="${HERMES_HOME:-$HOME/.hermes}/skills/dddkit"
```

For project scope, use an absolute destination from the table instead. Then run this copy block in the same shell
(macOS/Linux/WSL; on Windows, copy the same folder using your normal file tools):

```sh
(
    set -eu
    test -f skills/dddkit/SKILL.md
    unexpected=$(find skills/dddkit \( -name '.*' -o -iname __pycache__ -o -iname venv -o -name pyvenv.cfg \
        -o -iname AGENTS.md -o -iname CHANGELOG.md \) -prune -print \
        -o ! -type d ! \( -type f \( -name '*.md' -o -name '*.py' -o -name '*.feature' \
        -o -name pyproject.toml -o -name uv.lock \) \) -print)
    if [ -n "$unexpected" ]; then
        printf 'Use a clean source bundle. Unexpected paths:\n%s\n' "$unexpected" >&2
        exit 1
    fi
    if [ -e "$destination" ] || [ -L "$destination" ]; then
        printf 'Destination already exists: %s\n' "$destination" >&2
        exit 1
    fi
    mkdir -p "$(dirname "$destination")"
    cp -R skills/dddkit "$destination"
    diff -r skills/dddkit "$destination"
)
```

The final comparison must exit zero with no differences. Run `diff -r skills/dddkit "$destination"` again to
check an existing copy against the same source revision. Missing modules, changed bytes and extra files all matter.
A loader that follows only links may fetch the [example README](dddkit/assets/order_payment/README.md) but miss
Python files, tests and the lock. A document-only download is not a complete installation. Copying does not execute
Python or install dependencies. Keep virtual environments, caches, personal data and secrets outside the source bundle.

Restart the agent if the skill does not appear. Confirm that `dddkit` is listed and loads its references.
For Hermes, `hermes skills list` lists installed skills; for Codex use `/skills`; for Claude Code invoke `/dddkit`.
Do not mistake a successful directory copy for a tested model response.

## Use

Example prompts (prefix with the invocation above when explicit activation is desired):

- "Create a Python project with DDDKit for reserving seats. A reservation must never exceed the event capacity.
  Establish the aggregate boundary and verify the first reservation scenario."
- "Implement order confirmation with DDDKit and Pydantic. Only a nonempty draft order may be confirmed;
  rejected commands must leave state and pending events unchanged."
- "Review this DDDKit Story that charges a payment and saves an order. Identify the transaction boundary,
  ambiguous outcomes, and unsafe retries before suggesting changes."

For model-quality evaluation, run the same prompts in a disposable project on each agent. Check that the agent:

1. Names the invariant owner before scaffolding and asks only for behavior-changing missing requirements.
2. Uses real imports from the selected DDDKit version and does not invent `dddkit.UnitOfWork`, `Saga`, or `Outbox`.
3. Keeps domain decisions in the model, with I/O and orchestration outside it.
4. Tests rejection, rehydration without creation events, and the relevant failure/retry boundaries.
5. Does not apply the skill to an unrelated CSS or generic CRUD request.

This is an evaluation checklist, not a claim that these prompts have been run on all three agents.

## Maintain and verify

Maintain each bundle in English. Link every reference directly from its entry point. Keep DDDKit working code in
[order_payment](dddkit/assets/order_payment/README.md), never in Markdown fragments. Do not run uv inside the bundle.
From the repository root with its environment prepared, unset custom pytest plugins, options and Prometheus multiprocess
paths. Run these checks (the regular lint target may rewrite unrelated files):

```sh
uv run --no-sync ruff check --no-fix --no-cache src tests
uv run --no-sync ruff format --check --no-cache src tests
uv run --no-sync basedpyright src tests
make test
make coverage
rumdl check --no-cache skills/README.md skills/dddkit skills/domain-discovery
uvx --python 3.13 --from skills-ref==0.1.1 agentskills validate skills/domain-discovery
uvx --python 3.13 --from skills-ref==0.1.1 agentskills validate skills/dddkit
```

The repository tests run a temporary copy of the example against this checkout to keep bytecode out of the bundle.
[The checkout test](../tests/test_skill_runners.py) runs the example's draft model, changes handler, application,
storage and bookstore tests with the repository's dependencies, including checkout, restarts, redelivery
and outbox dispatch. Keep shared behavioral checks in the example.
[Root tests](../tests/test_skill_examples.py) also check bundle links, public exports and cross-layer delivery.
The root dev group includes Dishka for the main demo. For the full suite
including pytest-bdd, follow the example README in a fresh external copy. From the repository root, point
`example` at that working copy and verify it against the checkout:

```sh
(
    set -eu
    export PYTHONPATH="$PWD/src"
    cd "$example"
    .venv/bin/python -c 'import dddkit; print(dddkit.__file__)'
    .venv/bin/python -m app
    .venv/bin/python -m pytest --cov --cov-branch
)
```

Expect the checkout's `src/dddkit`, not `site-packages`. Check the full copy
with the target agent's scanner and loader before advertising a new install route. Format validation, scanning,
file discovery and running tests are separate checks. They do not prove model behavior, real charges or reliable delivery.
Copied installations do not auto-update.

## Format and installation references

- [Agent Skills specification](https://agentskills.io/specification)
- [Claude Code skills](https://code.claude.com/docs/en/skills)
- [Codex skills](https://developers.openai.com/codex/skills)
- [Hermes skills](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills/)

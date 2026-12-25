# AGENTS.md

DDDKit provides dataclasses/Pydantic DDD patterns and Stories with optional metrics hooks in `src/dddkit/`.

## Context by change

Read only the entries relevant to the requested change:

- Library, API, Python packaging and root library tests: read [library instructions](src/dddkit/AGENTS.md).
- Skills, `tests/test_skill_*` and their fixtures in [conftest.py](tests/conftest.py): read
  [skill instructions](skills/AGENTS.md). For checkout API changes read both guides, even outside those directories.
- Lint or test configuration: [pyproject.toml](pyproject.toml), sections `tool.ruff`, `tool.basedpyright`,
  `tool.pytest.ini_options` and `tool.coverage`; the corresponding targets in [Makefile](Makefile).
- Releases, `tests/*.test.cjs` and PyPI checks: read [release.config.js](release.config.js),
  [product rules](.github/publishing/products.cjs), [bundle checks](.github/publishing/check-bundles.cjs) and
  [release workflow](.github/workflows/release.yml). Keep the CI, Git and PyPI permissions separate.

## Repository conventions

- Use `uv` for the repository environment. `make install` runs `uv sync --all-extras`;
  it can download dependencies and update `.venv` and `uv.lock`, so it is setup, not a read-only check.
- Apply the library's Python 3.10 and import rules to root Python tests too.
- Follow `tool.ruff` for formatting, modern type syntax, pathlib usage, complexity and Google-style docstrings.
  Keep comments/docstrings for non-obvious constraints; update related documentation and logs with the behavior.
- Tests normally belong in `tests/`. Short inline tests under `## Tests` remain supported by pytest collection;
  do not introduce a pytest runtime dependency into `src/dddkit`.
- Test behavior and failure cases, not coverage-only constructions. Model validation, immutability and serialization
  are valid contracts to test. Use existing fixtures/parametrization where useful; avoid `assert False`.
- Fix type errors; use a narrow `# pyright: ignore[code]` with a reason only when necessary.
  Broad rule suppression, lower quality thresholds or new coverage exclusions require approval.
- If a commit is authorized, use gitmoji. Each product has its own version and release notes.

## Verification and local iteration

The current Python tests use local objects, mocks, in-memory SQLite and process-local metric registries.
The skill tests import executable example modules. These are not sandboxed tests:
pytest plugins, inherited environment and changed example code can introduce other effects.
For test runs, keep `PROMETHEUS_MULTIPROC_DIR` and `prometheus_multiproc_dir` unset in the child process;
otherwise the metrics dependency can write to that directory. Do not inherit extra `PYTEST_PLUGINS`/`PYTEST_ADDOPTS`
without checking them. If a test needs credentials, external services or non-disposable data, stop and agree isolation.

When implementation is authorized, run focused tests, fix failures caused by the requested change and rerun them
without asking at every iteration. Report unrelated failures rather than broadening the change or weakening checks.
Normal pytest/coverage runs create caches, temporary files and reports; do not use them unchanged for a no-write review.

- Code, tests, dependencies or verification configuration: lint/type checks, then `make test` and `make coverage`.
  Require zero lint/type errors, zero test failures/warnings
  and 100% line/branch coverage under the existing exclusions.

- `make lint` runs Ruff with `fix = true` and `unsafe-fixes = true` across `src` and `tests`.
  To preserve a shared or read-only tree, use the same checks without autofixes (an already prepared environment):

  ```sh
  uv run --no-sync --offline --no-cache ruff check --no-fix --no-cache src tests
  uv run --no-sync --offline --no-cache ruff format --check --no-cache src tests
  PYTHONDONTWRITEBYTECODE=1 uv run --no-sync --offline --no-cache basedpyright --stats src tests
  ```

  This replaces the mutating lint target, not its checks. Apply fixes only within the authorized scope.
  `make format` and pre-commit hooks also modify files; they are not read-only validation commands.

- Focused example: `uv run pytest -s tests/dataclasses/test_dataclasses_events.py`.
  `make coverage` currently selects only `tests/`; if adding/changing inline tests, run its pytest command
  without the positional `tests` argument so configured collection includes both `src/` and `tests/`.
  Its `make test-db` call is currently a no-op, not evidence of a disposable database.

- Packaging or release changes: also run `make build`; require CI's Python matrix before release.
  Building is not publishing. Run `node --test --test-isolation=none tests/*.test.cjs` with the release workflow's
  dependencies in an isolated environment. Use disposable local Git remotes only for approved release rehearsals.

- Prose/links only, with executable examples, configuration and test inputs unchanged: review the text diff,
  check link targets/sections and commands against their source, and run `rumdl check --no-cache <changed.md>`
  without `--fix`. For untracked documents, inspect their contents directly; `git diff` will not include them.
  No Python suite/build is needed. Changes to executable Markdown examples take the code/test verification path.

## Approval boundaries

- Authorization to edit covers only the requested working-tree changes and the local verification above.
  Preserve existing staged, unstaged and untracked work. Git-index/history changes, commits, tags, push,
  publications and destructive operations require explicit approval; read-only Git inspection does not.
- Production access and using real credentials/data require separate approval. New external test dependencies,
  global tool installs and dependency upgrades are not implied by permission to fix a test.

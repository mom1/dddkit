# Python library

Read the [repository rules](../../AGENTS.md) for approvals, test isolation and quality gates.

- Before changing public behavior, read the module, package exports and matching tests. Update
  [Usage](../../README.md#usage) or [Prometheus Integration](../../README.md#prometheus-integration).
  State compatibility impact; adding a compatibility shim requires approval.
- Preserve Python 3.10 compatibility across the [CI matrix](../../.github/workflows/ci.yml).
  Import `override` and `TypedDict` from `typing_extensions`. Do not import `enum.StrEnum` unconditionally.
- Use `from __future__ import annotations` in new typed modules and absolute imports for new imports.
  Existing relative imports are not a reason for an unrelated rewrite.
- Keep pytest out of runtime dependencies. Prefer `tests/`; short inline tests under `## Tests` are collected too.
  Cover model validation, immutability and serialization where these are contractual. When changing inline tests,
  also run the coverage command in the [Makefile](../../Makefile) without the positional `tests` argument.
- For dependencies and builds inspect `[project]`, extras, `build-system`, Hatch and uv-dynamic-versioning in
  [pyproject.toml](../../pyproject.toml). Run `make build` and inspect wheel and sdist: library releases use only
  `vX.Y.Z`; neither distribution may contain `skills/` or developer instructions.

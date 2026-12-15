# Coding standards

Phase 0 follows [ADR-001](../design-docs/adr-001-phase-0-language.md) and the [engineering spec](../design-docs/phase-0-engineering-spec.md). Use UTF-8, final newlines, four-space Python indentation, Ruff (100 columns) and strict mypy. Choose [focused checks](testing-guide.md) for the change.

- Use PascalCase for Python types, snake_case for modules/functions/variables, and UPPER_SNAKE_CASE for constants. Mirror domain concepts; explicitly map external JSON field names to internal names.
- Type public contracts and domain logic; use dataclass records and Protocol ports with strict type checks. Validate external dictionaries at boundaries; do not pass unvalidated model output through the core.
- Keep domain contracts independent of FFmpeg, SQLite, model SDKs, and the future UI. Make dependencies point toward domain/application contracts.
- Validate external input and file paths at the boundary. Pass structured arguments to FFmpeg and database APIs; never assemble untrusted shell or SQL text.
- Emit structured, useful diagnostics without secrets or raw user media. Include the operation, media identifier, model/provider, timing, and failure reason where relevant.
- Keep new functions within 80 lines. Split by responsibility. Repeated hardening of the same path calls for checking the original failure and whether an existing boundary already covers it. At five hardening commits to a file in a day, stop that loop and record the debt. Continue independent work.
- For project-produced JSON use schema version and one whole-file hash. Reuse `infrastructure/local_files.py`. Reserve additional field-level defenses for paid calls, ledgers and evidence. Keep required checks at external and persistence boundaries.
- End a pilot with a one-page ADR naming the winner. Remove losing implementations in the same change and retain read access to paid results.
- Version prompt text and output schemas, and include the version in each stored analysis record.

`tests/test_architecture.py` checks static package imports, including relative and package alias imports. This is an import guard, not a complete sandbox; avoid dynamic import workarounds and review new dependencies.

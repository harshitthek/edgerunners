# Changelog

## Unreleased

- **Added** Gated Issue turns and owner smoke runs. Checked state history before publishing, repaired interrupted Issue feedback from receipts and limited Discord alerts to new highlights. Live play remains disabled.
- **Fixed** Resolved temporary directory aliases in CLI tests and the offline example. Isolated the mocked Discord redirect test from system certificate loading.
- **Added** Prepared offline turns with `init`, `play` and `render`. Added a separate Discord highlight sender and required CLI and mocked delivery tests.
- **Added** Rendered offline boards, Hall of Fame archives and original SVG scenes. Added a 28-scene gallery and required rendering tests in source checks.
- **Fixed** Checked gallery destinations before replacing files, clarified the background comparison and fixed tests under symlinked temporary directories.
- **Added** Offline Phase 1 engine, explicit atomic saves, validation and replay tests, balance harness and required game-module enforcement in source checks.
- **Fixed** Rejected saves with missing kills or overlapping runs and made replay tests catch missing moves.
- **Added** Defined the shared tower, turn rules, save format and recovery procedure for the Phase 0 design.
- **Added** Set up contributor checks for documentation, developer tools and per-commit changelog entries.
- **Added** Enabled private security reports and documented where players can get help.
- **Changed** Separated read-only source CI from the planned player-triggered workflow.
- **Fixed** Corrected list numbering and made the required space after `[run]` explicit.

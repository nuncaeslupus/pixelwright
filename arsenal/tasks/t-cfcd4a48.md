---
id: t-cfcd4a48
title: "Decide: remove or wire up the code nothing uses"
label: "unused code decision"
priority: 5
requires: [access:human]
tags: [REVIEW, RETHINK]
---

Nothing in the package imports these; only tests do:

- `io/aseprite.py` (519 lines, a full .aseprite reader and writer).
- 14 of the 17 checks: all of `core/checks/batch_c.py`, plus `check_palette`, `check_grid`, `check_pillow`, `check_value_groups`, `check_focal_contrast`. `flow.run_checks` runs orphans, line-runs and banding only, so an off-palette pixel is never reported.
- `schema.py` formats of the old model, `read_ramps`/`write_ramps`, `fixtures/cases.py`, `fixtures/bench.py`, and `pw migrate` for M0-M3 workspaces.

Options: delete them (about 1,500 lines and their tests), or wire the useful checks into `run_checks` with per-kind defaults. Needs Ivan's decision.

Found in the 25 Dec 2026 error review of main at daa474d.

## Acceptance gate

Ivan decides; the chosen option becomes its own task.

```bash
make check
```

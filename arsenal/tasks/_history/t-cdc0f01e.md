---
id: t-cdc0f01e
title: "Record provider cost as soon as the call returns"
label: "ledger misses failed runs"
priority: 5
tags: [REVIEW, PROVIDERS]
status: merged
---

In `generate.generate` and `generate.repaint` (src/pixelwright/generate.py) `Ledger.record` runs after normalise, checks and `propose_fix`. If any of them raises, the money is spent but `cost.jsonl` has no row, and the monthly budget guard undercounts. The adapters that make one call per image (gemini, pixellab) also lose every paid image when a later call of the same request fails.

Wanted: the row is written right after `pv.run` returns; partial results of an n>1 request are kept and costed.

Found in the 25 Dec 2026 error review of main at daa474d.

## Acceptance gate

```bash
uv run pytest -q tests/cli/test_generate.py -k test_cost_recorded_when_normalise_fails
make check
```

## Tests
Write `test_cost_recorded_when_normalise_fails` failing first.

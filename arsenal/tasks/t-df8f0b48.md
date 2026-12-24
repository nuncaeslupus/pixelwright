---
id: t-df8f0b48
title: "T95: Check defaults with classics"
label: "T95: check defaults with classics"
priority: 5
deps: [t-60728e4f, t-0fb058f6]
tags: [m8]
touches: [src/pixelwright/style.py, src/pixelwright/core/]
---

Defaults: check palette, ramps, checks and `default` style against those numbers and correct them. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `defaults_reviewed_pct == 100`.

```bash
make check
uv run pytest tests/core/checks/test_classic_statistics.py -q
```

## Tests
`test_checks_classic_statistics_not_flagged` in `tests/core/checks/test_classic_statistics.py`: synthetic images with the measured statistics raise no false warning

## Location
core

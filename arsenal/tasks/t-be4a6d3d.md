---
id: t-be4a6d3d
title: "T95: Check defaults with classics"
label: "T95: check defaults with classics"
priority: 5
deps: [t-f87e46b3, t-693b533f]
tags: [m8]
touches: [src/pixelwright/style.py]
---

Defaults: check palette, ramps, checks and `default` style against those numbers and correct them. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `defaults_reviewed_pct == 100`.

```bash
make check
uv run pytest tests/core/test_checks.py -q
```

## Tests
`test_checks_classic_statistics_not_flagged` in `tests/core/test_checks.py`: synthetic images with the measured statistics raise no false warning

## Location
core

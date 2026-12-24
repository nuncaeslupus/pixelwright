---
id: t-b37cb51a
title: "T87: Finish and light"
label: "T87: finish and light"
priority: 1
deps: [t-dccb5189]
tags: [m8]
---

Phase 5: icons, light by groups, palette with lit and shaded steps, ramps file. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `mean_delta_e <= 1.0`.

```bash
make check
uv run pytest tests/guided/test_finish.py -q
```

## Tests
`test_finish_tavern_matches_approved` in `tests/guided/test_finish.py`: matches the approved still with at most 256 colours

## Location
guided

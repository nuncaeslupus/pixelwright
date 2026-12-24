---
id: t-db42dea6
title: "T96: Village square scene"
label: "T96: village square scene"
priority: 1
deps: [t-36413b43, t-23fb0950, t-df8f0b48]
requires: [human:gate]
tags: [m8]
touches: [scenes/]
---

Square: village square at dusk, brief, simple views, model, review, painting by the owner, build. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `code_changes == 0`.

```bash
make check
uv run pytest tests/guided/test_square.py -q
```

## Tests
owner compares it with the tavern; `test_square_builds_from_settings` in `tests/guided/test_square.py`: builds with settings only

## Location
scenes

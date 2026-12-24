---
id: t-b34cdb0c
title: "T83: Freeze the tavern"
label: "T83: freeze the tavern"
priority: 10
tags: [m8]
---

Freeze the tavern: model, painting, maps, output of each phase, lessons. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `fixture_mb <= 8`.

```bash
make check
uv run pytest tests/guided/test_fixture.py -q
```

## Tests
`test_tavern_fixture_complete_loads` in `tests/guided/test_fixture.py`: every file of the contract is there and opens

## Location
tests

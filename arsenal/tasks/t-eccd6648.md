---
id: t-eccd6648
title: "T83: Freeze the tavern"
label: "T83: freeze the tavern"
priority: 10
tags: [m8]
touches: [tests/fixtures/guided/]
---

Freeze the tavern: model, painting, maps, output of each phase, lessons. Source: the owner's project files, folder `3d-taberna/`: painting `gemini/14-geometria-v5.jpg`, maps `masks-v5/`, scripts and approved still in `equilibrio-v16/` (`16-luz3-320.png`). Other versions there are history.. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `fixture_mb <= 8`.

```bash
make check
uv run pytest tests/guided/test_fixture.py -q
```

## Tests
`test_tavern_fixture_complete_loads` in `tests/guided/test_fixture.py`: every file of the contract is there and opens; `test_tavern_fixture_is_the_approved_one`: the still and the painting have the recorded checksums

## Location
tests

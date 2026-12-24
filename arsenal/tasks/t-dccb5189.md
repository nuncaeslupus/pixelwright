---
id: t-dccb5189
title: "T86: Pixel plan"
label: "T86: pixel plan"
priority: 1
deps: [t-e180425f]
tags: [m8]
---

Phase 4: the pixel plan by roles, with its picture. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `mean_delta_e <= 1.0`.

```bash
make check
uv run pytest tests/guided/test_pixels.py -q
```

## Tests
`test_pixels_tavern_matches_frozen` in `tests/guided/test_pixels.py`: same picture as the prototype; `test_pixels_no_object_names_in_src`: rules never use a name

## Location
guided

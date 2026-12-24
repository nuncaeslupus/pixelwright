---
id: t-63b32cdb
title: "T86: Pixel plan"
label: "T86: pixel plan"
priority: 1
deps: [t-f47c1ea7]
tags: [m8]
status: merged
touches: [src/pixelwright/cli/scene_commands.py, src/pixelwright/guided/pixels.py]
---

Phase 4: the pixel plan by roles, with its picture, and `pw scene pixels`. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `mean_delta_e <= 1.0`.

```bash
make check
uv run pytest tests/guided/test_pixels.py -q
```

## Tests
`test_pixels_tavern_matches_frozen` in `tests/guided/test_pixels.py`: same picture as the prototype, with at most 1 % of the pixels over 5; `test_shifted_painting_names_the_object`: when the painting moves an object away from the 3D, the command warns with its name; `test_pixels_no_object_names_in_src`: rules never use a name

## Location
guided

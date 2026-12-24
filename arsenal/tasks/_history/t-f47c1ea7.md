---
id: t-f47c1ea7
title: "T84: Maps contract"
label: "T84: maps contract"
priority: 5
deps: [t-80bfd933]
tags: [m8]
status: merged
touches: [pyproject.toml, src/pixelwright/scene.py, src/pixelwright/guided/maps.py]
---

Maps contract: reader and checks; scene files with `[guided]` need no `[[background]]`; the frozen maps follow the contract. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `bad_maps_refused == 6`.

```bash
make check
uv run pytest tests/guided/test_maps.py -q
```

## Tests
`test_maps_missing_array_names_it` in `tests/guided/test_maps.py`: each of six broken folders is refused by a message naming the fault; `test_guided_scene_without_background_loads`: such a file loads with the defaults; `test_pw_works_without_scene3d_extra`: with `scipy` and `cv2` blocked, `pw` still starts and says which extra is missing

## Location
guided

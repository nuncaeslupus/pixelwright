---
id: t-569aca5e
title: "T89: Scene build command"
label: "T89: scene build command"
priority: 5
deps: [t-5800022e]
tags: [m8]
touches: [src/pixelwright/cli/scene_commands.py, src/pixelwright/guided/build.py]
---

`pw scene build`, restart points and `review.html`. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `build_seconds <= 60`.

```bash
make check
uv run pytest tests/guided/test_build.py -q
```

## Tests
`test_build_light_change_keeps_plan` in `tests/guided/test_build.py`: a new light setting leaves the files of phases 2 and 4 identical and takes at most 15 s

## Location
guided

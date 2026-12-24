---
id: t-b70dfc83
title: "T92: Light in the prompt"
label: "T92: light in the prompt"
priority: 5
deps: [t-c3253708]
requires: [human:gate]
tags: [m8]
status: merged
touches: [src/pixelwright/cli/scene_commands.py, src/pixelwright/guided/prompt.py]
---

Lit prompt: lights and their shadows, plus the lit render; compare on the tavern. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): owner picks between plain and lit render.

```bash
make check
uv run pytest tests/guided/test_prompt.py -q
```

## Tests
`test_prompt_lists_lights_by_strength` in `tests/guided/test_prompt.py`: lights appear strongest first, each with where its shadow falls

## Location
guided

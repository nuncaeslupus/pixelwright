---
id: t-cef8594b
title: "T90: Coherence review"
label: "T90: coherence review"
priority: 1
deps: [t-844afe4f]
tags: [m8]
touches: [src/pixelwright/cli/scene_commands.py]
---

Review: brief, `check3d`, checklist, waivers. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `planted_faults_found >= 7`.

```bash
make check
uv run pytest tests/guided/test_check3d.py -q
```

## Tests
`test_check3d_planted_faults_reported` in `tests/guided/test_check3d.py`: a model with seven planted faults (thin rail, hidden icon, narrow passage, blocked door, low ceiling, floating jug, unwaived item) reports all

## Location
guided

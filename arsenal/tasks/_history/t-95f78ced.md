---
id: t-95f78ced
title: "T88: Export for an engine"
label: "T88: export for an engine"
priority: 5
deps: [t-067e0a84]
tags: [m8]
status: merged
touches: [src/pixelwright/cli/scene_commands.py, src/pixelwright/scene_layers.py, src/pixelwright/guided/export.py]
---

Phase 6: export for an engine, manifest, preview, light masks (several per group when the maps have them), masks from the 3D in scene layers, and `pw scene export`. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `new_colours == 0`.

```bash
make check
uv run pytest tests/guided/test_export.py -q
```

## Tests
`test_export_frames_use_still_palette` in `tests/guided/test_export.py`: no preview frame adds a colour

## Location
guided

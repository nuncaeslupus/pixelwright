---
id: t-4a4e3d1f
title: "Make the folder scan safe"
label: "folder scan safety"
priority: 5
tags: [REVIEW, APP]
status: merged
---

`flow.scan` / `flow.ingest` (src/pixelwright/flow.py), called by the app every 3 s:

- A folder under `assets/` whose name is not kebab-case (`My Sprites`) raises in `Asset.create`; the whole scan fails on every tick, the page ignores the error, and folders after it are never read. Reproduced.
- A file still being written is copied and then deleted (`move=True`): the input can be lost or cut short.
- `ingest` swallows every normalise error; the asset stays in Processing with no reason shown and no retry in the app.

Wanted: bad folder names are skipped with a visible message; a file is taken only when its size has stopped changing, and removed only after the copy is verified; the failure reason is kept on the asset.

Found in the 25 Dec 2026 error review of main at daa474d.

## Acceptance gate

```bash
uv run pytest -q tests/test_generate_v2.py tests/test_app_api.py -k test_scan_
make check
```

## Tests
Write `test_scan_` failing first.

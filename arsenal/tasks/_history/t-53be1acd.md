---
id: t-53be1acd
title: "Make undo and redo follow the real order of changes"
label: "undo redo order"
priority: 5
tags: [REVIEW, FABLE]
status: merged
---

`IssueLog.undo/redo` (src/pixelwright/issues.py):

- After undo, a new accept, and undo again, `redo` brings back the older undone group first. Reproduced: all three fixes end as accepted while the picture lacks one of them.
- Undo and redo copy a whole earlier version, so a version added in between (a hand edit, a normalise) is dropped from the current picture without a word.
- With `keep_all_versions = false`, `Asset.finish` prunes versions that fixes and undo groups still name, and undo then fails.

Wanted: a new accept clears the redo stack; undo refuses, or says so, when the latest version is not the one the group wrote; prune keeps versions the log still needs.

Found in the 25 Dec 2026 error review of main at daa474d.

## Acceptance gate

```bash
uv run pytest -q tests/test_issues.py -k test_redo_after_new_accept
make check
```

## Tests
Write `test_redo_after_new_accept` failing first.

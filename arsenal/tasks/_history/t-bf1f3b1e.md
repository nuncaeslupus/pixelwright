---
id: t-bf1f3b1e
title: "T94: Measure the classics"
label: "T94: measure the classics"
priority: 5
tags: [m8]
status: merged
touches: [benchmarks/classics.py]
---

Classics: script to measure them, and a table per game. Screens come from room maps that players have published, 1990 to 1996, 256 colours; a screen with more colours than that was altered and is left out. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): `screens_measured >= 200`.

```bash
make check
uv run pytest tests/bench/test_classics.py -q
```

## Tests
`test_measure_known_image_gives_known_numbers` in `tests/bench/test_classics.py`: a drawn image with two known ramps gives their length and contrast; image output inside the repository is refused; `test_classics_report_covers_enough`: the published numbers in `docs/benchmarks/classics-2026-12.json` cover at least 200 screens

## Location
benchmarks

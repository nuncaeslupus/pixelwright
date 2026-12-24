---
id: t-1f5f4dea
title: "T98: Test another agent"
label: "T98: test another agent"
priority: 10
deps: [t-728a3339]
requires: [human:gate]
tags: [m8]
touches: [docs/benchmarks/]
---

Other agent: one that is not Claude builds the tavern from the guide on the owner's computer. Contract: `status/m8/spec.md` section 5; context: `status/m8/plan.md`.

## Acceptance gate
Gate metric (from the plan): owner decides whether the app stays.

The owner judges the result.

```bash
make check
```

## Tests
none (manual)

## Location
docs

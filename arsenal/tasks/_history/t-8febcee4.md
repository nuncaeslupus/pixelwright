---
id: t-8febcee4
title: "Decide: what a repeated generate without a seed returns"
label: "cache and seed rule"
priority: 10
requires: [access:human]
tags: [REVIEW, RETHINK]
status: merged
---

The provider cache keys on the request, and a request without `--seed` hashes the same every time (ComfyUI also gets seed 0), so asking again for the same prompt returns the same picture; with gpt-image, which has no seed, there is no way to get another. The guide documents this as free repeats. Idea: without `--seed`, pick a random seed, report it, and cache under it. Needs Ivan's decision.

Found in the 25 Dec 2026 error review of main at daa474d.

## Acceptance gate

Ivan decides; the chosen option becomes its own task.

```bash
make check
```

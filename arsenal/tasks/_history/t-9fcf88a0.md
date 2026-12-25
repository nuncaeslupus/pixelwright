---
id: t-9fcf88a0
title: "Make the snap median filter use less memory"
label: "snap median memory"
priority: 10
tags: [REVIEW, PERF]
status: merged
---

`core/snap._median3` stacks nine float64 copies of the picture and takes `np.median` over them: about 0.9 GB for a 2752x1536 input, plus what the median itself copies, and `snap` calls it up to twice. A provider picture of that size is normal.

Wanted: the same result with a fraction of the memory (for example `scipy.ndimage.median_filter` per channel with `mode="nearest"`, or float32 in strips). Keep the output identical on the snap fixtures.

Found in the 25 Dec 2026 error review of main at daa474d (second pass).

## Acceptance gate

```bash
uv run pytest -q tests -k test_median3_matches_reference
make check
```

## Tests
Write `test_median3_matches_reference` failing first.

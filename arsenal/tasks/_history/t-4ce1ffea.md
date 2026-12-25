---
id: t-4ce1ffea
title: "Decide: who may act as the person"
label: "person role in cli"
priority: 10
requires: [access:human]
tags: [REVIEW, RETHINK]
status: merged
---

`pw fix accept`, `pw issues reject` and `pw finish` default to `--by person`, and the same tools are open over MCP, so an AI session can accept its own fixes and finish an asset. If the person is meant to decide, the CLI/MCP side needs a rule (e.g. MCP calls are always `ai`, and accept by `ai` is refused or marked). Needs Ivan's decision.

Found in the 25 Dec 2026 error review of main at daa474d.

## Acceptance gate

Ivan decides; the chosen option becomes its own task.

```bash
make check
```

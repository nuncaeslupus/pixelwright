# Scenes guided by a 3D model — Specification (annotated edition)

> Generated 2026-12-23. This is the document with a **note slot** after every section that has text of its own. Read it in any Markdown app. To annotate, replace the `_(your notes…)_` placeholder under any section. When done, send the file back — notes are acted on.

---

# Spec

## Preamble & scope

**Date**: 2026-12-24
**Ticket / PR**: none yet
**Author**: nuncaeslupus, with Claude
**Revision**: 1
**Status**: draft
**Revision log**:
- r1: first draft

<!-- -->

> **✎ Notes** · `SPEC · intro`
> _(your notes here — replace this line)_

## §1 Problem statement

Reducing a painting to 320x180 loses what makes pixel art readable: a table leg becomes
two or three uneven pixels, a railing steps irregularly, small props turn into blobs. The
reducer cannot fix this, because it does not know what each pixel is. A prototype found a way
that works. The scene is first built as a simple 3D model, an image model paints over its
render, and the 3D then tells the reducer which object, distance, direction and light every
pixel has. The owner approved the look on one tavern and asked for it to become a part of
pixelwright, with phases that can each be adjusted.

Today that prototype is about 1,300 lines of loose scripts outside the repository. They have
no tests, no versions beyond hand-made copies, paths fixed to one machine, and rules that name
objects of that one tavern ("settle", "stool"). It cannot be trusted on a second scene.

**Success criteria (measurable)**

- [ ] The approved tavern is reproduced: against the approved still, `mean_delta_e <= 1.0` and
  `pixels_with_delta_e_over_5 <= 1 %`.
- [ ] `colours <= 256`, and `pw check` flags 0 issues on that still.
- [ ] One command builds a scene from its maps and painting in `<= 60 s` on 4 CPU cores,
  with no GPU.
- [ ] Changing only the light settings rebuilds in `<= 15 s`, and the output of the earlier
  phases stays byte-identical.
- [ ] `grep` finds 0 names of scene objects in `src/`: rules use roles (section 4), never
  the name of a piece of furniture.
- [ ] A second, different scene (an exterior) is built by editing its settings only,
  `code_changes = 0`. The owner judges the result side by side with the tavern.
- [ ] `paid_calls = 0`: no phase calls a paid service.

<!-- -->

> **✎ Notes** · `SPEC §1`
> _(your notes here — replace this line)_

## §2 Systems & Impact

### The phases

```drawspec
{"version": 1, "kind": "flow",
 "nodes": [
  {"id": "model", "text": "1 Scene model\nBlender script", "role": "start"},
  {"id": "maps", "text": "2 Maps\nobject, distance, direction, light"},
  {"id": "paint", "text": "3 Painting\nany image model"},
  {"id": "pixels", "text": "4 Pixel plan\n320x180"},
  {"id": "finish", "text": "5 Finish\nicons, light, palette"},
  {"id": "export", "text": "6 Export\nstill, flames, light masks", "role": "terminal"}
 ],
 "edges": [
  {"from": "model", "to": "maps"},
  {"from": "model", "to": "paint"},
  {"from": "maps", "to": "pixels"},
  {"from": "paint", "to": "pixels"},
  {"from": "pixels", "to": "finish"},
  {"from": "maps", "to": "finish"},
  {"from": "finish", "to": "export"}
 ]}
```

| Phase | What it does | What can be adjusted | Who does it |
|---|---|---|---|
| 1 Scene model | Geometry at real sizes, camera, lamps | Everything: it is the scene | Claude writes it, the owner judges it |
| 2 Maps | Renders object numbers, distance, direction, and each kind of light alone | Which lights are grouped | Script |
| 3 Painting | Colour and texture over the plain render | The prompt | Image model, run by the owner or by `pw generate` |
| 4 Pixel plan | One owner per pixel, straight thin parts, stones with volume, even contrast | Contrast, joints, outlines, importance of an object | Script |
| 5 Finish | Small props as icons, relighting, 256 colours | Weight of each light, darkness, tint | Script |
| 6 Export | Background, flames, light masks for the engine; a GIF as preview | Flicker | Script |

<!-- -->

> **✎ Notes** · `SPEC › The phases`
> _(your notes here — replace this line)_

### Affected systems

| System | Type | Role | Needs changes? | Impact | Severity |
|--------|------|------|----------------|--------|----------|
| `scene.py`, `scenes/<name>.toml` | Primary | Holds the settings of a scene | Yes | New optional `[guided]` tables; scenes without them behave as today | Med |
| New `src/pixelwright/guided/` | Primary | Phases 2 to 5 | Yes | New code, ported from the prototype | High |
| `pw scene` commands and the MCP registry | Primary | How a person or an agent runs it | Yes | New subcommands, same result envelope | Med |
| `scene_layers.py` | Dependent | Exports flames, light masks and manifest | Yes | Accepts masks from the 3D instead of guessing them from a point and a width | Med |
| `core/quantize.py` | Dependent | Palette | Yes | Keeps rare colours, a known gap in palette discovery | Med |
| `flow.py` | Dependent | Reduces a painting without 3D | No | Used as the first step of phase 4; behaviour unchanged | Low |
| Blender | External tool | Phases 1 and 2 | No | Runs as a separate program, never imported by pixelwright | Low |
| Desktop app | UI | Shows assets | No | Shows the result like any other image; a screen for the phases is later work | Low |

**Risk of inaction**: the approved look exists only as files on a shared folder. One careless
edit loses it, and every new scene would copy and patch the scripts again.

<!-- -->

> **✎ Notes** · `SPEC › Affected systems`
> _(your notes here — replace this line)_

## §3 Options

### Option A: Commit the scripts as an example (Conservative)

- **Description**: copy the prototype into `examples/`, with a page that explains how to run it.
- **Scope**: new files only.
- **Effort**: Small
- **Tradeoffs**: safe in a day, and versioned. The tavern's names and paths stay in the rules,
  there are no tests, and a second scene means editing code.
- **Compatibility**: full.

<!-- -->

> **✎ Notes** · `SPEC › Option A: Commit the scripts as an example (Conservative)`
> _(your notes here — replace this line)_

### Option B: A guided route inside pixelwright (Recommended)

- **Description**: phases 2 to 6 become part of `pw scene`. Settings live in the scene file,
  each phase keeps its output, and the rules work on roles that the scene model assigns.
- **Scope**: new `guided/` package, `scene.py`, `scene_layers.py`, `quantize.py`, commands,
  one guide, tests.
- **Effort**: Large
- **Tradeoffs**: reuses the project folder, palettes, checks and engine export that exist. The
  port must be proven not to change the approved look, and needs `scipy`.
- **Compatibility**: additive. Existing scenes, assets and commands do not change.

<!-- -->

> **✎ Notes** · `SPEC › Option B: A guided route inside pixelwright (Recommended)`
> _(your notes here — replace this line)_

### Option C: A separate tool that uses pixelwright

- **Description**: a new repository for the 3D route; pixelwright stays a converter.
- **Scope**: new repository, packaging, continuous integration.
- **Effort**: Large
- **Tradeoffs**: pixelwright stays small. Two tools would share the palette, checks, scene file
  and export, and every change would need two releases. It also contradicts the earlier decision
  that pixelwright holds the whole route from image to game.
- **Compatibility**: full.

<!-- -->

> **✎ Notes** · `SPEC › Option C: A separate tool that uses pixelwright`
> _(your notes here — replace this line)_

### Comparison

| | Option A | Option B | Option C |
|---|---|---|---|
| Effort | Small | Large | Large |
| Risk | Low now, high at the second scene | Medium, bounded by the comparison with the approved still | Medium |
| Completeness | Low | High | High |
| Compatibility | Full | Additive | Full |
| Maintenance | Grows with each scene | One place | Two places |

<!-- -->

> **✎ Notes** · `SPEC › Comparison`
> _(your notes here — replace this line)_

## §4 Recommendation

**Recommended option**: Option B. It is the only one where a second scene needs settings and
not code, and most of what it needs around it already exists.

**Immediate next action**: after approval, `design` writes the task plan. Its first task
freezes the approved tavern as test data, so that every later step is measured against it.

<!-- -->

> **✎ Notes** · `SPEC §4`
> _(your notes here — replace this line)_

### Decisions

- **D-M8-1 The maps are a contract.** Phase 2 writes a `maps/` folder: one compressed array file
  (object number, distance, direction, one layer per light group) and one `objects.json`. Any 3D
  program that writes them will do. Blender is the first, and pixelwright never imports it.
- **D-M8-2 Roles, not names.** The scene model gives each object a role, a material and a group.
  Rules only read these. First set of roles: `plain`, `thin` (rails, legs, ropes), `stone`,
  `board`, `prop`, `flame`, `candle`, `glass`, `icon`. An unknown role behaves as `plain`.
- **D-M8-3 Importance.** An object may carry an importance from 0 to 1. What the adventure needs
  gets more definition and never sinks into the dark.
- **D-M8-4 Settings per phase, in the scene file.** Tables `[guided.pixels]`, `[guided.finish]`,
  `[guided.light]` and `[guided.preview]`. The approved tavern values are the defaults. A scene
  file only lists what it changes.
- **D-M8-5 Each phase keeps its output.** `pw scene build <name>` runs only what changed;
  `--from <phase>` forces a restart point. Any phase can be looked at and corrected by hand.
- **D-M8-6 Few settings in the open.** The prototype has about 35 numbers for phase 4. The scene
  file documents the ones that were really used to steer the look (contrast, joint darkness,
  outline, prop definition); the rest stay as named constants.
- **D-M8-7 Light is relit, then exported.** Phase 5 sets the still light from weights for each
  light group. The living flicker belongs to the engine: phase 6 gives it one mask per light
  group, made from the 3D. The GIF is a preview and does not aim to be final.
- **D-M8-8 Icons.** Props too small to survive a reduction (a beer mug) are drawn from a small
  set of shapes in their painted colours. The set starts with candle and mug.
- **D-M8-9 The scene check comes first.** Before painting, `pw scene check3d` reports parts
  thinner than two pixels, hidden objects and the free width of passages. Fixing the model costs
  a minute; fixing it after the painting costs a new painting.
- **D-M8-10 The tavern is content.** The scene model belongs to the game. pixelwright keeps only
  what its tests need.

<!-- -->

> **✎ Notes** · `SPEC › Decisions`
> _(your notes here — replace this line)_

### Out of scope

- Final animation of light, smoke, water or characters.
- A screen in the desktop app for the phases.
- Building the 3D model automatically from a text.
- Scrolling scenes wider than one screen.

<!-- -->

> **✎ Notes** · `SPEC › Out of scope`
> _(your notes here — replace this line)_

### Open questions

Each has a default, used if there is no note about it.

- **Q1 Test data.** Can the tavern painting and its maps be committed (about 5 MB)? The
  repository is meant to become public. Default: yes, as with the five earlier taverns. The
  alternative is a small invented room, which cannot prove that the approved look survives.
- **Q2 Where the tavern model lives.** Default: it stays in the shared project folder until
  the game has its own repository.
- **Q3 Second scene.** Default: a village square at dusk, because it has open sky, foliage and no
  walls, which the tavern never tested.

<!-- -->

> **✎ Notes** · `SPEC › Open questions`
> _(your notes here — replace this line)_


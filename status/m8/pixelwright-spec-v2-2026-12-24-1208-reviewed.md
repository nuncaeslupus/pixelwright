# Scenes guided by a 3D model — Specification

> Reviewed copy of the specification: the document as reviewed, with 12 notes under the sections they are about. Generated 2026-12-24. The annotatable version is [`pixelwright-spec-v2-2026-12-24-1208-reviewed.html`](pixelwright-spec-v2-2026-12-24-1208-reviewed.html).

## Preamble & scope

**Date**: 2026-12-24
**Ticket / PR**: none yet
**Author**: nuncaeslupus, with Claude
**Revision**: 2
**Status**: draft
**Revision log**:
- r1: first draft
- r2: the owner decided that the tavern is a test, not part of the game; D-M8-10 changed, two questions closed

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

## §2 Systems & Impact

### The phases

![diagram](pixelwright-spec-v2-2026-12-24-1208-reviewed-img/01-the-phases-diagram.svg)


| Phase | What it does | What can be adjusted | Who does it |
|---|---|---|---|
| 1 Scene model | Geometry at real sizes, camera, lamps | Everything: it is the scene | Claude writes it, the owner judges it |
| 2 Maps | Renders object numbers, distance, direction, and each kind of light alone | Which lights are grouped | Script |
| 3 Painting | Colour and texture over the plain render | The prompt | Image model, run by the owner or by `pw generate` |
| 4 Pixel plan | One owner per pixel, straight thin parts, stones with volume, even contrast | Contrast, joints, outlines, importance of an object | Script |
| 5 Finish | Small props as icons, relighting, 256 colours | Weight of each light, darkness, tint | Script |
| 6 Export | Background, flames, light masks for the engine; a GIF as preview | Flicker | Script |

> [!NOTE]
> **Review note** · The phases
>
> Ok to Export, but let's assume post-production should be done in a later step, which could also be part of pixelwright or rather the game engine, so at least it must be prepared to do it later (it may be important to keep the maps, the pixel plan, etc.).
> Geometry and initial 3D setup must be done with common sense: a window that can't be in a place where there is a building next to it, a door that points nowhere, ceilings not able for human heights, objects that didn't exist in the time represented, materials, things that could not be put there by a human or that are hanging from nowhere, elements that are not in the right place (a fire without a chimney or a kitchen without smoke extractor, christmas lights that are not plugged anywhere), elements that are too perfectly aligned for real world, lights in places where they won't help in a room, light switches, doors that don't have place to open, a wall clock with batteries in an ancient greek house, two chairs in a house meant for four people... Of course, a research can be done first, before starting or by the user, but the agent must propose checks or at least be aware of possible errors. If something is magical or fantastic or graphics are not realistic but with cartoon shapes, then some things can be relaxed, but a little common sense must be added by the agent when designing the initial 3D version. A minimum architectonic and coherence review for a setup must be done before even showing it. If the user wants to break some rules, then that is OK, follow user's wishes. Some of the things must come from a written script or the user's prompt, just let's add another security layer.

> [!NOTE]
> **Review note** on _“6 Exportstill, flames, light masks5 Finishicons, light, palette2 Mapsobject, distance, …”_
>
> I thought Pixel plan is what you now call Maps. What exactly is the pixel plan, which shape does it have? Just a data structure or it is some kind of image? Any other interesting map to be added along those you showed me?
> About palette, I think you already do this right, but I understand we can use 256 colors for each scene, with the right ramps, even if not all scenes share them. Not sure if colors and ramps should be shared between scenes (at least some), so a set of fixed colors and ramps are for all of them and each one chooses the ones it needs. That could give some coherence between scenes.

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

## §3 Options

### Option A: Commit the scripts as an example (Conservative)

- **Description**: copy the prototype into `examples/`, with a page that explains how to run it.
- **Scope**: new files only.
- **Effort**: Small
- **Tradeoffs**: safe in a day, and versioned. The tavern's names and paths stay in the rules,
  there are no tests, and a second scene means editing code.
- **Compatibility**: full.

### Option B: A guided route inside pixelwright (Recommended)

- **Description**: phases 2 to 6 become part of `pw scene`. Settings live in the scene file,
  each phase keeps its output, and the rules work on roles that the scene model assigns.
- **Scope**: new `guided/` package, `scene.py`, `scene_layers.py`, `quantize.py`, commands,
  one guide, tests.
- **Effort**: Large
- **Tradeoffs**: reuses the project folder, palettes, checks and engine export that exist. The
  port must be proven not to change the approved look, and needs `scipy`.
- **Compatibility**: additive. Existing scenes, assets and commands do not change.

> [!NOTE]
> **Review note** · Option B: A guided route inside pixelwright (Recommended)
>
> It's the route to take. But let's give the user enough freedom to just use one tool of pw or to use this flow (and others that could come in the future). I don't know where the desktop app is right now or what it is used for. I haven't ever open it. We could consider letting it only as a CLI/agent tooling, but let's think about this. It could not have many advantages to keep it, knowing how agents work today.

### Option C: A separate tool that uses pixelwright

- **Description**: a new repository for the 3D route; pixelwright stays a converter.
- **Scope**: new repository, packaging, continuous integration.
- **Effort**: Large
- **Tradeoffs**: pixelwright stays small. Two tools would share the palette, checks, scene file
  and export, and every change would need two releases. It also contradicts the earlier decision
  that pixelwright holds the whole route from image to game.
- **Compatibility**: full.

### Comparison

| | Option A | Option B | Option C |
|---|---|---|---|
| Effort | Small | Large | Large |
| Risk | Low now, high at the second scene | Medium, bounded by the comparison with the approved still | Medium |
| Completeness | Low | High | High |
| Compatibility | Full | Additive | Full |
| Maintenance | Grows with each scene | One place | Two places |

## §4 Recommendation

**Recommended option**: Option B. It is the only one where a second scene needs settings and
not code, and most of what it needs around it already exists.

**Immediate next action**: after approval, `design` writes the task plan. Its first task
freezes the approved tavern as test data, so that every later step is measured against it.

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
- **D-M8-10 The tavern is a test, not game content** (owner, 2026-12-24). Its 3D model, painting,
  maps (about 5 MB) and what was learnt from it all go into this repository: the model as the
  worked example, the painting and maps as test data, the lessons as a guide.

> [!NOTE]
> **Review note** on _“D-M8-7 Light is relit, then exported. Phase 5 sets the still light from weights for eac…”_
>
> Right. We didn't also consider shadows. The AI generator may generate a scene with a table having a shadow under it. But having other points of light could generate other shadows. For example, a fireplace can create a long shadow for it, which will even flicker. It looks as work for the engine, but maybe we must take it into account. Of course, prompts to the generators should include special attention to lightings in the scene to generate the right shadows, given the importance of each point of light.

> [!NOTE]
> **Review note** on _“D-M8-9 The scene check comes first. Before painting, pw scene check3d reports parts thi…”_
>
> Exactly. Along with the architectural check, some scene composition rules may be applied: important elements that are behind others, eye height (depending on the scene, it could have extreme perspective like top-to-bottom in a well). If there is a top-down view, characters will also need adapting, as in Gabriel Knight's library.

> [!NOTE]
> **Review note** on _“D-M8-10 The tavern is a test, not game content (owner, 2026-12-24). Its 3D model, paint…”_
>
> Yes, we'll have some other test scenarios, and we'll learn from all of them: what is valid for everything, what is for some type of scenes (a city with cars and straight buildings, a jungle with plants, a desert, a castle inside...). So we need to have some defaults for things and learn about everything. Of course, the user should be able to iterate its own models and keep their learnings or styles. We should store styles: default and custom, I think. Then, even if all images are different, a common style for all can be also kept, but I'm not sure which common elements can be stored for a set of images.

> [!NOTE]
> **Review note** on _“D-M8-3 Importance. An object may carry an importance from 0 to 1. What the adventure ne…”_
>
> Of course, a game that aims to pixel hunting won't give elements special highlight, but we can add it anyway as a way to pass it to the game engine or whatever. I don't know if that's the good decision or if importance here is only for the drawing step.

> [!NOTE]
> **Review note** on _“D-M8-8 Icons. Props too small to survive a reduction (a beer mug) are drawn from a smal…”_
>
> Yes, attention to small details in the right place can avoid latter problems.

### Out of scope

- Final animation of light, smoke, water or characters.
- A screen in the desktop app for the phases.
- Building the 3D model automatically from a text.
- Scrolling scenes wider than one screen.

> [!NOTE]
> **Review note** on _“Scrolling scenes wider than one screen.”_
>
> That should not be very different, but it could have some perspective issues, like in DOTT (well, they played hard with perspective and shapes in that game, but I mean that sometimes it can mean "rotating the camera" with floor tiles changing their regular shape): https://edrice.artstation.com/projects/VdROZ

> [!NOTE]
> **Review note** on _“Building the 3D model automatically from a text.”_
>
> It should be just LLM work.

### Open question

It has a default, used if there is no note about it.

- **Q1 Second scene.** Default: a village square at dusk, because it has open sky, foliage and no
  walls, which the tavern never tested. Like the tavern, it is a test.

> [!NOTE]
> **Review note** · Open question
>
> We'd need to review lots of actual classic adventure images from LucasArts, Sierra, Gabriel Knight, Broken Sword... We could try to generate a 3D model of given scenes and then try to replicate them with our flow and see if our result is similar, better or worse than the original one, adjust and learn from authentic pixel-art images to be applied to ours later. Of course, each game will have its style and not all adventure images will have the same quality, but we can learn from them.

> [!NOTE]
> **Review note** on _“Q1 Second scene. Default: a village square at dusk, because it has open sky, foliage an…”_
>
> It's OK. We can later test other things: underwater scene, closer elements, like the books in the Gabriel Knight's library example, plants and leaves, night... Lighting will also be important: the same outside place by day and night.

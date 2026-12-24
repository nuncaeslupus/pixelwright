# Plan: scenes guided by a 3D model — Plan (annotated edition)

> Generated 2026-12-24. This is the document with a **note slot** after every section that has text of its own. Read it in any Markdown app. To annotate, replace the `_(your notes…)_` placeholder under any section. When done, send the file back — notes are acted on.

---

# Plan

## Preamble & scope

**Date**: 2026-12-24
**Specification**: `status/m8/spec.md`
**Author**: Claude (for the repository owner)
**Revision**: 2
**Status**: approved (2026-12-24, revision 2) — without annotations
**Revision log**:
- r1: first draft. Approved with two corrections to the lit sprite, now tests of T93
- r2: a cold review tightened the gates of T83, T87, T89 and T93, and gave every spec change a task; the owner agreed that what changes while playing belongs to the engine (D-M8-18): T93 becomes a
  test in a real engine, done before the square

<!-- -->

> **✎ Notes** · `PLAN · intro`
> _(your notes here — replace this line)_

## Technical solution

### Architecture overview

The prototype that made the tavern becomes a package, `src/pixelwright/guided/`, with one module per
phase. Each phase is a function that reads files and writes files, and a thin `pw scene` command
calls it. `build` runs them in order and skips a phase whose inputs did not change.

The work goes in four steps, each with something to look at:

1. **Same tavern, now from `pw`** (T83 to T89). Nothing new to see, and that is the test: the picture
   must match the approved one.
2. **Better scenes** (T90 to T93): coherence review, styles, light in the prompt, and a test
   of the export in a real engine.
3. **Learning from the classics** (T94, T95). It starts at once, beside step 1.
4. **The village square** (T96 to T98): the first scene that the rules have never seen.

<!-- -->

> **✎ Notes** · `PLAN › Architecture overview`
> _(your notes here — replace this line)_

### Data flow

Model, maps, painting, plan, finish, export: section 5 of the specification has every file. Nothing
goes to a network service. The owner carries the prompt and the render to the image model, and brings
the painting back.

<!-- -->

> **✎ Notes** · `PLAN › Data flow`
> _(your notes here — replace this line)_

### State changes

| Service | Database | Change | Description |
|---------|----------|--------|-------------|
| Project files | none | CREATE | Folder `scenes/<name>/` with one subfolder per phase |
| Scene file | none | UPDATE | New optional `[guided.*]` tables; older scene files work unchanged |

<!-- -->

> **✎ Notes** · `PLAN › State changes`
> _(your notes here — replace this line)_

### Technology choices

| Choice | Justification |
|--------|--------------|
| Blender started as a separate program | Its Python differs from ours, and only one phase needs it |
| `scipy` and `opencv-python-headless`, as optional extra `[scene3d]` | The prototype uses their filters, labelling and watershed; writing them again risks the approved look |
| Compressed NumPy file for the maps | One file, no new library; EXR would need one |

<!-- -->

> **✎ Notes** · `PLAN › Technology choices`
> _(your notes here — replace this line)_

### Out of scope

- Game engine, character drawing and character animation. Characters are 2D for now.
- Scenes wider than one screen, and final animation of light.
- Any change to `pw open`.
- Anything that changes while someone plays: it belongs to the engine (D-M8-18). The flicker in the
  preview GIF only helps to judge the light.
- Relief maps for characters: noted as an idea, wanted once T93 shows how they are used.

<!-- -->

> **✎ Notes** · `PLAN › Out of scope`
> _(your notes here — replace this line)_

## Implementation tasks

| T# | Description | Service | Size | Depends | Touches | Gate | Tests |
|----|-------------|---------|------|---------|---------|------|-------|
| T83 | Freeze the tavern: model, painting, maps, output of each phase, lessons. Source: the owner's project files, folder `3d-taberna/`: painting `gemini/14-geometria-v5.jpg`, maps `masks-v5/`, scripts and approved still in `equilibrio-v16/` (`16-luz3-320.png`). Other versions there are history. The model is `tavern-v5c.py`: object names, parts and materials are identical to those maps, only the uneven edges of the stones differ, because the maps were rendered before its noise had a fixed seed. The still needs these settings of `finish.py`, kept with the fixture: `drama=3.6,.65,.45,.017,.25,.42,.4 gone=102,71`. Light stays at 960x540 in float16 (smaller light moves the still by more than 1); distance may lose its last bits, and the painting stays a JPEG | tests | S | — | — | `fixture_mb <= 16` | `test_tavern_fixture_complete_loads` in `tests/guided/test_fixture.py`: painting, maps, model, settings, output of phases 4 and 5 and lessons are there and open, and all together weigh at most 16 MB; `test_tavern_fixture_is_the_approved_one`: the still and the painting have the recorded checksums |
| T84 | Maps contract: reader and checks; scene files with `[guided]` need no `[[background]]`; the frozen maps follow the contract | guided | M | T83 | `pyproject.toml`, `scene.py` | `bad_maps_refused == 6` | `test_maps_missing_array_names_it` in `tests/guided/test_maps.py`: each of six broken folders is refused by a message naming the fault; `test_guided_scene_without_background_loads`: such a file loads with the defaults; `test_pw_works_without_scene3d_extra`: with `scipy` and `cv2` blocked, `pw` still starts and says which extra is missing |
| T85 | `pw scene maps`: start Blender, render maps with `contact` and `floor`, simplified model and camera | guided | M | T87 | `cli/scene_commands.py` | `object_pixels_changed_pct <= 5` | `test_maps_without_blender_explains` in `tests/guided/test_blender.py`: absent Blender gives a clear error and exit code; `test_blender_comparison_recorded`: the comparison with the frozen maps, written by the command to `tests/fixtures/guided/blender.json`, exists, has the same object names, is within the gate (the frozen maps have other stone edges, about 3.5 % of the pixels) and says that two renders of the same model were identical; it fails without the file |
| T86 | Phase 4: the pixel plan by roles, with its picture, and `pw scene pixels` | guided | L | T84 | `cli/scene_commands.py` | `mean_delta_e <= 1.0` | `test_pixels_tavern_matches_frozen` in `tests/guided/test_pixels.py`: same picture as the prototype, with at most 1 % of the pixels over 5; `test_shifted_painting_names_the_object`: when the painting moves an object away from the 3D, the command warns with its name; `test_pixels_no_object_names_in_src`: rules never use a name |
| T87 | Phase 5: icons, light by groups, palette with lit and shaded steps that keeps rare colours, ramps file, and `pw scene finish` | guided | L | T86 | `cli/scene_commands.py`, `core/quantize.py` | `mean_delta_e <= 1.0` | `test_finish_tavern_matches_approved` in `tests/guided/test_finish.py`: matches the approved still, with at most 1 % of the pixels over 5, with at most 256 colours, and `pw check` flags nothing |
| T88 | Phase 6: export for an engine, manifest, preview, light masks (several per group when the maps have them), masks from the 3D in scene layers, and `pw scene export` | guided | M | T85 | `cli/scene_commands.py`, `scene_layers.py` | `new_colours == 0` | `test_export_frames_use_still_palette` in `tests/guided/test_export.py`: no preview frame adds a colour |
| T89 | `pw scene build`, restart points and `review.html` | guided | M | T88 | `cli/scene_commands.py` | `build_seconds <= 60` | `test_build_light_change_keeps_plan` in `tests/guided/test_build.py`: a new light setting leaves the files of phases 2 and 4 identical and takes at most 15 s; `test_build_tavern_in_a_minute`: the whole tavern takes at most 60 s |
| T90 | Review: brief, `check3d`, checklist, waivers | guided | L | T89 | `cli/scene_commands.py` | `planted_faults_found >= 8` | `test_check3d_planted_faults_reported` in `tests/guided/test_check3d.py`: a model with eight planted faults (thin rail, hidden icon, narrow passage, blocked door, low ceiling, floating jug, row of props too perfectly aligned, unwaived item) reports all |
| T91 | Styles: `default`, copy and change, types of scene, shared colours, library of ramps | guided | M | T90 | `style.py` | `order_cases_passed == 4` | `test_style_order_scene_wins` in `tests/guided/test_styles.py`: default, scene type, own style and scene apply in that order |
| T92 | Lit prompt: lights and their shadows, plus the lit render; compare on the tavern | guided | M | T91 | `cli/scene_commands.py` | owner picks between plain and lit render | `test_prompt_lists_lights_by_strength` in `tests/guided/test_prompt.py`: lights appear strongest first, each with where its shadow falls |
| T93 | Engine test: load the tavern export in Godot, move a flat 2D character through the moonlight; correct the export with what is missing | export | M | T88 | `guided/export.py` | `checks_passed == 4` | Four checks on captured frames: light only on the side that faces the window, bars visible, floor shadow inside the moonlight, legs hidden by the bench. The engine writes four small frames to `tests/fixtures/engine/`, and `test_engine_frames_four_checks` in `tests/guided/test_engine_frames.py` measures them; it fails without them. It needs Godot on the machine, not the owner. The engine project stays outside `src/` |
| T94 | Classics: script to measure them, and a table per game. Screens come from room maps that players have published, 1990 to 1996, 256 colours; a screen with more colours than that was altered and is left out | benchmarks | M | — | — | `screens_measured >= 200` | `test_measure_known_image_gives_known_numbers` in `tests/bench/test_classics.py`: a drawn image with two known ramps gives their length and contrast; image output inside the repository is refused; `test_classics_report_covers_enough`: the published numbers in `docs/benchmarks/classics-2026-12.json` cover at least 200 screens |
| T95 | Defaults: check palette, ramps, checks and `default` style against those numbers and correct them | core | M | T91, T94 | `style.py` | `defaults_reviewed_pct == 100` | `test_checks_classic_statistics_not_flagged` in `tests/core/checks/test_classic_statistics.py`: synthetic images with the measured statistics raise no false warning; `test_every_default_reviewed`: the table in `docs/benchmarks/classics-defaults.md` has a measured value and a verdict for each default it lists, and lists every constant of the `default` style |
| T96 | Square: village square at dusk, brief, simple views, model, review, painting by the owner, build | scenes | L | T92, T93, T95 | — | `code_changes == 0` | owner compares it with the tavern; `test_square_builds_from_settings` in `tests/guided/test_square.py`: builds with settings only. The gate also runs `git diff --exit-code origin/main...HEAD -- src`: nothing in `src/` changes |
| T97 | Guide: for people and agents, with the lessons by scope | docs | M | T96 | docs index | `commands_documented_pct == 100` | `test_guide_names_every_command` in `tests/guided/test_guide.py`: every phase command is in the guide |
| T98 | Other agent: one that is not Claude builds the tavern from the guide on the owner's computer | docs | S | T97 | — | owner decides whether the app stays | none (manual) |

Each number in **Gate** is asserted by the test beside it, not only written here.

**Status legend**: ☐ not started · ◐ in progress · ☑ merged

**Merge order**: T83 to T89 in order (T85, which needs Blender, after T87), then T90 to T93, T95, and T96 to T98.
T94 runs beside them from the first day.

**What needs the owner**: two paintings in the Gemini app (T92, T96), three judgements (T92, T96, T98) and
one test on their computer (T98). Everything else runs without them. T85 needs Blender
and T93 needs Godot on the machine that runs it.

<!-- -->

> **✎ Notes** · `PLAN › Implementation tasks`
> _(your notes here — replace this line)_

### Dependency graph

```drawspec
{"version": 1, "kind": "flow", "title": "Task dependencies — phases",
 "nodes": [
  {"id": "P1", "text": "Phase 1\nT83, T94, T84, T86, T87, T85, T88,…"},
  {"id": "P2", "text": "Phase 2\nT93, T90, T91, T92, T95, T96, T97,…"}
 ],
 "edges": [
  {"from": "P1", "to": "P2"}
 ]}
```

**Phase 1** — T83, T94, T84, T86, T87, T85, T88, T89

```drawspec
{"version": 1, "kind": "flow", "title": "Task dependencies — phase 1",
 "nodes": [
  {"id": "T83", "text": "T83\nFreeze the tavern: model, painting,…"},
  {"id": "T94", "text": "T94\nClassics: script to measure them, a…"},
  {"id": "T84", "text": "T84\nMaps contract: reader and checks; s…"},
  {"id": "T86", "text": "T86\nPhase 4: the pixel plan by roles, w…"},
  {"id": "T87", "text": "T87\nPhase 5: icons, light by groups, pa…"},
  {"id": "T85", "text": "T85\npw scene maps: start Blender, rende…"},
  {"id": "T88", "text": "T88\nPhase 6: export for an engine, mani…"},
  {"id": "T89", "text": "T89\npw scene build, restart points and…"}
 ],
 "edges": [
  {"from": "T83", "to": "T84"},
  {"from": "T87", "to": "T85"},
  {"from": "T84", "to": "T86"},
  {"from": "T86", "to": "T87"},
  {"from": "T85", "to": "T88"},
  {"from": "T88", "to": "T89"}
 ]}
```

**Phase 2** — T93, T90, T91, T92, T95, T96, T97, T98 (with T88, T89, T94 from earlier phases)

```drawspec
{"version": 1, "kind": "flow", "title": "Task dependencies — phase 2",
 "nodes": [
  {"id": "T88", "text": "T88\nphase 1"},
  {"id": "T89", "text": "T89\nphase 1"},
  {"id": "T94", "text": "T94\nphase 1"},
  {"id": "T93", "text": "T93\nEngine test: load the tavern export…"},
  {"id": "T90", "text": "T90\nReview: brief, check3d, checklist,…"},
  {"id": "T91", "text": "T91\nStyles: default, copy and change, t…"},
  {"id": "T92", "text": "T92\nLit prompt: lights and their shadow…"},
  {"id": "T95", "text": "T95\nDefaults: check palette, ramps, che…"},
  {"id": "T96", "text": "T96\nSquare: village square at dusk, bri…"},
  {"id": "T97", "text": "T97\nGuide: for people and agents, with…"},
  {"id": "T98", "text": "T98\nOther agent: one that is not Claude…"}
 ],
 "edges": [
  {"from": "T89", "to": "T90"},
  {"from": "T90", "to": "T91"},
  {"from": "T91", "to": "T92"},
  {"from": "T88", "to": "T93"},
  {"from": "T91", "to": "T95"},
  {"from": "T94", "to": "T95"},
  {"from": "T92", "to": "T96"},
  {"from": "T93", "to": "T96"},
  {"from": "T95", "to": "T96"},
  {"from": "T96", "to": "T97"},
  {"from": "T97", "to": "T98"}
 ]}
```

<!-- -->

> **✎ Notes** · `PLAN › Dependency graph`
> _(your notes here — replace this line)_

## Evidence log

| T# | Gate | Measured | Command | SHA | Env | Date |
|----|------|----------|---------|-----|-----|------|

<!-- -->

> **✎ Notes** · `PLAN › Evidence log`
> _(your notes here — replace this line)_

## Sign-off

- [x] Plan approved by the owner
- [ ] Contracts of section 5 agreed

<!-- -->

> **✎ Notes** · `PLAN › Sign-off`
> _(your notes here — replace this line)_


# Specification: scenes guided by a 3D model (M8)

**Date**: 2026-12-24
**Ticket / PR**: none yet
**Author**: nuncaeslupus, with Claude
**Revision**: 6
**Status**: approved (2026-12-24, revision 5) — without annotations
**Revision log**:
- r1: first draft
- r2: the owner decided that the tavern is a test, not part of the game; D-M8-10 changed, two questions closed
- r3: applied `pixelwright-spec-v2-2026-12-24-1307-notes.md`. Maps and pixel plan told apart; a
  coherence review comes before the owner sees a model; new decisions on styles, shared colours,
  shadows, camera and later work on the parts; the desktop app and the study of classic games
  are put as questions
- r4: applied `pixelwright-spec-v3-2026-12-24-1332-notes.md`. Both questions closed (D-M8-16,
  D-M8-17); a model may start from plan and section views; light never adds colours; the game is 2D
  with the 3D scene underneath (D-M8-15); D-M8-18 marks where the engine starts. Approved the same day; sections 5 and 6 added with the plan
- r5: the owner agreed in chat, without annotations, on what a style is, and asked for camera distance to count (D-M8-19)
- r6: section 5, `export/`: what the test in Godot (T93) found missing: `shade.png`, `falls` and `no_shadow`
- r7: mist (`air_<group>`, `mist`, `haze`) and the chain icon, asked for by the owner on seeing the crypt

---

## 1. Problem statement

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

- [ ] The approved tavern is reproduced. Before the reduction to 256 colours, against the
  prototype's picture: `mean_delta_e <= 1.0` and `pixels_with_delta_e_over_5 <= 0.1 %`. After it,
  the palette is as close to that picture as the approved still's own (mean error at most 3 %
  higher). *Reworded in T87*: this asked for the same limits against the approved still, which no
  freshly chosen palette can meet. Tiny changes give other 256 colours, equally good: the
  prototype's own picture gives mean 1.36 and 3.7 % over 5, and the port 1.51 and 4.4 %.
- [ ] `colours <= 256`, and `pw check` flags 0 issues on that still.
- [ ] One command builds a scene from its maps and painting in `<= 60 s` on 4 CPU cores,
  with no GPU.
- [ ] Changing only the light settings rebuilds in `<= 15 s`, and the output of the earlier
  phases stays byte-identical.
- [ ] `grep` finds 0 names of scene objects in `src/`: rules use roles (section 4), never
  the name of a piece of furniture. The names of the icons (D-M8-8) do not count.
- [ ] A second, different scene (an exterior) is built by editing its settings only,
  `code_changes = 0`. The owner judges the result side by side with the tavern.
- [ ] Every model shown to the owner has a coherence review with `open_items = 0`: each item
  passes, was fixed, or was waived by the owner (D-M8-9).
- [ ] Each phase also runs alone: `pw scene maps`, `pixels`, `finish` and `export` each work from
  files on disk, and all existing `pw` commands behave as before (the current test suite passes).
- [ ] Light adds no colours: every frame of the preview uses only the still's palette
  (`new_colours = 0`).
- [ ] An agent with a shell and no other tool can run every phase: each command prints the paths of
  what it wrote, and `pw scene build` leaves one `review.html` that opens in any browser (D-M8-17).
- [ ] `paid_calls = 0`: no phase calls a paid service by itself. Painting through `pw generate` is the owner's choice.

## 2. Systems & Impact

### The phases

```drawspec
{"version": 1, "kind": "flow",
 "nodes": [
  {"id": "model", "text": "1 Scene model\nbrief, geometry, coherence review", "role": "start"},
  {"id": "maps", "text": "2 Maps\nwhat the 3D knows"},
  {"id": "paint", "text": "3 Painting\nany image model"},
  {"id": "pixels", "text": "4 Pixel plan\nwhat each of the 320x180 pixels is"},
  {"id": "finish", "text": "5 Finish\nicons, light, palette"},
  {"id": "export", "text": "6 Export\nstill, and every part for later work", "role": "terminal"}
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
| 1 Scene model | A short brief, geometry at real sizes, camera, lamps, and a coherence review | Everything: it is the scene | An AI agent writes and reviews it, the owner judges it |
| 2 Maps | Renders object numbers, distance, direction, and each kind of light alone | Which lights are grouped | Script |
| 3 Painting | Colour and texture over the plain render | The prompt | Image model, run by the owner or by `pw generate` |
| 4 Pixel plan | One owner per pixel, straight thin parts, stones with volume, even contrast | Contrast, joints, outlines, importance of an object | Script |
| 5 Finish | Small props as icons, relighting, 256 colours | Weight of each light, darkness, tint | Script |
| 6 Export | Background, flames, light masks, and the maps and plan at 320x180; a GIF as preview | Flicker | Script |

### Maps and pixel plan are two things

**Maps** come from the 3D alone, before any painting exists. They are large (1920x1080) and say
what is at each point: object, material, distance, direction, light. They are data; each can be
shown as an image, as in the first five panels of the tavern sheet.

**The pixel plan** is the decision for each of the 320x180 final pixels, taken from the maps:

| It says | Example |
|---|---|
| Which one object owns the pixel | "stool 2, left leg", never half leg and half floor |
| Which part of it this pixel is | lit edge, shaded edge, joint, outline, inside |
| Whether it belongs to a straight stroke | a rail, always two pixels wide with even steps |
| How much definition it deserves | from importance and distance |

It is a table of numbers with one row per pixel, saved next to a picture of itself so that a
person can check it. The painting then fills it with colour. Correcting the plan by hand is
possible: it is where a wrong pixel is easiest to explain.

**Maps worth adding** to the five the tavern used:

- `contact`: where things touch or corners close. Dirt, soot and soft shadow gather there.
- `grain`: the direction in which wood or cloth runs, so texture follows the part.
- `floor`: where a character can stand, and how tall they are there.
- `shadow`: the shadow cast by each light group on its own (D-M8-7).

`contact` and `floor` are cheap and useful at once, so they enter the first version. `grain`
waits until a scene needs it.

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
| Desktop app (`pw open`) | UI | Shows assets, compares versions, collects notes for the agent | No | Nothing here depends on it; it is frozen (D-M8-17) | Low |
| `style.py` | Dependent | The style sent with each prompt | Yes | A style also carries the settings of the phases (D-M8-12) | Med |

**Risk of inaction**: the approved look exists only as files on a shared folder. One careless
edit loses it, and every new scene would copy and patch the scripts again.

## 3. Options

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

## 4. Recommendation

**Recommended option**: Option B. It is the only one where a second scene needs settings and
not code, and most of what it needs around it already exists.

**Immediate next action**: after approval, `design` writes the task plan. Its first task
freezes the approved tavern as test data, so that every later step is measured against it.

### Decisions

- **D-M8-1 The maps are a contract.** Phase 2 writes a `maps/` folder: one compressed array file
  (object number, distance, direction, contact, floor, one layer per light group) and one
  `objects.json`, which also holds the camera. Any 3D program that writes them will do. Blender is
  the first, and pixelwright never imports it.
- **D-M8-2 Roles, not names.** The scene model gives each object a role, a material and a group.
  Rules only read these. An unknown role behaves as `plain`. Things with the same `group` are one
  thing; `seat.1` and `seat.2` are two of a family, which change together. First set of roles:

  | Role | For |
  |---|---|
  | `plain` | anything else |
  | `thin` | legs, posts, ropes: drawn from their axis at one even width |
  | `rail` | rails and balusters: like `thin`, with a lit side and a shadow side |
  | `stone`, `joint` | the stones of a wall, and the mortar or core between them |
  | `paving`, `board`, `wall` | flagstones, planks, plaster: they keep the painted light |
  | `joinery`, `step` | furniture and stairs whose thin painted lines matter |
  | `frame` | legs and seat of a stool: redrawn part by part |
  | `slab` | shelves and mantels: lit edge, shadow below |
  | `prop` | things on a table or a wall |
  | `flame`, `candle`, `glass` | what gives light of its own |
- **D-M8-3 Importance is about drawing.** From 0 to 1, it decides how much definition an object
  gets. It adds no glow and no highlight. A game that wants the player to hunt for things leaves it
  at 0, and the object is drawn like the scenery. The value is also exported, and the engine is
  free to use it or not.
- **D-M8-4 Settings per phase, in the scene file.** Tables `[guided.pixels]`, `[guided.finish]`,
  `[guided.light]` and `[guided.preview]`. A scene file only lists what it changes from its style.
- **D-M8-5 One flow, or one tool.** `pw scene build <name>` runs the whole flow, and only what
  changed; `--from <phase>` forces a restart point. Each phase is also a command of its own that
  reads files and writes files, so a person can enter with their own maps or painting, stop after
  any phase, or never use the flow. Converting an image without 3D stays as it is today. Another
  flow can be added later out of the same commands.
- **D-M8-6 Few settings in the open.** The prototype has about 35 numbers for phase 4. The scene
  file documents the ones that were really used to steer the look (contrast, joint darkness,
  outline, prop definition); the rest stay as named constants.
- **D-M8-7 Light and shadow.** Each light group is rendered alone with the shadows it casts. That
  gives three rules:
  - *Painting*: the prompt lists the lights in order of strength and says where their main shadows
    fall. The image model may also receive the render lit that way instead of the plain one, so
    that its shadows land where the 3D puts them. This is untested; the first task that touches
    the painting compares both on the tavern.
  - *Still*: phase 5 relights with those same shadows, by the weight of each group.
  - *Engine*: phase 6 exports one mask per light group, shadows included. A group may have several
    masks, rendered with the lamp slightly moved, so that an engine can make a long shadow dance.
  - *Colours*: light and shadow move a colour up or down its own ramp and never add one to the 256.
    For that, the palette is chosen from the scene seen in all its lights, so that each ramp already
    has its lit and shaded steps. *Measured in T87 and T88*: the palette of the still alone holds the scene
    20 % darker (error 2.0, as at rest), 13 % lighter (2.4), and with one light alone 20 % weaker or
    25 % stronger (2.2 to 2.3), so it is chosen from the still. The export lists the ramps, and an engine can do the same. A ramp
    with too few steps is what made whole patches change colour at once in the first flicker tests.
- **D-M8-8 Icons.** Props too small to survive a reduction (a beer mug) are drawn from a small
  set of shapes in their painted colours. The set starts with candle (phase 4) and mug (phase 5); the crypt added the skull and the chain (phase 5).
- **D-M8-9 A model is reviewed before anyone sees it.** The model starts from a brief: place, period,
  who lives or works there and how many, what is outside each opening, what gives light, and how
  real the world is (`real`, `stylised` or `fantasy`). The owner chooses where to begin: from the
  brief, from their own drawings (top, front or section views), or from simple views that the agent
  draws and the owner corrects before there is any 3D. A top view is cheap to redo and already shows
  passages, doors and who can see what. Then come two reviews, whose result is
  saved with the scene:
  - *Measured by script* (`pw scene check3d`): parts thinner than two pixels, objects hidden behind
    others, free width of passages, doors with room to open, ceiling height, things that touch
    nothing, things too perfectly aligned.
  - *Judged by the agent*, from a written checklist: a door leads somewhere and a window has
    outside behind it; structure carries its load; a fire has a chimney, a lamp has its power and a
    switch; every object and material exists in that period; a person could have put it there;
    lights stand where they help; the furniture fits the number of people; what matters is not
    covered, and the camera height suits the scene.

  A script and the owner's wishes come first: an item can be waived with one sentence, and a
  fantasy world relaxes the list without dropping it. Doubtful facts are looked up, and the owner
  can give their own research. The checklist grows with each correction from the owner.
- **D-M8-10 Test scenes teach.** The tavern is a test, not game content. Its model, painting, maps
  (about 5 MB) and lessons go into this repository, and so will the next ones. Every lesson is
  filed as valid for every scene, for a type of scene (interior, city, jungle, desert), or for one
  style.
- **D-M8-11 Nothing is thrown away.** Animation and other work on the finished scene come later, in
  pixelwright or in the game engine. So the export keeps the maps and the plan at 320x180: with
  them an engine can hide a character behind the table, scale them with distance, tint them near
  the fire, or find the object under the cursor.
- **D-M8-12 Styles.** A style is a named file with the settings of the phases, the prompt text, the
  shared colours, the icons and its lessons in plain words. pixelwright ships a `default` one, which
  is the approved tavern look; a person makes their own by copying and changing it. Values apply in
  order: default, type of scene, the person's style, the scene. Common to every scene of a style, and
  so kept there: darkest tone, contrast range, outline and joint strength, how strong shadows are,
  camera height and character size, and the shared colours.
- **D-M8-13 Colours: 256 per scene, some of them shared.** A fixed band of 32 to 48 colours is the
  same in the whole game (main character, interface, common props). The rest belongs to the scene.
  The style also keeps a library of ramps by material (oak, grey stone, plaster, skin). A new scene
  takes a ramp from it when that ramp is close to the painted colours, and otherwise adds its own.
  The library starts with the approved tavern and grows with each approved scene.
- **D-M8-14 Any camera.** The prototype assumes level eyes at 1.6 m, looking straight ahead. The
  phases read the camera from the maps instead, so a view from above works with the same rules.
  Characters then need drawings for that angle: the export states the camera's tilt, and
  drawing them is separate work.
- **D-M8-15 The game stays 2D, with the 3D scene underneath.** Three ways were compared:

  | Way | Gains | Cost |
  |---|---|---|
  | Flat 2D, as in 1992 | Simple | Occlusion, scale and light on characters are drawn by hand in every scene |
  | 2D picture over a hidden 3D scene | The player sees our pixel art; the engine uses the 3D for occlusion, scale, walking and light | The export carries simple geometry and the camera |
  | Real-time 3D turned into pixels | Free camera | Loses the painting and the pixel plan, which exist for one fixed view. Edges crawl when things move |

  The second is chosen. It is a known technique: Pillars of Eternity renders depth, normals and
  albedo with each 2D background so that 3D characters are hidden and lit correctly, and Elsinore
  blends a lit and a shaded painting using the shadows of simple geometry. So the export adds the
  camera and a simplified model (glTF) next to the maps. Characters may later be 3D models too,
  posed in the scene and reduced to pixels with the same light. That could solve walking, scale and
  views from above, and needs a test of its own, after the square.
- **D-M8-16 Learn from the classics in two steps.** *Measuring* needs none of these phases, so it runs
  now, beside the first tasks: a script reads a large set of real screens (LucasArts, Sierra, Gabriel
  Knight, Broken Sword) and writes numbers per game: colours used, length and hue shift of the ramps,
  contrast, patch size, joint darkness, lone pixels. Those numbers check the defaults of this
  milestone and of the older `pw` tools (palette, ramps, checks), which were set with ten crops.
  *Rebuilding* two or three screens in 3D and comparing comes after the square. The images are
  commercial art and stay out of the repository; only numbers and lessons are written down.
- **D-M8-17 The desktop app is frozen; results are files.** `pw open` gets no new features and nothing
  here depends on it. Any agent, not only Claude, must be able to work with the command line and
  show results to a person anywhere. So the common way to show work is a file: PNG and GIF, and one
  self-contained `review.html` with the still at whole-number zoom, the maps, the plan and the
  coherence review. An agent on the person's computer opens it, and a remote one sends it. A test
  with one agent other than Claude, on the owner's computer, decides whether the app is removed.

- **D-M8-18 pixelwright prepares, the engine runs.** The test is one question: does it change while
  someone plays? If it does (where a character stands, the light that reaches them, their shadow,
  flicker), it belongs to the game engine. If it can be ready beforehand (picture, maps, hidden
  geometry, lights, ramps), it belongs here and travels in the export. An engine plugin that reads the
  export would be a project of its own. A small test in a real engine proves that the export is
  complete (plan, T93).
- **D-M8-19 What a style is.** What stays the same from one scene to the next, in three parts:
  1. *Always identical*: pixel size, camera height, a person's height at a given distance, how an
     outline is drawn, how a stone bulges, the shared colours (D-M8-13).
  2. *Inside margins*: number of ramps, line strength, highest saturation, size of flat patches, lone
     pixels, colours per zone and tone step. The margins come from at least three very different
     scenes that the owner approved, not from the classic games.
  3. *Free*: mean light, amount of black, temperature, time of day, and which objects are there. The
     brief of the scene says them.

  Margins depend on camera distance, because a close surface has more pixels per metre and is calmer.
  In the approved tavern, zones of 16x16 pixels have 29 colours near the camera (32 to 56 pixels per
  metre) and 44 far from it (21 to 25). So patch size, lone pixels, colours per zone and tone step
  get a margin per distance band, read from the maps, and the other three have one for all. The
  brief also says how tall in pixels a person in the middle of the scene is. Roundness is a rule of
  the model (edge radius per material), because the finished picture does not show it reliably.

### Out of scope

- Final animation of light, shadows, smoke, water or characters (D-M8-11 prepares it).
- A command that turns a text into a 3D model. An AI agent writes the model; pixelwright helps
  with the brief, the checklist, a small library of parts and a guide.
- The game engine itself, and characters made from 3D models (D-M8-15).
- Scenes wider than one screen. A long room looks wrong in a single flat view, and the classics
  bent the floor as if the camera turned. The 3D could render that bend, so nothing here may
  assume a flat view beyond the camera in the maps. It gets its own test later.

### Order of the test scenes

1. The tavern, which must come out the same.
2. A village square at dusk: open sky, foliage, no walls.
3. The same square by day and by night: one model, new light. It shows how much a painting can be
   relit and when it must be painted again.
4. A library seen from above, with books close to the camera.
5. Underwater, or a jungle: few straight lines.

This milestone needs 1 and 2. The others are the next steps, in this order unless the owner
changes it.

### Open questions

None. Q1 became D-M8-16 and Q2 became D-M8-17.

## 5. Contracts

### Files of a scene

```text
scenes/<name>.toml           what changes from the style (D-M8-4), and the paths below
scenes/<name>/brief.md       place, period, people, openings, light, how real (D-M8-9)
scenes/<name>/model.py       the 3D model, run by Blender, never by pixelwright itself
scenes/<name>/review.json    coherence review: one entry per item
scenes/<name>/maps/          phase 2: maps.npz and objects.json
scenes/<name>/to-paint/      phase 3, what the painter gets: prompt.md, render.png (plain colours in
                             an even daylight), render-lit.png (the same colours in the scene's light)
scenes/<name>/painting.png   phase 3
scenes/<name>/paintings/     other paintings of the same render, if any: <painting>.png or .jpg
scenes/<name>/look.json      what a person set on the light desk; it goes over [guided.finish]
scenes/<name>/plan/          phase 4 (and plan/<painting>/ for each other one): plan.npz, pixels.png (the picture so far), plan.png (what each pixel is), base.png
scenes/<name>/finish/        phase 5: still.png, palette.gpl, ramps.json, finish.npz (lit background for phase 6)
scenes/<name>/export/        phase 6, see below
```

### `maps/`

`maps.npz`. Each array is an even multiple of the scene's size, 4 or more, the same for `object`, `distance`
and `normal`; light, which is smooth, may be any whole multiple from 2. `contact` and `floor` are optional; a phase that needs one says so when it is missing.

| Array | Type | Meaning |
|---|---|---|
| `object` | uint16 | Object number; 0 for none, such as open sky, which stays as painted |
| `distance` | float32 | Metres along the view axis |
| `normal` | int8 x 3 | Direction of the surface, -127 to 127 |
| `contact` | uint8 | 0 open, 255 in a closed corner |
| `floor` | uint8 | 1 where a character can stand |
| `light_<group>` | float16 x 3 | Light of one group alone on white surfaces, shadows included |
| `air_<group>` | float32 | Optional. Metres of air lit by the sun or moon of that group along each line of sight, up to what is seen (in the open sky, up to the farthest thing in sight); same sizes as light. 1.7 m or more give the thickest beam. The driver writes it for lamps of type SUN |

```json
{"version": 1, "size": [1920, 1080], "scene_size": [320, 180],
 "camera": {"eye": [0, 0, 1.6], "tilt": 0, "focal_px": 230, "horizon": 80},
 "lights": [{"group": "moon", "kind": "sun", "position": [-5, 8.3, 2], "direction": [2.1, -2.4, -1.6], "colour": "6ea2ff", "power": 10}],
 "objects": [{"id": 12, "name": "bench leg", "role": "thin", "material": "oak",
              "group": "bench", "importance": 0.2,
              "box": [[-1.95, 6.05, 0], [-1.85, 6.15, 0.45]], "axis": [[-1.9, 6.1, 0], [-1.9, 6.1, 0.4]], "width": [0.09, 0.09], "round": false, "icon": ""}]}
```

For now `tilt` must be 0: phase 4 refuses another angle until a scene needs it (D-M8-14).

A reader refuses an unknown `version`, a missing required array or a size that is not a whole multiple, and
names what is wrong. A group with several masks numbers them: `light_fire`, `light_fire_2`. `name` is only for messages. `width` is
measured across the axis and then up; `power` compares the lamps with each other (10 if left out); for an upright axis, along x and then y. `box`, `axis`, `width`, `round` and `icon` are optional. `icon` says which part of an
icon (D-M8-8) an object is: `mug.body`, `mug.hoop`, `mug.foam` or `mug.handle`, `skull.bone` or `skull.eye`, and `chain.link` for all of a chain that hangs straight down, all in one `group`. `use` is `door`, or `place` for
what a person comes to (a bar, a bed); only the review reads it. Files from a painting or a download are read as
data: no pickled arrays, and paths stay inside the project.

### `model.py`

A Python script that Blender runs, so it can do what any program of yours can: run only models you
trust. It builds the scene in an empty file, in metres, and sets `scene.camera`: a perspective
one that looks along +Y, with no roll and no `shift_x`. It may import a file beside it. Only meshes
count (modifiers included): a curve or a text is refused by name. What each thing is goes in custom properties of the Blender objects (`leg["role"] = "thin"`):

- Meshes: `role`, `group`, `importance`, `icon`, `axis` (six numbers), `width` (two), `round`, all
  as in `objects.json`, `use`, and `floor`: a character can stand on it. `paving` can unless it says no.
- Lamps: `group`, with no number after a `_`. A lamp without one only helps the plain render and enters no light map. An area
  lamp that stands for the sun or the moon says `kind` = `sun`. It has a `position`, its window; a real sun has none.
- Materials: the viewport colour is the plain colour of `scene.glb`.

`PW_BLENDER` names the program when `blender` is not on the PATH; a Python that has `bpy` serves
too. `--compare <maps folder>` renders twice and writes `maps/compared.json`: which objects
appeared or went, how many pixels changed object, and whether both renders agree.

### `brief.md` and `review.json`

`pw scene check3d` writes an empty `brief.md` when there is none, with six sections: Place, Period, People,
Openings, Light and World. World starts with `real`, `stylised` or `fantasy`.

`review.json` has one item per fault or question: `id`, `by` (`script`, `agent` or a person), `says`, `at` (pixel
of the scene), `state` and `why`. Faults of the same family and kind are one item. Any other field that somebody
adds is kept.

- The script measures again each time. A fault that is gone becomes `fixed`; one that is there is `open`.
  Only its own items change so: a question that somebody added stays until it is answered.
- The agent answers the questions of the checklist, and may add its own: `state` `pass` or `fixed`, and one
  sentence in `why`. Without that sentence the item counts as open.
- `waived`, with the owner's reason in `why`, is for the owner. It stays when the model is measured again,
  and opens again when what was `measured` gets worse than what was `accepted`.
  Waived again, it takes the new number.
- An answer remembers the `model` it was given for, and a warning says how many are older. To confirm
  an old answer, take its `model` away: the next run gives it that of the file.
- In a fantasy, items about headroom, things in the air, rows, period and who put it there are `optional`.
- `open_items` counts the open ones that are not optional. `pw scene build` warns when it is above 0,
  and when the review is of an earlier model.

What is measured, with the numbers at the top of `check3d.py`: long parts under 1.8 px, things that matter
with less than 25 % in sight (a door, 60 %), the widest way to each door, stair and place to use (60 cm), room for
the leaf of a door, 2 m of headroom where a person can walk, things linked to no wall or floor, and four or
more alike in a row at exactly the same step. It works on boxes, so a gap inside a box is not seen.
Each level of the floor with 1 square metre or more has its own plan, up to 50 m around the middle of the
things that people use; one further away is reported. A place whose floor is out of sight has no check of its way.

### `styles/<name>/`

A style is a folder of the project. `[guided] style = "<name>"` in a scene picks it, and `type = "interior"` or
`"exterior"` says what kind of place it is. Without them a scene has the `default` style, shipped with
pixelwright, and is an interior.

- `style.toml`: `[pixels]`, `[finish]` and `[preview]`, as in `[guided]` of a scene, and `[types.<type>.<phase>]`
  for what changes with the type. It holds only what differs from the default. A new type is a new table.
- `prompt.md` and `lessons.md`: the text for the painter, and what corrections taught. Camera height and the size
  of people are in the lessons. A file that is not there is the default's.
- `shared.gpl`: the colours that every scene of the style has, first in its palette and in this order. The default
  has none, because they come from the first scenes of a game.
- `ramps.json`: colours by material, dark to light, over those of the default, which are the tavern's. A scene
  takes a ramp when at least 60 % of its steps are within 3 CIELAB units of a colour it already has. `pw scene
  learn` changes the style, so the next build makes the finish of all its scenes again, and one approved
  before may move a little; it says which. A colour of a scene stands for one step of one ramp only.

A style may speak of light groups and icons that a scene does not have; the scene itself may not.
Values apply in this order, and tables are joined key by key: default, type, own style, its type, scene. Changing a
style makes `pw scene build` run the phases it touches. Icons are still drawn by code and a style cannot add any.

### Commands

| Command | Reads | Writes |
|---|---|---|
| `pw scene check3d <name>` | maps, `brief.md`, `review.json` | `review.json`, and an empty brief when there is none |
| `pw scene style <name>` | the default style | `styles/<name>/`, with every value commented out |
| `pw scene learn <name>` | a finished scene that the owner approved | `ramps.json` of its style; a material that is there stays |
| `pw scene maps <name>` | `model.py` | `maps/` and `scene.glb` (starts Blender; clear message when it is missing) |
| `pw scene paint-prompt <name>` | maps, style, `brief.md`, `model.py` | `to-paint/`: the text and the two renders to choose from (starts Blender when a script beside the model is newer than them) |
| `pw scene pixels <name>` | maps, painting | `plan/`, and a warning for each thing that clearly moved (none does not prove that nothing did) |
| `pw scene finish <name>` | maps, plan, painting (colours of the icons) | `finish/` |
| `pw scene desk <name>` | maps, plans, paintings, `look.json` | `desk.html`; with `--look`, `look.json` |
| `pw scene export <name>` | all of the above | `export/` |
| `pw scene build <name> [--from P]` | the scene file | runs what changed, then `review.html` |

Each prints the paths it wrote, and the same as JSON with `--json`, like the other `pw` commands.

`pw scene build` keeps in `build.json` what each phase read (files, settings, version of `pw`) and
wrote, also when a phase ran as a command of its own. A phase runs again when what it reads changed.

- A file changed by hand, such as a retouched `plan/pixels.png`, is kept and the later phases use it.
  If its phase has to run again, `build` stops and says so; `--from <phase>` writes over it. It stops too
  when a phase has files and `build.json` does not say who made them: `--from` a later phase accepts them.
- A phase that was cut short runs again, and so does one with a file missing.
- The model is rendered again when any file beside it changes, in its folder or below: code, pictures, data.
  Notes (`.md`, `.txt`) and files called `painting...` do not count, and files elsewhere are not watched.
- `--from <phase>` runs that phase and all after it, and does not look at the earlier ones. So it also
  serves to go on without Blender.
- Maps that were there before the first build are taken as they are. Without a `.py` file beside
  them, they always are.

**The light desk** (`pw scene desk <name>`) is one page, `desk.html`, with nothing beside it. It has sliders
for the weight and colour of each light group, for the shadows and for the finished colour. With other
paintings in `paintings/`, it also blends two of them, and a click takes a thing, or all of its material,
from another one. It works out the light in the browser as phase 5 does, and a test holds the two together.
The page copies its settings as text, which are those of `[guided.finish]`:

- `patch`, `brightness`, `contrast`, `saturation` and `warmth` come after the light;
- `haze` (0 to 1) is damp air over what is far, and `mist` (0 to 1) in the settings of a light shows its beam
  from the window to the ground. Both come after the light, in flat bands, in the colour of the sun or moon.
  Nobody has to paint them, and the painter must not: mist in the painting cannot be moved or taken away;
- `[guided.finish.paint]` has `base`, `with` and `amount` (0 to 1), `parts` (`door = "day"`, or
  `"material:oak" = "day"`) and `ground`, the painting that gives the sun or moon on the ground.
  The main painting is called `painting`. What is said of a thing goes over what is said of its material.

`pw scene desk <name> --look <text or file>` keeps them in `look.json`. The next build makes the finish
and the export again. A look holds every setting that the page has, so a later change of one of those in the
scene file or its style shows only when the look is made again or deleted. The desk chooses a still picture; light that changes while playing belongs to the
engine (D-M8-18).

`review.html` is one file with the still, the preview, the painting, the plan and the maps at whole zoom.
It names the object under the pointer, and lists the warnings and the items of `review.json`.

### `export/`, for a game engine

`background.png`, `shade.png`, `flames/`, `light_<group>.png`, `object.png`, `distance.png`, `normal.png`, `floor.png`,
`palette.gpl`, `ramps.json`, `scene.glb` (simplified model and camera) and `manifest.json`, which
also lists lights, importance and preview settings. `contact.png` and `plan.png` go along for later work on the picture.

All pictures are the size of the scene. `background.png` has no flames; each file of `flames/` is a
strip of frames, and the manifest gives its place, speed and light group. `object.png` (16 bits) holds
the numbers that the manifest lists. `distance.png` (16 bits) times `metres_per_step` gives metres, and 65535
means that there is nothing, such as open sky.
`shade.png` is the background as if no sun or moon fell on the ground: a shadow there shows it, so it can
never leave the light. It exists only when the painter laid sun or moon on the ground.
`falls` of a light is the way its sun or moon goes *in the picture*, from the window to the painted patch.
The painter may move it (42 degrees in the tavern), so shadows follow `falls`, not `direction`. It is null for lamps,
for a model with a real sun (it has no place), for several windows, and where too little of it shows: then `direction` holds.
Maps made before r6 gave a real sun a `position`: run `pw scene maps` again.
`no_shadow` lists the meshes of `scene.glb` that give light or let it through, such as flames and window glass.
`normal.png` is `(value - 128) / 127` per axis. `light_<group>.png` keeps the dark end:
light = `most * (value / 255)^2`. `preview.gif` shows it together, only in the colours of the still:
`[guided.preview]` sets `frames`, `fps`, `flicker` and `calm` (metres of near floor that stay still).

**Light in the engine.** At rest, the picture is `background.png` plus frame 0 of each flame.

- *Flicker*: `flicker` of a light holds two curves of relative change (0.03 is 3 % lighter). One loop
  lasts `frames / fps` seconds of `preview`, whatever the number of values. The two curves are out
  of step and share the room in soft patches, so that it never dims all at once. The preview
  multiplies them by `preview.flicker`, and each pixel by the share of its light that comes from the group.
- *Another strength, or a lamp put out*: `background.png` is already lit, so the engine changes it by the
  ratio of two gains. The light of a pixel is `L = sum(weight * light)` over the groups, with
  `t = smoothstep(log(L / dark) / log(bright / dark))` and `gain = floor + (gain - floor) * t`, all from
  `light_curve`; multiply by the new gain over the old one. The colour that each lamp adds (`tint`)
  is left out of this short form. On the tavern, with the fire at 0.4 or 1.5 instead of 3.6, it is within 1.5
  levels of L on average of what `finish` gives (3.5 for one pixel in twenty).
- A flame whose `group` is empty has no lamp near it. A `lamp-<n>` is a flame too small to move.

`export` refuses a still that was made with other `[guided.finish]` settings.

`pw scene layers` can use these masks too: `mask = "fire"` in a `[[light]]` replaces the reach guessed
from its place.

**Light on a 2D character** needs only that export:

1. The drawing stands upright at its floor position, and gets some volume: from a normal map if
   it has one, otherwise each row is treated as half a cylinder.
2. For each of its pixels, the engine asks the hidden model whether each light reaches that point.
3. The answer moves the pixel along its colour ramp. The character's shadow on the floor is the same
   question asked from the floor.

The test in Godot 4.7 (T93, `tests/fixtures/engine/`) does this with the engine's own lamps and shadows and
keeps the 256 colours. An early proof lit the wrong side and let the shadow leave the moonlight; four
checks on its frames hold both. What it taught:

- A lamp of `power` p gives a pale surface about `0.55 * p / (4 * pi^2 * d^2)` at d metres, in the units of the
  light maps, before its `weight`.
- `light_<group>.png` of a painted sun or moon does not show the painted patch: use `shade.png` for it.
- Mist and haze are already in `background.png`. A character walks in front of them, not through them, until
  the export has them apart.
- Light from behind reaches only the edge of a drawing. Bars show wide across a body only when the window
  is on the camera's side of it, which is decided in the 3D model.

## 6. Risks & Validation

| Risk | Likelihood | Impact | Mitigation | Validation |
|------|-----------|--------|------------|------------|
| Moving the prototype into `src/` changes the approved look | High | High | Port one phase at a time against frozen files of the prototype. Undo: each phase is its own commit | integration: colour difference per phase |
| Rules tuned on one tavern fail on an exterior | High | High | The square is built before the defaults are called final; failures become rules by role | manual: owner's side-by-side judgement |
| The painting moves things away from the 3D | Med | High | Measure the drift between painting edges and object edges, and warn with the object's name | unit: a shifted painting is reported |
| Blender is missing or a different version | Med | Med | It is only needed for `pw scene maps`; every other phase works from saved maps | unit: message when it is absent |
| `scipy` and OpenCV make the install heavier | Low | Low | Optional extra `[scene3d]`; the rest of `pw` never imports it | unit: import check without it |
| Test files make the repository heavy | Med | Med | Frozen tavern at most 16 MB; later scenes keep maps at 4x, compressed | size gate in T83 |
| Commercial art ends up in the repository | Low | High | The measuring script writes only numbers and refuses an output folder inside the repository for images | unit, and a look at the diff |
| The light in the painting contradicts the 3D | Med | Med | Lit render and list of lights in the prompt (T92). Undo: the plain render still works | manual: same scene painted both ways |

# Conversion criteria

How to judge a painted scene once `pw normalize` has turned it into pixel art. Every
converted scene is reviewed against the same list, zone by zone, and the list grows with
every review round. A failure is fixed in one of two places: the **algorithm** (pw), when
the source was fine and the conversion broke it, or the **prompt**, when the source asks
for something pixels at this size cannot hold. Rule ids point to the research
(`docs/research/`); `check` names the automatic check where one exists.

What a good scene needs before conversion (camera, scale, light) is in
[scene norms](scene-norms.md); the painting style that converts well is in
[painted scenes](painted-scenes.md).

## How to review

1. Look at the whole scene at x3, then at a squint (or 25 % size): does it read?
2. Split it into zones: ceiling, walls, floor, each main object, each light. Zoom x8 on each.
3. In each zone, go down the list below. Note every failure with its zone, the
   criterion id and whether the fix is algorithm or prompt.
4. Count failures per criterion across scenes: a criterion that fails in many scenes is
   an algorithm task; one that fails in a single style is a prompt task.

## The criteria

| Id | Criterion | Passes when | Rule / check | Usual fix |
|---|---|---|---|---|
| C1 | Readability | every object reads by its silhouette at x1; the scene reads at 25 % | R-READ-1, R-VAL-1 | prompt: fewer, bigger props |
| C2 | Grid and palette | one colour per pixel, all from the scene palette | R-PIX-1, `palette` | algorithm |
| C3 | Outlines | outline pixels are a darker tone of the object (selout), not black; lit side lighter or absent | R-PIX-9, R-STYLE-4 | algorithm |
| C4 | Unbroken lines | 1 px outlines and thin parts (railings, legs, hinges) have no gaps or dashes | R-PIX-4 | algorithm |
| C5 | Straight lines and diagonals | straight edges step evenly (2,2,2 or 2,1,2,1), never 1,3,2; this holds for ink lines and for edges of filled shapes (a thick beam, a handrail) | R-PIX-4, `line-runs` | algorithm |
| C6 | Corners | no doubled corners (L-shaped clumps) on 1 px lines; box corners are sharp | R-PIX-4, `line-runs` | algorithm |
| C7 | Edges | an edge between two areas is one pixel of one side or the other, never long runs of in-between colour (smears); AA only on curves, run no longer than the step | R-PIX-8 | algorithm |
| C8 | Stray pixels | no orphans or 1-2 px specks except meant ones (glints, sparks, stars) | R-PIX-3, `orphans` | algorithm |
| C9 | Clusters and texture | stone, wood and plaster texture made of deliberate clusters, not noise; no checkerboard noise | R-PIX-3, R-PIX-7 | prompt (flat tones), then algorithm |
| C10 | Ramps | each material has a ramp of 3-5 tones, light monotonic, hue shifting cool in shadow and warm in light | R-PIX-2, `ramps` | algorithm (palette) |
| C11 | Banding | no parallel stair-stepped bands of adjacent tones | R-PIX-5, `banding` | algorithm or prompt |
| C12 | Shading | light comes from the scene's lights, not from the outline inward (no pillow shading) | R-PIX-6 | prompt |
| C13 | Light sources | flames, lamps and windows keep their brightest colours and a clear core; their glow falls off in steps, not mud; they can be animated (`[[flame]]`, `[[light]]`) | R-STYLE-4 | algorithm (protect accents), prompt |
| C14 | Shadows | cast and contact shadows read as shapes with a clear edge, in a coloured dark, not grey | R-STYLE-4 | prompt |
| C15 | Small objects | objects of 3-8 px (mugs, jugs, hinges) keep a recognisable shape or are dropped on purpose | R-READ-1 | prompt: bigger props; algorithm: keep detail |
| C16 | Depth | contrast and detail fall off with distance; the foreground is not flatter than the back | R-DEPTH-1 | prompt |
| C17 | Style consistency | outline weight, tone count and texture density are the same in every object and every scene | R-STYLE-* | prompt + game palette |
| C18 | Walkable floor | the floor where characters walk is calm (few strong lines) so sprites stand out | scene norms | prompt |

## Logging a review

For each scene write one table: zone, criterion, pass/fail, note, fix (algorithm or
prompt). Keep before/after crops at x8 next to it, labelled. A fix to the algorithm adds
a test that fails without it.

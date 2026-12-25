# The square by day

The third scene of the shared style (`status/m8/spec.md`, D-M8-19): outdoors, by day, two screens wide.
It is a test, not part of any game.

**Provisional**: its owner has not approved it yet. Do not measure the style on it, and replace it here if
it changes.

| File | What it is |
|---|---|
| `model.py`, `brief.md` | The 3D model as `pw scene maps` runs it, and what it stands for |
| `maps/` | Its maps. `maps.npz` is packed harder than the command does it (LZMA, distances to 0.2 mm) |
| `painting.jpg` | The lit render, painted by an image model in two halves and joined (see below) |
| `scene.toml`, `look.json` | The settings: the scene file, and what its owner chose on the light desk |
| `still.png` | The finished still, 640x180, 256 colours |

## Lessons

- Two screens need a longer lens. With the 230 px of one screen, 640 px see 108 degrees, and what stands at
  the sides comes out fat. Multiply the lens and every depth by the same number: the composition stays, and
  lanterns, doors and chairs get their own shape back.
- An image model paints 16:9. Give it two halves that share 80 px, the second one with the first beside it.
  Match the colours by kind of thing in the shared part, and cut where the two differ least.
- Walls with scars or dressed stones have the role `plain`. The role `stone` draws every stone round, and the
  scars are lost.
- A square lantern is not `round`, or it gets a ring.
- Chairs before a wall of their own colour need `importance`: the gaps between their bars turn dark.
- The crown of a tree above the frame still throws its shadow. A solid mass gives one plain stain; small
  bunches with sun between them read as leaves. Here the painted stain was changed for the new shadow
  outside `pw`, by dividing the paving by the tone of the shade.
- Outdoors, use `haze` and not `mist`.

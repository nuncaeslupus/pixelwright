# A flat character in the light of the tavern, in a real engine

The test of T93 (`status/m8/plan.md`): is `pw scene export` enough for a game engine? `godot/` is a throwaway
Godot 4.7 project, not a plugin and not part of a game. It reads only the export.

| File | What it is |
|---|---|
| `empty.png` | The room with nobody in it |
| `moon-off.png`, `moon-on.png` | The character past the window, without and with the moon on them |
| `bench.png` | The character behind the bench |
| `where.json` | The corner of the drawing in each frame |
| `godot/` | The project; `character.png` is a stand-in made with an image model |

`tests/guided/test_engine_frames.py` measures the four pictures and needs no engine. To make them again:

1. A scene with the maps and `painting.png` of `../guided/tavern`, and beside them `look.json` and `paintings/` of its `look/`.
2. `scene.glb` in that folder: `pw scene maps` on a copy of `scene_model.py`, in another scene, so that the
   approved maps stay.
3. `pw scene build <name>`, then, with a screen or `xvfb-run -a`:
   `godot --path tests/fixtures/engine/godot -- <export folder> <where to write>`; add `film` for a walk.

How it works: the model of the export stays hidden, with the lamps of the manifest. Godot renders it at
320x180 to answer how much of each lamp reaches each pixel of the character, and which light the
character takes from the floor. Two small shaders apply the answers and choose the nearest colour of the palette.

Left out on purpose: walking frames, the flicker of the room, and a relief map for the character, whose
rows count as half cylinders.

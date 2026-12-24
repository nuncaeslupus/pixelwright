# The approved tavern

Test data for M8 (`status/m8/spec.md`): one scene, from the 3D model to the still its owner approved.
It is a test, not part of any game.

| File | What it is |
|---|---|
| `model.py` | The 3D model (Blender). Its noise now has a fixed seed; the maps were rendered before that, so the edges of the stones differ in about 3.5 % of the pixels |
| `scene_model.py` | The same model as `pw scene maps` runs it: it adds what each thing is. `../blender.json` is what that command measured against the maps below |
| `maps/maps.npz` | `object`, `distance`, `normal` at 1920x1080; `light_fire`, `light_candles`, `light_moon` at 960x540. No `contact` or `floor`: the prototype did not have them |
| `maps/objects.json` | The objects in the contract's form (T84). Boxes come from `model.py`; roles as phase 4 reads them |
| `painting.jpg` | The render of that model, painted by an image model |
| `plan/` | Phase 4: `base.png` (the painting reduced as before), `pixels.png`, `plan.npz` |
| `finish/still.png` | Phase 5: the first approved still, 320x180, 256 colours |
| `finish/lit.png` | The same picture before its colours were reduced to 256 |
| `look/` | The look its owner chose later on the light desk, and the reference from then on: `look.json`, the second painting (made from the render in its own light, saved smaller) and `still.png` |
| `settings.json` | The settings of `finish` that give that still |
| `prototype/` | The scripts that made it and their own description of the objects. Reference for porting each phase, never imported |

The prototype scripts, fed with these files, give `pixels.png` with a mean colour difference (Lab) of 0.01
and the still with 0.2, 0.6 % of the pixels over 5. Do not store the light smaller: at 640x360 the
still already moves by more than 1.

## Lessons

**Any scene**

- The painting is made over a render, never from a 3D file: the image model keeps the shapes of a picture
  to about a quarter of a final pixel.
- The 3D decides what each pixel is; the painting gives colour and texture. Rules read what a thing is
  (its role), never where it is.
- Give every zone a similar amount of contrast. One sharp chair in a soft room looks pasted on.
- A line between two things is a darker tone of them, one pixel wide and without gaps. Pure black and
  double-width lines look like a comic.
- Relighting keeps the painter's colours: move them lighter or darker, do not tint them.
- A rare colour (a green bottle) must count as much as a common one when choosing the palette.

**Interiors**

- Nothing thinner than two final pixels in the model.
- Check the room as a place that people use and that stands up: free way to doors and stairs, braces that
  carry something, ropes tied to something, someone who can reach the lamps.
- Rails keep one width at any slope. Very small props are drawn as icons, symmetric when the thing is round,
  with the outline inside their shape.

**Animation**

- Flames move; the light around them changes little, in patches out of step, and leaves large flat areas alone.

# The approved crypt

The second scene of the shared style (`status/m8/spec.md`, D-M8-19): a burial crypt with other
light, other things and other colours than the tavern. It is a test, not part of any game.

| File | What it is |
|---|---|
| `model.py`, `brief.md` | The 3D model as `pw scene maps` runs it, and what it stands for |
| `maps/` | Its maps. `maps.npz` is packed harder than the command does it (LZMA, distances to 0.2 mm) |
| `painting.jpg` | The even daylight render, painted by an image model, saved smaller. It is not in the look: it put the moon on the wrong flagstones |
| `paintings/lit.jpg` | The render in the light of the scene, painted by the same model. The look starts from it |
| `scene.toml`, `look.json` | The settings: the scene file, and what its owner chose on the light desk |
| `still.png` | The finished still, 320x180, 256 colours |

## Lessons

- A dark scene starts from the painting of the lit render. A painter told in words where the moon falls puts
  it somewhere else.
- The place gave the blue light a source: a barred shaft on the camera's side, whose bars fall on the
  floor where a character walks.
- Raise a door on steps when something stands in front of it.
- A painter draws a candle wider than the model. Its dark outline has to go with it.
- A skull of 9 pixels is an icon: painted eyes come out as torn dark patches.
- Mist is not asked of the painter. The maps know which air the moon crosses, so the finish adds as much as is
  wanted, and it can be taken away. The model only has to put the window where the beam looks good.
- A chain is 2 or 3 pixels wide: painted links come out as a dotted line, so it is an icon too.

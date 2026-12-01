# Local scene recipes

Which recipe to use for which scene, on a local GPU (tested on an RTX 4060 Laptop, 8 GB)
or with Retro Diffusion. Each recipe is the short version of what survived the test rounds
of November 2026; the details live in the linked pages:
[painted scenes](painted-scenes.md) (prompts, colours, lights),
[scenes in layers](scenes.md) (`pw scene`), [scene norms](scene-norms.md) (what a good
scene needs), [ComfyUI](comfyui.md) (models and presets), and the benchmarks
([local GPU](../benchmarks/local-gpu-2026-11.md),
[Retro Diffusion](../benchmarks/retro-diffusion-2026-11.md)).

## Pick a recipe

| You want | Recipe | Time |
|---|---|---|
| An invented background with mood (crypt, tavern, forest) | [A. Painted scene](#a-painted-scene) | ~5 min (3 seeds) |
| A scene with props and characters that move | [B. Scene in layers](#b-scene-in-layers) | A + one run per prop |
| A real place, or a piece that must look like a real one | [C. Real place](#c-real-place) | hours, by parts |
| Sprites, character sizes, sprite animation | [D. Retro Diffusion](#d-retro-diffusion) | ~1 min, paid |
| A fast composition draft | `flux-schnell` + pixel-art LoRA 0.8, 4 steps | ~14 s |

Every recipe ends the same way: 128 colours per scene, then the game palette
([colour](#colour)), then lights and animation as layers ([animation](#animation)).

## A. Painted scene

1. Preset `chroma` (Chroma1-HD fp8, Apache-2.0), 26 steps, cfg 3.8, 1280x720 (the 320x180
   canvas x 4), no LoRA. About 90 s per image.
2. Prompt = the "256-colour VGA point-and-click adventure background" preamble + the
   scene + the light + the negative prompt, all in
   [painted scenes](painted-scenes.md#the-prompt-has-four-parts).
3. Describe the layout in words: what is where (left wall, door at the centre, torch on
   the right). It gave composition control in every seed and was the biggest single win;
   style words and colour names barely change anything.
4. Three seeds, pick one. Reject seeds that draw a small scene floating on a flat
   background.
5. Never ask for a vignette, a palette or "edge to edge" in the prompt: add them after.

## B. Scene in layers

Generate the empty background, each prop and each character separately, then compose with
`pw scene` ([scenes in layers](scenes.md)).

1. **One camera for the whole game.** Eyes at 1.6 m; the horizon is the eye line. Run
   `pw scene analyze` to read the background's horizon from its vanishing point.
2. **A scale reference per scene** (`[scene.scale]`: a door or a person). Adult height in
   px = 1.09 x (feet row - horizon row).
3. **Ask every prop with the background's camera and horizon.** A three-quarter tomb on a
   frontal room looks wrong; the same tomb asked "at eye level" fits.
4. **Contact shadows** under props and characters, on the floor only.
5. **Characters in two or three sizes, each a simplified redraw.** Pixel art cannot be
   downscaled; the engine picks the nearest size and scales at most ~15 %.
6. A prop that changes (a tomb opening) is two objects, closed and open, or an animation
   that ends in the new state.

## C. Real place

What worked for a real city square after photo image-to-image and detailed text prompts
both failed (full list: [scene norms 37-45](scene-norms.md#real-places-from-a-3d-model)).

1. **Brief and references.** Write what must be there and which liberties are allowed.
   Photos are for measuring only; copyrighted ones never enter a repository, and CC BY-SA
   photos used as generator input would make the art share-alike.
2. **Line sketch at game resolution** with the camera worked out. Review composition
   here: it is the cheapest place to fix it. Draw texture hints (cobbles, bark) inside
   outlines, or the model fills them with the wrong material.
3. **Shape from a 3D model.** Simple shapes with real measurements (a height map for a
   flat front), rendered with the scene's own camera at the piece's real place, plus a
   material map. Generate with SDXL depth ControlNet + pixel-art LoRA, several seeds, at
   8x8 generator pixels per scene pixel; reduce one colour per cell.
4. **Look from Chroma.** SDXL on depth gives the right shape but flat, simple pixel art.
   Run Chroma image-to-image over it at low strength with an exact description of the real
   piece, and name what must not appear in the negative prompt ("columns, pillars",
   "ivy"). Higher strength adds colour but invents doors and columns; Chroma over the bare
   3D relief comes out grey and flat.
5. **Combine and repair by parts.** No seed is perfect: mix seeds per material through the
   material map. Small pieces the pass loses (lamps) are pasted back from the earlier
   version as a layer.
6. **Colour from the model, never from the prompt.** A colour word spreads ("green door"
   gave a green statue). Each material gets its own ramp; `pw recolor` swaps one later.
   Mixing materials must not flatten texture or repaint carving: check with `pw measure`
   against the reference scene.

Post-processing does not add a look the generation lacks: a flat facade recoloured with
the crypt's seven colour families still read as flat. Change the base generation.

## D. Retro Diffusion

Native pixel art with real 1x1 pixels (paid API; check its terms before commercial use).

- `rd_pro__default` for 48x80 sprites; `rd_pro__fantasy` for scenes (max 256 px);
  `rd_plus__environment` for 320x180 (vivid, simpler).
- Pass the palette as `input_palette` (a 1-row PNG); hex codes in the prompt are ignored.
- Smaller character sizes: `rd_pro` with the big sprite as `reference_images`. 36x60 from
  48x80 worked; 24x40 came out small and noisy. Ask the figure to fill the frame.
- Animation: `rd_advanced_animation__custom_action` on a sprite (8 frames). Widen the
  frame (96x80) when the action needs room for a prop. Expect hand touch-ups.
- Did not work: a pro -> plus image-to-image chain (odd objects), `remove_bg` (failed on
  2 of 3 sprites), inpainting above 256x256.
- `pw normalize` can mis-read the grid of native-resolution output: check the result size.

## Colour

- **128 colours per scene.** 24 melts stone, grass and sky into flat blocks; 128 looks
  like 256, because a scene uses about 120.
- **One common game palette**, built from approved scenes by quota:
  `pw palette discover --asset <scenes...> --per-image 58 --name game`. Each scene adds
  its own colours, plus its 4 brightest highlights and 2 blacks; near-duplicates merge.
  Two scenes gave 124 colours. A palette fitted jointly over all scenes fails: big areas
  (grass) take the colours and the crypt loses its flame oranges. Rebuild after each
  approval, then normalize the earlier scenes again.
- **Exaggerate the light colours.** Real light looks monotonous: push warm light warmer,
  shadows cooler, and add accent colours. Static light is painted; moving light is a mask.

## Animation

From cheapest to hardest, always in the game palette (no new colours):

1. **Moving light** (`[[light]]` in `pw scene`): each light flickers on its own rhythm and
   changes pixels to the scene colour of the same hue; one curve drives a flame and its
   light.
2. **Flames as procedural frames** (`[[flame]]`): the fire's own colours flow upwards;
   light flicker alone does not move the fire. Shape: teardrop, sway growing with height,
   no dark outline.
3. **One-pixel moving things** (water threads, drops): drawn by a script from the
   geometry, never generated. Each fall gets its own pixel column; sway at most two
   columns; a drop's loop = fall height / speed in whole frames.
4. **Characters**: keyframes per action from a pose guide (OpenPose ControlNet locally, or
   Retro Diffusion). A local video model (Wan 2.1 1.3B) is still to test.

A loop lasts a common multiple of all its cycles, so nothing jumps at the loop point.

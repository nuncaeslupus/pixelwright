"""Phase 6: the finished scene as files that a game engine loads, and a GIF that shows it alive.

What changes while someone plays is the engine's work (D-M8-18). Here goes what it needs: the
picture without its flames, the flames apart, how far each light reaches, and what is where.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt
from PIL import Image
from scipy import ndimage as nd

from pixelwright.guided import GuidedError
from pixelwright.guided.blend import to_lab, to_rgb
from pixelwright.guided.finish import (
    FinishSettings,
    GroupLight,
    Relight,
    light_at_scene_size,
    settings_text,
)
from pixelwright.guided.maps import Maps
from pixelwright.guided.pixels import load_plan as load_phase_4
from pixelwright.guided.raster import GLOWING, Floats, Ints, Mask, Raster
from pixelwright.guided.redraw import CandleShape, draw_candle

Bytes = npt.NDArray[np.uint8]
VERSION = 1
CANDLE_FRAMES = 8
SMALLEST_FIRE = 6  # px: less than that is a lamp, which does not move
AROUND = 4  # px around a candle that its flame may touch
SEEN = 6  # levels: a sprite is opaque where it differs this much from what is behind
QUIET = 4  # levels: a pixel that moves less than this keeps its colour, so flat areas do not blink
HUE = (1.0, 2.5, 2.5)  # a lamp makes things lighter or darker, not another colour
FAR = 1e-3  # share of ground in reach below which the nearest counts instead
AROUND_PATCH = 12  # px: how far the ground beside the sun or moon says what is under it
PALE_EDGE = 4  # px around the sun or moon where it may still show
COLD = 12  # Lab: this much bluer than the ground around is all sun or moon
DRAWN = 0.2  # of what the sun or moon shows in the stone, how much stays without it
IN_SIGHT = 30  # px of sun or moon on the ground: with less, where it comes from is a guess
NOTHING = 65535  # distance where there is no object, such as open sky
LIGHT_CURVE = ("dark", "bright", "floor", "gain", "tint", "props")  # what an engine works out again


@dataclass(frozen=True)
class PreviewSettings:
    """`[guided.preview]` of the scene file."""

    frames: int = 32
    fps: int = 10
    flicker: float = 2.0  # 0: only the flames move; 1 is hardly seen in 256 fixed colours
    calm: float = 9.5  # metres: the floor nearer than this does not flicker


@dataclass
class Sprite:
    name: str
    group: str  # the light it goes with
    at: tuple[int, int]
    fps: float
    frames: list[Bytes]  # RGBA


@dataclass
class Export:
    background: Bytes
    palette: Bytes
    sprites: list[Sprite]
    pictures: dict[str, npt.NDArray[Any]]  # file name -> 8 or 16 bits
    curves: dict[str, list[list[float]]]
    manifest: dict[str, Any]
    preview: list[Ints]  # palette numbers


def settings_from(raw: Mapping[str, object]) -> PreviewSettings:
    """`[guided.preview]` over the defaults."""
    kinds = {f.name: type(f.default) for f in fields(PreviewSettings)}
    values: dict[str, Any] = {}
    for key, value in raw.items():
        if key not in kinds:
            raise GuidedError(f"[guided.preview] has no setting {key!r} ({', '.join(kinds)})")
        whole = kinds[key] is int
        if isinstance(value, bool) or not isinstance(value, int if whole else int | float):
            raise GuidedError(f"[guided.preview] {key} must be a number, got {value!r}")
        if not (1 if whole else 0) <= value <= (240 if whole else 1000):
            raise GuidedError(f"[guided.preview] {key} is out of range: {value!r}")
        values[key] = value
    return PreviewSettings(**values)


def export(
    maps: Maps,
    painting: Image.Image,
    plan: Mapping[str, npt.NDArray[Any]],
    still: Bytes,
    behind: Floats,
    lit: FinishSettings,
    settings: PreviewSettings | None = None,
) -> Export:
    """`plan` is what phase 4 saved; `still` and `behind` (before the small candles), phase 5."""
    settings = settings or PreviewSettings()
    raster = Raster.build(maps, painting)
    colours = np.unique(still.reshape(-1, 3), axis=0)
    fire = plan["fire"].astype(bool)
    background = still.copy()
    sprites = _candles(raster, plan["candles"], still, behind, colours, background, settings)
    sprites += _fires(raster, fire, still, colours, background, settings)
    owner = plan["owner"].astype(np.int64)
    pictures, scales = _maps(raster, owner)
    light = Relight(raster, lit)
    patch = light.level(plan["picture"].astype(float))[1]
    shade = _shade(background, patch, light.flat, colours) if patch.any() else None
    if shade is not None:
        pictures["shade.png"] = shade
    curves = _curves(light, sprites)
    preview = _preview(raster, light, plan["picture"], background, colours, sprites, curves,
                       settings)  # fmt: skip
    manifest = _manifest(maps, owner, sprites, scales, curves, settings, lit,
                         _falls(raster, patch))  # fmt: skip
    return Export(background, colours, sprites, pictures, curves, manifest, preview)


# --- flames -----------------------------------------------------------------------------


def nearest(picture: npt.NDArray[Any], colours: Bytes) -> Ints:
    """The palette number for every pixel; hue counts more than light."""
    if not picture.size:
        return np.zeros(picture.shape[:-1], np.int64)
    away = _seen(picture)[..., None, :] - _seen(colours)
    out: Ints = (away**2).sum(-1).argmin(-1)
    return out


def _seen(rgb: npt.NDArray[Any]) -> Floats:
    flat = (np.clip(rgb, 0, 255).reshape(1, -1, 3) / 255).astype(np.float32)
    lab: Floats = cv2.cvtColor(flat, cv2.COLOR_RGB2LAB).astype(float) * HUE
    return lab.reshape(rgb.shape)


def _candles(
    raster: Raster, candles: npt.NDArray[Any], still: Bytes, behind: Floats, colours: Bytes,
    background: Bytes, settings: PreviewSettings,
) -> list[Sprite]:  # fmt: skip
    """Small candles, wax and all: phase 4 kept the picture before it drew them."""
    (h, w), out = raster.shape, []
    for n, row in enumerate(candles):
        x, top, bottom, flame, width = (int(v) for v in row[:5])
        shape = CandleShape(x, top, bottom, flame, width, (row[5], row[6], row[7]))
        ys = slice(max(0, top - flame - AROUND), min(h, bottom + 2))
        xs = slice(max(0, x - AROUND), min(w, x + width + AROUND))
        base = behind[ys, xs]
        moved = np.abs(still[ys, xs] - base).max(-1) > SEEN
        background[ys, xs][moved] = colours[nearest(base, colours)][moved]
        frames = []
        for f in range(CANDLE_FRAMES):
            whole = behind.copy()
            draw_candle(whole, shape, f + 3 * n)
            drawn = whole[ys, xs]
            seen = np.abs(drawn - base).max(-1) > SEEN
            frames.append(_rgba(colours[nearest(drawn, colours)], seen))
        out.append(Sprite(f"candle-{n + 1}", _lamp_beside(raster, x, top), (xs.start, ys.start),
                          settings.fps / 2, frames))  # fmt: skip
    return out


def _fires(
    raster: Raster, fire: Mask, still: Bytes, colours: Bytes, background: Bytes,
    settings: PreviewSettings,
) -> list[Sprite]:  # fmt: skip
    """Bigger fires sway inside the shape they were painted in, in their own colours."""
    apart, _ = nd.label(nd.binary_dilation(fire))
    h, w = fire.shape
    yy, xx = np.mgrid[:h, :w]
    out: list[Sprite] = []
    small = 0
    gone = np.zeros_like(fire)
    for n, box in enumerate(nd.find_objects(apart), 1):
        mask = (apart == n) & fire
        gone |= mask
        if mask.sum() < SMALLEST_FIRE:
            small += 1
            at = (box[1].start, box[0].start)
            out.append(Sprite(f"lamp-{small}", _lamp_beside(raster, *at), at, settings.fps,
                              [_rgba(still[box], mask[box])]))  # fmt: skip
            continue
        tall = box[0].stop - box[0].start
        up = np.clip((box[0].stop - yy) / tall, 0, 1)
        reach = 0.4 + 1.5 * min(1, tall / 20)
        frames = []
        for f in range(settings.frames):
            a = 2 * np.pi * f / settings.frames
            dx = np.rint(reach * up * np.sin(2 * a + yy * 0.75 + n * 2)).astype(int)
            dy = np.rint(0.9 * up * np.sin(3 * a + xx * 0.9 + n)).astype(int)
            sy, sx = np.clip(yy + dy, 0, h - 1), np.clip(xx + dx, 0, w - 1)
            ok = mask & mask[sy, sx]
            moved = still.copy()
            moved[ok] = still[sy, sx][ok]
            frames.append(_rgba(moved[box], mask[box]))
        at = (box[1].start, box[0].start)
        x, y = at[0] + (box[1].stop - at[0]) // 2, at[1] + tall // 2
        out.append(Sprite(f"fire-{len(out) - small + 1}", _lamp_beside(raster, x, y), at,
                          settings.fps, frames))  # fmt: skip
    if gone.any():
        wide = nd.binary_dilation(gone).astype(np.uint8)
        filled = cv2.inpaint(background, wide, 3, cv2.INPAINT_TELEA)
        background[gone] = colours[nearest(filled, colours)][gone]
    return out


def _rgba(rgb: npt.NDArray[Any], seen: Mask) -> Bytes:
    return np.dstack([np.where(seen[..., None], rgb, 0), seen * 255]).astype(np.uint8)


def _lamp_beside(raster: Raster, x: float, y: float) -> str:
    """The light group whose lamp is nearest to a flame on the screen."""
    best, group = np.inf, ""
    for lamp in raster.maps.lights:
        if lamp.kind == "point" and lamp.position and lamp.position[1] > raster.maps.camera.eye[1]:
            away = float(np.hypot(*(raster.project(lamp.position) - (x, y))))
            if away < best:
                best, group = away, lamp.group
    return group


# --- maps at the size of the scene ------------------------------------------------------


def _maps(raster: Raster, owner: Ints) -> tuple[dict[str, npt.NDArray[Any]], dict[str, float]]:
    """Every map with one value per pixel, taken where the thing that owns the pixel shows."""
    maps, k = raster.maps, raster.k
    own = raster.ids == np.repeat(np.repeat(owner, k, 0), k, 1)
    own |= np.repeat(np.repeat(raster.share(own) == 0, k, 0), k, 1)

    def mean(a: npt.NDArray[Any]) -> Floats:
        use = own if a.ndim == 2 else own[..., None]
        out: Floats = raster.cells(a * use).sum(2) / raster.cells(use).sum(2)
        return out

    distance, normal = mean(maps["distance"]), mean(maps["normal"] / 127)
    scales = {"distance": max(float(distance.max()), 1e-6) / (NOTHING - 1)}
    pictures: dict[str, npt.NDArray[Any]] = {
        "object.png": owner.astype(np.uint16),
        "distance.png": np.where(owner > 0, np.rint(distance / scales["distance"]), NOTHING).astype(
            np.uint16
        ),
        "normal.png": np.rint(np.clip(normal, -1, 1) * 127 + 128).astype(np.uint8),
    }
    for name, most in (("floor", 255), ("contact", 1)):
        if name in maps.arrays:
            m, (h, w) = maps.multiple(name), raster.shape
            small = maps[name].reshape(h, m, w, m).mean((1, 3)) * most
            whole = (small > 127) * 255.0 if name == "floor" else np.rint(small)
            pictures[f"{name}.png"] = whole.astype(np.uint8)
    for names in maps.light_groups().values():
        for name in names:
            light = light_at_scene_size(maps, name)
            scales[name] = max(float(light.max()), 1e-6)
            pictures[f"{name}.png"] = np.rint(255 * np.sqrt(light / scales[name])).astype(np.uint8)
    return pictures, scales


def _shade(background: Bytes, patch: Floats, ground: Mask, colours: Bytes) -> Bytes | None:
    """The background as if no sun or moon fell on the ground: what a shadow shows there. What is
    lighter or colder than the ground around comes down to it; joints and cracks stay. None when
    no ground is out of that light: then nothing says how it looks without."""
    lab = to_lab(background.astype(float))
    near = nd.binary_dilation(patch > 0.2, iterations=PALE_EDGE) & ground

    def usual(where: Mask) -> Floats:
        weight = where.astype(float)
        sums = [nd.gaussian_filter(lab[..., c] * weight, AROUND_PATCH) for c in range(3)]
        total = nd.gaussian_filter(weight, AROUND_PATCH)
        mean = np.stack(sums, -1) / np.maximum(total, 1e-9)[..., None]
        # far from all of it, in the middle of a wide light: what the nearest of it has
        y, x = nd.distance_transform_edt(~where, return_distances=False, return_indices=True)
        amount = (total / (total + FAR))[..., None]
        out: Floats = amount * mean + (1 - amount) * mean[y, x]
        return out

    beside = ground & ~near
    if beside.sum() < IN_SIGHT:
        return None
    stone = usual(beside & (lab[..., 0] >= usual(beside)[..., 0] - 0.5))  # without its joints
    over = np.maximum(lab[..., 0] - stone[..., 0], 0)
    bluer = (stone[..., 2] - lab[..., 2]) / COLD
    over *= np.clip(3 * bluer + 0.6, 0, 1)  # what a fire lights there is warm, and stays
    cold = np.clip(bluer - 0.3, 0, 1)
    fade = np.clip(nd.gaussian_filter(near.astype(float), 2) * 2 - 1, 0, 1)
    lab[..., 0] -= (1 - DRAWN) * over * fade
    lab[..., 1:] += (cold * fade)[..., None] * (stone - lab)[..., 1:]
    out, changed = background.copy(), near & (np.maximum(over / 4, cold) * fade > 0.1)
    out[changed] = colours[nearest(to_rgb(lab), colours)][changed]
    return out


def _falls(raster: Raster, patch: Floats) -> dict[str, list[float]]:
    """The way the sun or moon goes in the picture, from its window to where it was painted on the
    ground: the painter may have moved it, and shadows must follow the picture."""
    maps, cam = raster.maps, raster.maps.camera
    suns = [lamp for lamp in maps.lights if lamp.kind == "sun"]  # two windows are two lamps
    y, x = np.nonzero(patch > 0.5)
    if len(suns) != 1 or suns[0].position is None or len(x) < IN_SIGHT:
        return {}
    depth = raster.cells(maps["distance"]).mean(2)[y, x]
    across = (x + 0.5 - raster.shape[1] / 2) * depth / cam.focal_px
    down = (y + 0.5 - cam.horizon) * depth / cam.focal_px
    spot = np.array(cam.eye) + np.stack([across, depth, -down], -1).mean(0)
    way = spot - np.array(suns[0].position)
    way /= np.linalg.norm(way)
    return {suns[0].group: [round(float(v), 4) for v in way]} if way[2] < 0 else {}


def mesh_name(thing: str, material: str) -> str:
    """The mesh of `scene.glb` that holds an object: `_simplified` joins them by kind."""
    return f"{thing.split('.')[0]} {material}".strip()


# --- the preview ------------------------------------------------------------------------


def _curves(light: Relight, sprites: list[Sprite]) -> dict[str, list[list[float]]]:
    """How each light moves, for one loop: a fire more than candles, the sun and moon not at all.
    Two curves out of step share the room, so that it never dims all at once."""
    a = 2 * np.pi * np.arange(32) / 32
    fire = [
        0.03 * np.sin(2 * a) + 0.025 * np.sin(3 * a + 1) + 0.02 * np.sin(5 * a + 2),
        0.03 * np.sin(2 * a + 2.6) + 0.025 * np.sin(3 * a + 4) + 0.02 * np.sin(4 * a),
    ]
    candle = [0.006 * np.sin(2 * a + 2.5) + 0.004 * np.sin(3 * a)] * 2
    fires = {s.group for s in sprites if s.name.startswith("fire")}
    small = {s.group for s in sprites} - fires
    return {
        group: [[round(float(v), 5) for v in c] for c in (fire if group in fires else candle)]
        for group in light.strengths
        if group in fires | small
    }


def _preview(
    raster: Raster, light: Relight, picture: npt.NDArray[Any], background: Bytes,
    colours: Bytes, sprites: list[Sprite], curves: dict[str, list[list[float]]],
    settings: PreviewSettings,
) -> list[Ints]:  # fmt: skip
    """The way an engine would show it: light over the background, then the flames. Every pixel
    takes one of the still's colours."""
    h, w = raster.shape
    level, patch = light.level(picture.astype(float))
    near = raster.cells(raster.maps["distance"]).mean(2) < settings.calm
    yy, xx = np.mgrid[:h, :w]
    side = 0.5 + 0.5 * np.sin(xx / 13 + yy / 17)
    reach = {}
    for group in curves:
        own = light.strengths[group]
        share = np.clip(own / light.total, 0, 1)
        if any(s.group == group and s.name.startswith("fire") for s in sprites):
            fade = (np.log(own + 1e-5) - np.log(0.004)) / (np.log(0.6) - np.log(0.004))
            share = share**0.7 * np.clip(fade, 0.12, 1)
        else:
            share = share * level
        share = nd.gaussian_filter(share * (1 - patch), 1)
        share[(near & light.flat) | light.glow] = 0
        reach[group] = share
    moves = np.ones((settings.frames, h, w))
    for f in range(settings.frames):
        for group, (one, other) in curves.items():
            at = f * len(one) // settings.frames
            swing = one[at] * side + other[at] * (1 - side)
            moves[f] += settings.flicker * swing * reach[group]
    rest = nearest(background, colours)
    quiet = np.abs(moves - 1).max(0) * background.max(-1) < QUIET
    out = []
    for f in range(settings.frames):
        frame = rest.copy()
        frame[~quiet] = nearest((background * moves[f][..., None])[~quiet], colours)
        for s in sprites:
            sprite = s.frames[int(f * s.fps / settings.fps) % len(s.frames)]
            x, y = s.at
            part = frame[y : y + sprite.shape[0], x : x + sprite.shape[1]]
            seen = sprite[..., 3] > 0
            part[seen] = nearest(sprite[..., :3], colours)[seen]
        out.append(frame)
    return out


def load_plan(folder: Path, scene_size: tuple[int, int]) -> dict[str, npt.NDArray[Any]]:
    """Everything phase 4 saved."""
    picture, _ = load_phase_4(folder, scene_size)
    try:
        with np.load(folder / "plan.npz", allow_pickle=False) as saved:
            plan = {name: saved[name] for name in ("owner", "fire", "candles")}
    except (KeyError, ValueError, OSError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        raise GuidedError(f"{folder}: not a plan of phase 4 ({exc})") from exc
    shape = scene_size[::-1]
    candles = plan["candles"]
    if plan["owner"].shape != shape or plan["fire"].shape != shape or candles.shape[1:] != (8,):
        raise GuidedError(f"{folder}: plan.npz has maps of another shape")
    return {**plan, "picture": picture}


def load_finish(
    folder: Path, scene_size: tuple[int, int], lit: FinishSettings
) -> tuple[Bytes, Floats]:
    """The still, and the lit picture before its small candles."""
    try:
        with Image.open(folder / "still.png") as image:
            still = np.asarray(image.convert("RGB")).copy()
        with np.load(folder / "finish.npz", allow_pickle=False) as saved:
            behind, used = saved["background"].astype(float), str(saved["settings"])
    except FileNotFoundError as exc:
        raise GuidedError(f"{exc.filename} not found: run `pw scene finish` first") from exc
    except (KeyError, ValueError, OSError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        raise GuidedError(f"{folder}: not a finish of phase 5 ({exc})") from exc
    if not still.shape == behind.shape == (*scene_size[::-1], 3) or not np.isfinite(behind).all():
        raise GuidedError(f"{folder}: the finish is not one for a scene of this size")
    if len(np.unique(still.reshape(-1, 3), axis=0)) > 256:
        raise GuidedError(f"{folder}: still.png has more than 256 colours")
    if used != settings_text(lit):
        raise GuidedError(
            f"{folder}: [guided.finish] changed after the still was made: "
            "run `pw scene finish` again"
        )
    return still, behind


# --- files ------------------------------------------------------------------------------


def _manifest(
    maps: Maps, owner: Ints, sprites: list[Sprite], scales: dict[str, float],
    curves: dict[str, list[list[float]]], settings: PreviewSettings, lit: FinishSettings,
    falls: dict[str, list[float]],
) -> dict[str, Any]:  # fmt: skip
    seen = set(np.unique(owner).tolist())
    lights: list[dict[str, Any]] = []
    for group, names in maps.light_groups().items():
        lamps = [asdict(lamp) for lamp in maps.lights if lamp.group == group]
        lights.append({
            "group": group,
            "masks": [{"file": f"{name}.png", "most": round(scales[name], 6)} for name in names],
            **asdict(lit.lights.get(group, GroupLight())),
            "lamps": [{k: v for k, v in lamp.items() if k != "group"} for lamp in lamps],
            "falls": falls.get(group),
            "flicker": curves.get(group),
        })  # fmt: skip
    return {
        "version": VERSION,
        "size": list(maps.scene_size),
        "camera": asdict(maps.camera),
        "background": "background.png",
        "palette": "palette.gpl",
        "shared_colours": len(dict.fromkeys(lit.shared)),
        "ramps": "ramps.json",
        "object": "object.png",
        "distance": {"file": "distance.png", "metres_per_step": scales["distance"],
                     "nothing": NOTHING},
        "normal": {"file": "normal.png", "zero": 128, "one": 127},
        "light_is": "most * (value / 255) ** 2",
        "lights": lights,
        "light_curve": {name: getattr(lit, name) for name in LIGHT_CURVE},
        "flames": [
            {"name": s.name, "group": s.group, "file": f"flames/{s.name}.png", "at": list(s.at),
             "size": [s.frames[0].shape[1], s.frames[0].shape[0]], "frames": len(s.frames),
             "fps": s.fps}
            for s in sprites
        ],
        "no_shadow": sorted({mesh_name(t.name, t.material) for t in maps.things.values()
                             if t.role in GLOWING}),
        "preview": {"file": "preview.gif", **asdict(settings)},
        "objects": [
            {"id": t.id, "name": t.name, "role": t.role, "group": t.group,
             "importance": t.importance}
            for t in maps.things.values() if t.id in seen
        ],
    }  # fmt: skip


def _written_before(folder: Path) -> list[str]:
    """Flames and masks that the last manifest lists; what a person added is not there."""
    try:
        text = (folder / "manifest.json").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return re.findall(r'"((?:flames/[\w-]+|light_\w+|floor|contact|shade)\.png)"', text)


def save_export(result: Export, scene: Path) -> list[Path]:
    """`export/` in the folder of the scene, with what earlier phases already wrote."""
    folder = scene / "export"
    flames = folder / "flames"
    flames.mkdir(parents=True, exist_ok=True)
    for name in _written_before(folder):  # an earlier export may have had more
        (folder / name).unlink(missing_ok=True)
    manifest = dict(result.manifest)
    paths = [folder / "background.png"]
    Image.fromarray(result.background).save(paths[0])
    for s in result.sprites:
        paths.append(flames / f"{s.name}.png")
        Image.fromarray(np.concatenate(s.frames, axis=1)).save(paths[-1])
    for name, picture in result.pictures.items():
        paths.append(folder / name)
        Image.fromarray(picture).save(paths[-1])
    for optional in ("floor", "contact", "shade"):
        if f"{optional}.png" in result.pictures:
            manifest[optional] = f"{optional}.png"
    copies = {
        "palette.gpl": "finish/palette.gpl",
        "ramps.json": "finish/ramps.json",
        "plan.png": "plan/plan.png",
        "scene.glb": "scene.glb",
    }
    for name, source in copies.items():
        if (scene / source).is_file():
            shutil.copyfile(scene / source, folder / name)
            paths.append(folder / name)
    if (scene / "scene.glb").is_file():
        manifest["model"] = "scene.glb"
    paths.append(folder / "preview.gif")
    _save_gif(paths[-1], result)
    paths.append(folder / "manifest.json")
    paths[-1].write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return paths


def _save_gif(path: Path, result: Export) -> None:
    frames = []
    for numbers in result.preview:
        frame = Image.fromarray(numbers.astype(np.uint8))
        frame.putpalette(result.palette.tobytes())
        frames.append(frame)
    frames[0].save(
        path, save_all=True, append_images=frames[1:], loop=0,
        duration=round(1000 / result.manifest["preview"]["fps"]),
    )  # fmt: skip

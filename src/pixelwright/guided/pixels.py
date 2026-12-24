"""Phase 4: the pixel plan. The 3D decides what every pixel is, the painting gives its colour."""

from __future__ import annotations

import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from pathlib import Path

import numpy as np
import numpy.typing as npt
from PIL import Image
from scipy import ndimage as nd

from pixelwright import flow
from pixelwright.core.image import RGBImage
from pixelwright.guided import GuidedError
from pixelwright.guided.maps import Maps
from pixelwright.guided.raster import NEAR4, Floats, Ints, Raster, luma, shift
from pixelwright.guided.redraw import CandleShape, draw_candle
from pixelwright.guided.relief import PixelSettings, relief
from pixelwright.guided.strokes import draw_strokes, find_strokes

SILHOUETTE_INK, INNER_INK = 0.5, 0.15  # how dark the painter's lines stay, at edges and inside
DRIFT_MIN_PX, DRIFT_OUTLINE_PX = 1.0, 15  # smaller moves are repaired; shorter outlines say little
DRIFT_FIT, DRIFT_CLEAR = 0.6, 0.15  # share of the outline on an edge, and gain over where it was


@dataclass
class PixelPlan:
    base: npt.NDArray[np.uint8]  # the painting reduced without the 3D, but for its silhouettes
    picture: npt.NDArray[np.uint8]
    owner: Ints  # which thing every pixel shows
    drawn: Ints  # thin things drawn from their axis
    background: Floats  # the picture before the small candles were drawn
    candles: list[CandleShape]
    light: Floats
    fire: npt.NDArray[np.bool_]
    warnings: list[str]


def settings_from(raw: Mapping[str, object]) -> PixelSettings:
    """`[guided.pixels]` over the defaults."""
    known = {f.name for f in fields(PixelSettings)}
    values: dict[str, float] = {}
    for key, value in raw.items():
        if key not in known:
            raise GuidedError(
                f"[guided.pixels] has no setting {key!r} ({', '.join(sorted(known))})"
            )
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value < 1e6:
            raise GuidedError(f"[guided.pixels] {key} must be a number, 0 or more, got {value!r}")
        values[key] = float(value)
    return replace(PixelSettings(), **values)


def make_plan(
    maps: Maps, painting: Image.Image, settings: PixelSettings | None = None
) -> PixelPlan:
    raster = Raster.build(maps, painting)
    base = reduce_painting(raster, painting)
    owner = _owners(raster)
    out = base.astype(float)
    strokes = find_strokes(raster)
    thin = np.isin(raster.ids, [s.thing.id for s in strokes])
    _clean_behind(raster, out, owner, thin)
    drawn = draw_strokes(raster, strokes, out)
    result = relief(raster, out, owner, drawn, settings or PixelSettings())
    background = _not_brighter_than_painted(raster, result.picture, base, owner)
    picture = background.copy()
    for candle in result.candles:
        draw_candle(picture, candle)
    return PixelPlan(
        base,
        np.clip(picture.round(), 0, 255).astype(np.uint8),
        owner,
        drawn,
        background,
        result.candles,
        result.light,
        result.fire,
        drift(raster),
    )


def reduce_painting(raster: Raster, painting: Image.Image) -> npt.NDArray[np.uint8]:
    """The usual reduction, with darker lines where one thing ends in front of another."""
    near, k = raster.inverse, raster.k
    edge = np.zeros(near.shape, bool)
    for axis in (0, 1):
        ends = 2 * near - np.roll(near, k // 2, axis) - np.roll(near, -(k // 2), axis)
        edge |= ends > 0.012
    rim = np.zeros(near.shape, bool)
    rim[k // 2 : -(k // 2), k // 2 : -(k // 2)] = True
    silhouette = raster.share(edge & rim) > 0.12
    image = RGBImage(np.asarray(painting.convert("RGBA")))
    h, w = raster.shape
    dark, soft = (
        flow.reduce_to_canvas(image, (w, h), ink=ink).rgba[..., :3]
        for ink in (SILHOUETTE_INK, INNER_INK)
    )
    return np.where(silhouette[..., None], dark, soft).astype(np.uint8)


def _owners(raster: Raster) -> Ints:
    """The thing that covers most of each pixel, looking through the strokes; 0 is the sky."""
    thin = np.isin(raster.ids, [s.thing.id for s in find_strokes(raster)])
    if thin.all():
        raise GuidedError("maps.npz: object shows nothing but thin things")
    rows, columns = nd.distance_transform_edt(thin, return_distances=False, return_indices=True)
    return raster.most(raster.ids[rows, columns])


def _clean_behind(raster: Raster, out: Floats, owner: Ints, thin: npt.NDArray[np.bool_]) -> None:
    """Where a thin thing or its painted outline was, put the colour of what is behind."""
    k, ids = raster.k, raster.ids
    gone = nd.binary_dilation(thin, iterations=max(1, round(4 * k / 6)))
    for y, x in np.argwhere(raster.share(gone) > 0.05):
        for grow in (0, k // 2, k, 2 * k, 4 * k):
            a = np.s_[
                max(0, y * k - grow) : (y + 1) * k + grow, max(0, x * k - grow) : (x + 1) * k + grow
            ]
            clean = (ids[a] == owner[y, x]) & ~gone[a]
            if clean.sum() >= max(4, k * k * 14 // 36):
                colours, tone = raster.paint[a][clean], raster.light[a][clean]
                fill = colours[tone >= np.quantile(tone, 0.3)]  # its fill, not the ink line
                out[y, x] = np.median(fill, axis=0)
                break


def _not_brighter_than_painted(
    raster: Raster, picture: Floats, base: npt.NDArray[np.uint8], owner: Ints
) -> Floats:
    out = picture.copy()
    samples = np.where(raster.cells(raster.ids) == owner[..., None], raster.cells(raster.light), -1)
    light = luma(base)
    fires = set(raster.role("flame"))
    for i in np.unique(owner):
        if i in fires or i not in raster.maps.things:
            continue
        m = owner == i
        painted = samples[m]
        painted = painted[painted >= 0]
        if painted.size < 40:
            continue
        top = max(np.quantile(painted, 0.985), light[m].max()) + 3
        out[m] *= np.minimum(1, top / np.maximum(luma(out[m]), 1))[:, None]
    return out


def drift(raster: Raster) -> list[str]:
    """Things that the painting shows somewhere else than the 3D: one warning for each.

    The painting's edges are compared with the outline of the thing, moved a little each way. A
    thing that fits clearly better somewhere else has moved. Thin things are left out: they are
    drawn from the 3D anyway, and one board looks like the next one. No warning does not prove
    that nothing moved: a small move, or one of more than four pixels, can go unseen.
    """
    k, maps = raster.k, raster.maps
    tone = nd.gaussian_filter(raster.light, k / 6)
    edges = np.hypot(nd.sobel(tone, 0), nd.sobel(tone, 1))
    strong = nd.percentile_filter(edges[::k, ::k], 90, 41)
    strong = np.repeat(np.repeat(strong, k, 0), k, 1)
    edges = nd.gaussian_filter(np.minimum(edges / np.maximum(strong, 1e-6), 1), k / 4)
    names, code = [""], np.zeros(max(maps.things, default=0) + 1, np.int64)
    for i, thing in sorted(maps.things.items()):
        name = thing.group or thing.name
        if thing.role in ("thin", "rail", "joint"):
            continue
        if name not in names:
            names.append(name)
        code[i] = names.index(name)
    group, near = code[raster.ids], raster.inverse
    outline = np.zeros(group.shape, bool)
    for step in NEAR4:  # its own edges, not those of what stands in front of it
        outline |= (shift(group, *step) != group) & (shift(near, *step) < near * 0.985)
    reach = 4 * k
    outline[:reach] = outline[-reach:] = False
    outline[:, :reach] = outline[:, -reach:] = False
    ahead = range(0, reach + 1, max(1, k // 3))
    steps = [*(-s for s in ahead if s), *ahead]
    found = []
    for n, box in enumerate(nd.find_objects(group), 1):
        if box is None:
            continue
        ys, xs = np.nonzero(outline[box] & (group[box] == n))
        if len(ys) < DRIFT_OUTLINE_PX * k:
            continue
        ys, xs = ys + box[0].start, xs + box[1].start
        fit = {(dy, dx): float(edges[ys + dy, xs + dx].mean()) for dy in steps for dx in steps}
        (dy, dx), best = max(fit.items(), key=lambda item: item[1])
        moved = float(np.hypot(dy, dx)) / k
        clear = best - max(fit[0, 0], float(np.median(list(fit.values()))))
        if moved > DRIFT_MIN_PX and best > DRIFT_FIT and clear > DRIFT_CLEAR:
            found.append(f"{names[n]}: painted {moved:.1f} px away from its place in the 3D")
    return found


def save_plan(plan: PixelPlan, folder: Path) -> list[Path]:
    """`plan.npz` for the next phase, the picture so far, and the plan itself as a picture."""
    folder.mkdir(parents=True, exist_ok=True)
    data = folder / "plan.npz"
    candles = [[c.x, c.top, c.bottom, c.flame, c.width, *c.wax] for c in plan.candles]
    np.savez_compressed(
        data,
        background=plan.background.astype(np.float32),
        owner=plan.owner.astype(np.uint16),
        drawn=plan.drawn.astype(np.uint16),
        light=plan.light.astype(np.float32),
        fire=plan.fire,
        candles=np.array(candles, np.float32).reshape(-1, 8),
    )
    colours = np.random.default_rng(3).integers(50, 170, (int(plan.owner.max()) + 1, 3))
    flat = colours[plan.owner].astype(np.uint8)
    flat[plan.drawn > 0] = (255, 200, 90)
    pictures = {"base.png": plan.base, "pixels.png": plan.picture, "plan.png": flat}
    for name, picture in pictures.items():
        Image.fromarray(picture).save(folder / name)
    return [data, *(folder / name for name in pictures)]


def load_plan(folder: Path, scene_size: tuple[int, int]) -> tuple[Floats, Floats]:
    """The picture of phase 4, and the same before its small candles."""
    w, h = scene_size
    try:
        with Image.open(folder / "pixels.png") as image:
            picture = np.asarray(image.convert("RGB"), float)
        with np.load(folder / "plan.npz", allow_pickle=False) as saved:
            background = saved["background"].astype(float)
    except FileNotFoundError as exc:
        raise GuidedError(f"{exc.filename} not found: run `pw scene pixels` first") from exc
    except (KeyError, ValueError, OSError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        raise GuidedError(f"{folder}: not a plan of phase 4 ({exc})") from exc
    if picture.shape != (h, w, 3) or background.shape != (h, w, 3):
        raise GuidedError(f"{folder}: the plan is for another scene size, not {w}x{h}")
    if not np.isfinite(background).all():
        raise GuidedError(f"{folder}: the plan's background is not finite")
    return picture, background

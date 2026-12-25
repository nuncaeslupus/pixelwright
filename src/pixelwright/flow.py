"""The steps of the flow on the v2 project model: normalise, check, and what comes next.

Scripts always run first (normalise, check); the AI and the person act on the issues.
`next_step` names the single next step of an asset and who owes it.
"""

from __future__ import annotations

import shutil
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
from PIL import Image as PILImage

from pixelwright.asset import Asset, AssetError
from pixelwright.core.abstract import kuwahara, remove_small_clusters
from pixelwright.core.checks import (
    CheckResult,
    check_banding,
    check_line_runs,
    check_orphans,
    check_palette,
)
from pixelwright.core.clean import clean
from pixelwright.core.color import oklab_to_srgb8, srgb8_to_oklab
from pixelwright.core.image import IndexedImage, RGBImage
from pixelwright.core.importance import ColorGroup, analyze_colors, importance_map
from pixelwright.core.lines import regularise_lines
from pixelwright.core.palette import Color, Palette
from pixelwright.core.quantize import ACCENT_BOOST, MAX_ACCENTS, discover_palette, quantize_fixed
from pixelwright.core.ramps import hue_families
from pixelwright.core.snap import finer_canvas_grid, snap
from pixelwright.core.sprite import background, frame, key_background, outline_reduce
from pixelwright.io.palette_io import read_palette
from pixelwright.io.png import read_png
from pixelwright.issues import Issue, IssueLog
from pixelwright.project import DEFAULT_INK, Project
from pixelwright.rules import raise_check_issues

DISCOVERED_COLORS = 16  # plus up to MAX_ACCENTS kept for small important colours
PAINTING_COLORS = 128  # a reduced painting: VGA-like richness; 24 flattened stones and grass
CRISP_SAMPLES = 8  # up to 8x8 samples per pixel: finer edge shares, even steps on diagonals
INK_DARK = 70  # luma (0-255) under which a sample may be an ink line
INK_CONTRAST = 25  # ... and at least this much darker than the brightest cell around
INK_GREY = 110  # luma under which a strongly contrasting line is ink too
INK_STRONG = 60  # ... when it is at least this much darker than the brightest cell around
INK_SHARE = 0.25  # a cell whose samples are this much ink is an outline pixel
INK_RAMP = 4  # an ink share of 1/INK_RAMP of the cell already gets the full outline
INK_STRENGTH = DEFAULT_INK  # how far an ink pixel moves from its cell's colour toward the outline
SELOUT_LIGHT = 0.5  # an outline's OKLab lightness, as a share of the fill beside it
SELOUT_CHROMA = 1.2  # ... and its chroma, a little richer so it does not turn grey
SELOUT_MAX_CHROMA = 0.06  # ... but never more vivid than this (OKLab chroma)
EDGE_SPLIT = 0.08  # OKLab distance between a cell's two colours that makes it an edge
EDGE_ROUNDS = 4  # 2-means rounds that split an edge cell
LUMA = np.array([0.299, 0.587, 0.114])
SPECK = 4  # in a reduced painting, same-colour groups this small are texture, not shape
RICH = 24  # with more palette colours than this, a grid-snapped input's detail is meant
FAITHFUL_DE = 0.02  # ... so clean undoes a change that moves a pixel this much further
PROTECT = 0.8  # pixels at least this important are never cleaned away
GLOW = 0.5  # ... nor their neighbours this important: the arms of a twinkle, not JPEG noise
OVERSIZE = 1.25  # a snapped image this much larger than the canvas has no real pixel grid
UNDERSIZE = 0.5  # ... or this much smaller, while the image itself is larger than the canvas
SURE = 0.1  # a whole-pixel grid found with less confidence than this is a guess
NEAR = 0.15  # a grid this close to the canvas size is the canvas grid
OWN_COLORS = 256  # pixel art on its grid with at most this many colours keeps them exactly
# with more palette colours than RICH, dithering and texture are the style: the checks
# allow a density of flagged pixels that real 256-colour VGA scenes reach (65-215 per
# mille of orphans, 4-12 per mille of line-run pixels) and only very long bands
RICH_ORPHANS = 0.25
RICH_LINE_RUNS = 0.02
RICH_BAND = 0.6  # of the image's shorter side


@dataclass
class NormalizeResult:
    version: str
    scale: int  # detected pixel size in source pixels (1 when reduced to the canvas)
    size: tuple[int, int]
    palette: str
    warnings: list[str]
    reduced: bool = False  # no pixel grid near the canvas: the image was scaled down to it


def asset_palette(asset: Asset) -> Palette | None:
    """The asset's first palette from the library, or None when the file is missing."""
    name = asset.settings().palette
    path = asset.project.palettes_dir / f"{name}.gpl"
    return read_palette(path) if path.is_file() else None


def _rgb(path: Path) -> RGBImage:
    image = read_png(path)
    return image if isinstance(image, RGBImage) else image.to_rgb_image()


def _pil(image: IndexedImage | RGBImage) -> PILImage.Image:
    return PILImage.fromarray(np.ascontiguousarray(image.to_rgba()), mode="RGBA")


def reduce_to_canvas(
    image: RGBImage, canvas: tuple[int, int], *, mode: str = "crisp", ink: float = INK_STRENGTH
) -> RGBImage:
    """Scale an image without a usable pixel grid (a painting, a photo) down to fit the
    canvas, keeping its aspect ratio.

    `crisp` (default): each new pixel is the per-channel median of its cell, sampled at
    up to 8x the canvas, so an edge falls on one side or the other instead of blending into an
    in-between colour; a cell split between two colours takes the larger side. A cell
    crossed by enough dark ink line is shaded toward a darker tone of the fill beside it
    (a selective outline, not black), and straight lines step evenly.
    `ink` (0-1) is how far such a pixel moves toward the outline: 0 is the plain median.
    `flat`: brush texture is flattened first while edges are kept
    (`core.abstract.kuwahara`), then each pixel is the cell's area average."""
    factor = min(canvas[0] / image.width, canvas[1] / image.height)
    size = (max(1, round(image.width * factor)), max(1, round(image.height * factor)))
    if mode == "flat" and factor < 0.5:
        rgba = image.rgba.astype(np.float64)
        flat = kuwahara(rgba[..., :3], max(1, round(0.5 / factor)))
        rgba[..., :3] = flat
        image = RGBImage(np.clip(np.rint(rgba), 0, 255).astype(np.uint8))
    pil = PILImage.fromarray(np.ascontiguousarray(image.rgba), "RGBA")
    k = min(CRISP_SAMPLES, int(1 / factor)) if mode == "crisp" else 1
    if k < 2:
        small = pil.resize(size, PILImage.Resampling.BOX)
        return RGBImage(np.asarray(small, dtype=np.uint8).copy())
    w, h = size
    fine = np.asarray(pil.resize((w * k, h * k), PILImage.Resampling.BOX), dtype=np.uint8)
    cells = fine.reshape(h, k, w, k, 4).transpose(0, 2, 1, 3, 4).reshape(h, w, k * k, 4)
    rgb = cells[..., :3].astype(np.float64)
    med = np.median(rgb, axis=2)
    # thin ink lines cover only part of a cell, so the median drops them and objects
    # lose their edges: a cell with enough ink is shaded toward an outline colour
    luma = rgb @ LUMA
    # ink is dark against the lighter side of the line: the brightest cell around, not
    # the cell's own median, which a thick line covering most of the cell drags down
    around = _brightest_around(med @ LUMA)[..., None]
    # a dark line, or a mid-grey one (a mortar joint) that stands out strongly
    is_ink = ((luma < INK_DARK) & (luma < around - INK_CONTRAST)) | (
        (luma < INK_GREY) & (luma < around - INK_STRONG)
    )
    count = is_ink.sum(axis=2)
    ink_rgb = (rgb * is_ink[..., None]).sum(axis=2) / np.maximum(count, 1)[..., None]
    lines, _ = _even_ink(count >= INK_SHARE * k * k, ink_rgb)
    # the fill is the cell without its ink, so a lower strength must also give that ink
    # back: at 0 every cell is its plain median, and outlines stay as they were painted
    fill = _majority_fill(rgb, ~is_ink, med)
    fill = med + (fill - med) * min(1.0, ink / INK_STRENGTH)
    weight = np.where(lines, np.clip(count / (k * k) * INK_RAMP, 0.5, 1) * ink, 0)
    outline = _selout(fill, lines)
    out = np.empty((h, w, 4), np.uint8)
    out[..., :3] = np.clip(np.rint(fill + (outline - fill) * weight[..., None]), 0, 255)
    out[..., 3] = np.rint(cells[..., 3].mean(axis=2))
    return RGBImage(out)


def _brightest_around(values: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """The largest value in each pixel's 3x3 neighbourhood."""
    h, w = values.shape
    pad = np.pad(values, 1, mode="edge")
    shifted = [pad[dy : dy + h, dx : dx + w] for dy in range(3) for dx in range(3)]
    return np.asarray(np.max(shifted, axis=0), dtype=np.float64)


def _majority_fill(
    rgb: npt.NDArray[np.float64], rest: npt.NDArray[np.bool_], med: npt.NDArray[np.float64]
) -> npt.NDArray[np.float64]:
    """Each cell's colour without its ink samples. A cell split between two colours (a
    beam's edge on a wall) takes the side that covers more of it, never their mix: mixes
    along an edge read as long smears (R-PIX-8). A uniform cell keeps its median."""
    lab = srgb8_to_oklab(np.clip(np.rint(rgb), 0, 255).astype(np.uint8))
    light = lab[..., 0]
    pick = np.take_along_axis
    c1 = pick(lab, np.where(rest, light, 9).argmin(-1)[..., None, None], 2)[:, :, 0]
    c2 = pick(lab, np.where(rest, light, -9).argmax(-1)[..., None, None], 2)[:, :, 0]
    a = rest
    for _ in range(EDGE_ROUNDS):  # 2-means in OKLab on the cell's non-ink samples
        a = (((lab - c1[:, :, None]) ** 2).sum(-1) <= ((lab - c2[:, :, None]) ** 2).sum(-1)) & rest
        b = rest & ~a
        c1 = (lab * a[..., None]).sum(2) / np.maximum(a.sum(-1), 1)[..., None]
        c2 = (lab * b[..., None]).sum(2) / np.maximum(b.sum(-1), 1)[..., None]
    side = np.where((a.sum(-1) >= (rest & ~a).sum(-1))[..., None], a, rest & ~a)
    side_rgb = (rgb * side[..., None]).sum(2) / np.maximum(side.sum(-1), 1)[..., None]
    split = (np.sqrt(((c1 - c2) ** 2).sum(-1)) > EDGE_SPLIT) & rest.any(-1)
    return np.where(split[..., None], side_rgb, med)


def _selout(fill: npt.NDArray[np.float64], lines: npt.NDArray[np.bool_]) -> npt.NDArray[np.float64]:
    """Outline colour per pixel: the darkest fill around it, darker still and a little
    richer, same hue (a selective outline, R-PIX-9), instead of the painting's black ink."""
    h, w = lines.shape
    lab = srgb8_to_oklab(np.clip(np.rint(fill), 0, 255).astype(np.uint8))
    pad = np.pad(np.where(lines[..., None], np.inf, lab), ((1, 1), (1, 1), (0, 0)), mode="edge")
    best = np.full((h, w, 3), np.inf)
    for dy in range(3):
        for dx in range(3):
            near = pad[dy : dy + h, dx : dx + w]
            best = np.where((near[..., 0] < best[..., 0])[..., None], near, best)
    best = np.where(np.isinf(best[..., :1]), lab, best)
    dark = best * np.array([SELOUT_LIGHT, SELOUT_CHROMA, SELOUT_CHROMA])
    # a dark fill's hue is unstable (fire-lit iron reads red): cap how vivid an outline gets
    chroma = np.hypot(dark[..., 1], dark[..., 2])
    dark[..., 1:] *= np.minimum(1, SELOUT_MAX_CHROMA / np.maximum(chroma, 1e-9))[..., None]
    return oklab_to_srgb8(dark.reshape(-1, 3)).reshape(h, w, 3).astype(np.float64)


def _even_ink(
    lines: npt.NDArray[np.bool_], ink_rgb: npt.NDArray[np.float64]
) -> tuple[npt.NDArray[np.bool_], npt.NDArray[np.float64]]:
    """Redraw near-straight ink lines with even pixel steps (a railing at 30 degrees
    steps 2,2,2 rather than 1,3,2); a pixel a line gains takes its ink neighbours' colour."""
    two = Palette([Color(255, 255, 255), Color(0, 0, 0)])
    even, _ = regularise_lines(IndexedImage(lines.astype(np.uint16), two))
    new = even.indices == 1
    added = new & ~lines
    if added.any():
        h, w = lines.shape
        pad_rgb = np.pad(np.where(lines[..., None], ink_rgb, 0), ((1, 1), (1, 1), (0, 0)))
        pad_n = np.pad(lines, 1).astype(np.float64)
        near = [(dy, dx) for dy in range(3) for dx in range(3)]
        total = sum(pad_rgb[dy : dy + h, dx : dx + w] for dy, dx in near)
        n = sum(pad_n[dy : dy + h, dx : dx + w] for dy, dx in near)
        ink_rgb = np.where(added[..., None], total / np.maximum(n, 1)[..., None], ink_rgb)
    return new, ink_rgb


@dataclass
class Prepared:
    """An input brought to pixel scale, before any palette: what normalize quantizes."""

    image: RGBImage
    scale: int
    reduced: bool
    warnings: list[str]


def _source(asset: Asset, source: Path | None) -> Path:
    if source is not None:
        return source
    inputs = asset.inputs()
    if not inputs:
        raise AssetError(f"{asset.rel}: no input to normalise; add an image first")
    return inputs[-1]


def prepare(asset: Asset, source: Path | None = None) -> Prepared:
    """Detect the pixel grid of an input, or reduce it to the canvas when it has none."""
    source_rgb = _rgb(_source(asset, source))
    canvas = asset.settings().canvas
    cw, ch = canvas["width"], canvas["height"]
    if (source_rgb.width, source_rgb.height) == (cw, ch):
        # drawn at the canvas size, as pixel-native providers do: each pixel is a cell
        # already, and a grid found on it would be a false, coarser one (34x18)
        return Prepared(source_rgb, 1, False, [])
    larger = source_rgb.width > cw and source_rgb.height > ch
    bg = background(source_rgb) if larger else None
    snapped = snap(source_rgb)
    if bg:  # a sprite on a flat background: key it on its own pixel grid, frame it
        sprite = snapped.image if snapped.scale > 1 else source_rgb
        keyed = key_background(sprite, bg)
        if keyed is not None:
            return _sprite(frame(keyed, (cw, ch)), (cw, ch), bg)
    native = snapped.image
    off = abs(native.width / cw - 1) > NEAR or abs(native.height / ch - 1) > NEAR
    if off and source_rgb.width > cw * OVERSIZE and source_rgb.height > ch * OVERSIZE:
        # the grid found may be a multiple of the real one (8 px for 4.2 px cells): pixel
        # art drawn at the canvas size would come out at half its detail
        fitted = finer_canvas_grid(source_rgb, (cw, ch), snapped.period[0] or snapped.scale)
        if fitted is not None:
            snapped, native = fitted, fitted.image
    too_big = native.width > cw * OVERSIZE and native.height > ch * OVERSIZE
    too_small = (  # a coarse false grid on a big painting: 80x44 for a 320x180 scene
        native.width < cw * UNDERSIZE
        and native.height < ch * UNDERSIZE
        and source_rgb.width > cw
        and source_rgb.height > ch
    )
    k = source_rgb.width // cw
    # asked at an exact multiple of the canvas (1280x720 for 320x180): a grid that misses
    # the canvas is a false one (5 px gives 256x144), so reduce by that multiple instead
    exact = k > 1 and (source_rgb.width, source_rgb.height) == (cw * k, ch * k)
    missed = exact and (native.width, native.height) != (cw, ch)
    # a painting has no grid, but the detector still returns its best guess (169x94 for a
    # 320x180 scene); real pixel art of another size is found with full confidence
    guessed = (
        larger
        and snapped.period == (0.0, 0.0)
        and snapped.confidence < SURE
        and (native.width, native.height) != (cw, ch)
    )
    if too_big or too_small or missed or guessed:
        settings = asset.settings()
        small = reduce_to_canvas(source_rgb, (cw, ch), mode=settings.reduce, ink=settings.ink)
        return Prepared(small, 1, True, [
            f"no pixel grid near the canvas (snapped {native.width}x{native.height}); "
            f"reduced {source_rgb.width}x{source_rgb.height} to {small.width}x{small.height}"
        ])  # fmt: skip
    warnings = []
    if (native.width, native.height) != (cw, ch):
        warnings.append(
            f"snapped size {native.width}x{native.height} (scale {snapped.scale}) "
            f"differs from the canvas {cw}x{ch}"
        )
    return Prepared(native, snapped.scale, False, warnings)


def _sprite(framed: RGBImage, canvas: tuple[int, int], bg: tuple[int, int, int]) -> Prepared:
    """A keyed, framed sprite on the canvas: as drawn when it fits, else reduced."""
    hexa = "#{:02x}{:02x}{:02x}".format(*bg)
    cw, ch = canvas
    if framed.width <= cw and framed.height <= ch:  # pad, centred, feet at the bottom
        out = np.zeros((ch, cw, 4), np.uint8)
        x, y = (cw - framed.width) // 2, ch - framed.height
        out[y:, x : x + framed.width] = framed.rgba
        return Prepared(RGBImage(out), 1, False, [f"background {hexa} made transparent"])
    return Prepared(outline_reduce(framed, canvas), 1, False, [
        f"background {hexa} made transparent; the figure is drawn {framed.width}x"
        f"{framed.height} px, reduced to the {cw}x{ch} canvas (detail is lost: a canvas "
        f"near {framed.width}x{framed.height} keeps it)"
    ])  # fmt: skip


def _grow(mask: npt.NDArray[np.bool_]) -> npt.NDArray[np.bool_]:
    """The mask plus its 4-neighbours."""
    out = mask.copy()
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    return out


def _glow(
    indexed: IndexedImage, native: RGBImage, imp: npt.NDArray[np.float64], palette: Palette
) -> tuple[IndexedImage, npt.NDArray[np.bool_]]:
    """Pixels never to clean: the important ones and the glow right around them. The glow
    of a lone bright pixel (a twinkling star) takes one colour, the palette colour
    nearest its mean, instead of one per pixel."""
    core = imp >= PROTECT
    protect = core | (_grow(core) & (imp >= GLOW))
    indices = indexed.indices.copy()
    h, w = core.shape
    for y, x in zip(*np.nonzero(core), strict=True):
        diagonals = [
            (y + dy, x + dx)
            for dy in (-1, 1)
            for dx in (-1, 1)
            if 0 <= y + dy < h and 0 <= x + dx < w
        ]
        if (
            any(protect[p] for p in diagonals)
            or imp[y, x] < imp[max(0, y - 1) : y + 2, max(0, x - 1) : x + 2].max()
        ):
            continue  # part of a shape (a lamp), or an arm itself: not the star's centre
        arms = [
            (y + dy, x + dx)
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1))
            if 0 <= y + dy < h and 0 <= x + dx < w and protect[y + dy, x + dx]
        ]
        if len(arms) < 2:
            continue
        mean = np.mean([native.rgba[p] for p in arms], axis=0).round().astype(np.uint8)
        one, _ = quantize_fixed(RGBImage(mean.reshape(1, 1, 4)), palette)
        for p in arms:
            indices[p] = one.indices[0, 0]
    return IndexedImage(indices, indexed.palette, indexed.alpha), protect


def _faithful(cleaned: IndexedImage, indexed: IndexedImage, native: RGBImage) -> IndexedImage:
    """`cleaned` with each change undone that takes a pixel further from the input than
    quantising did (by FAITHFUL_DE): in rich pixel art a lone pixel is a highlight or a
    crack, not noise; only near-equal flecks left by quantising are cleaned away."""
    lab = srgb8_to_oklab(native.rgba[..., :3])

    def err(image: IndexedImage) -> npt.NDArray[np.float64]:
        return np.asarray(np.linalg.norm(srgb8_to_oklab(image.to_rgba()[..., :3]) - lab, axis=-1))

    both = np.ones(lab.shape[:2], bool)
    for image in (cleaned, indexed):
        if image.alpha is not None:
            both &= image.alpha
    undo = both & (err(cleaned) > err(indexed) + FAITHFUL_DE)
    indices = np.where(undo, indexed.indices, cleaned.indices).astype(np.uint16)
    return IndexedImage(indices, cleaned.palette, cleaned.alpha)


def _own_colors(image: RGBImage) -> list[Color]:
    """The image's distinct opaque colours, dark to light."""
    rgba = image.rgba.reshape(-1, 4)
    rgb = np.unique(rgba[rgba[:, 3] >= 128][:, :3], axis=0)
    return [Color(int(r), int(g), int(b)) for r, g, b in rgb[np.argsort(rgb.sum(axis=1))]]


FLOAT_RING = 0.06  # share of the size taken as the border ring
FLOAT_FLAT = 0.95  # share of the ring within FLOAT_DE of its median colour: a flat backdrop
FLOAT_DE = 0.03


def floating_scene(image: RGBImage) -> bool:
    """True for a painting that is a small scene floating on a flat background (some seeds
    draw one): the border ring is one flat colour and the picture hugs the middle, leaving
    a wide margin of that colour on every side."""
    rgba = image.rgba
    h, w = rgba.shape[:2]
    t = max(1, round(min(h, w) * FLOAT_RING))
    lab = srgb8_to_oklab(rgba[..., :3])
    ring = np.zeros((h, w), bool)
    ring[:t], ring[-t:], ring[:, :t], ring[:, -t:] = True, True, True, True
    back = np.median(lab[ring], axis=0)
    near = np.linalg.norm(lab - back, axis=-1) < FLOAT_DE
    if near[ring].mean() < FLOAT_FLAT:
        return False
    rows, cols = np.where(~near)
    if len(rows) == 0:
        return True
    # the backdrop's margin on every side: the painted part sits well inside the frame
    margin = min(rows.min() / h, (h - 1 - rows.max()) / h, cols.min() / w, (w - 1 - cols.max()) / w)
    return bool(margin > FLOAT_RING)


def _reviewable(asset: Asset) -> None:
    asset.set_problem(None)
    if asset.meta().state == "processing":
        asset.set_state("review")


def normalize(asset: Asset, source: Path | None = None) -> NormalizeResult:
    """Input → next version: pixel grid (or reduce to the canvas), palette, stray pixels."""
    prep = prepare(asset, source)
    native, warnings = prep.image, list(prep.warnings)
    imp = importance_map(native)
    if prep.reduced and floating_scene(native):
        warnings.append("a small scene floats on a flat background: reject this seed, make another")
    settings = asset.settings()
    palette = None if settings.colors else asset_palette(asset)
    palette_name = settings.palette
    if settings.colors:  # `colors = N`: the input's own N colours, accents included
        n = settings.colors
        palette = discover_palette(native, n - MAX_ACCENTS if n > 2 * MAX_ACCENTS else n,
                                   importance=imp)  # fmt: skip
        palette_name = f"discovered ({n})"
    elif palette is None and not prep.reduced and len(own := _own_colors(native)) <= OWN_COLORS:
        # already pixel art on its grid: its colours are meant, keep every pixel as drawn
        warnings.append(f"palette {palette_name!r} not in style/palettes; own colours kept")
        version = asset.add_version(_pil(quantize_fixed(native, Palette(own))[0]))
        _reviewable(asset)
        size = (native.width, native.height)
        return NormalizeResult(version, prep.scale, size, f"own ({len(own)})", warnings)
    elif palette is None:
        warnings.append(f"palette {palette_name!r} not in style/palettes; colours discovered")
        colors = PAINTING_COLORS if prep.reduced else DISCOVERED_COLORS
        palette = discover_palette(native, colors, importance=imp)
        palette_name = "discovered"
    indexed, _ = quantize_fixed(native, palette)
    # a lone pixel that stands out strongly (a star, a glint) is meant, not noise
    indexed, protect = _glow(indexed, native, imp, palette)
    cleaned, _ = clean(indexed, ~protect)
    # a crisp reduction is meant pixel by pixel too: clean only near-equal flecks, or it
    # breaks the 1 px outlines into dashes and melts small objects into blotches
    if (not prep.reduced or settings.reduce == "crisp") and len(palette) > RICH:
        cleaned = _faithful(cleaned, indexed, native)
    if prep.reduced and settings.reduce == "flat":  # fold leftover texture specks
        cleaned, _ = remove_small_clusters(cleaned, SPECK, protect=protect)
    version = asset.add_version(_pil(cleaned))
    _reviewable(asset)
    size = (native.width, native.height)
    return NormalizeResult(version, prep.scale, size, palette_name, warnings, prep.reduced)


ANALYSIS = "analysis"


@dataclass
class ColorAnalysis:
    groups: list[ColorGroup]
    heatmap: Path  # importance per pixel, white = matters most
    prepared: Prepared


def analyze(asset: Asset, source: Path | None = None) -> ColorAnalysis:
    """Analyse an input's colours as normalize will see them: groups, accents and an
    importance heatmap saved as `analysis/importance.png` in the asset folder."""
    prep = prepare(asset, source)
    imp = importance_map(prep.image)
    folder = asset.own_folder(ANALYSIS)
    heatmap = folder / "importance.png"
    heatmap.unlink(missing_ok=True)  # never write through a link
    PILImage.fromarray((imp * 255).round().astype(np.uint8), "L").save(heatmap)
    return ColorAnalysis(analyze_colors(prep.image, imp), heatmap, prep)


def run_checks(asset: Asset, version: str | None = None) -> tuple[list[CheckResult], list[Issue]]:
    """Run the pixel checks on a version and raise `script` issues for what they flag."""
    version = version or asset.latest()
    if version is None:
        raise AssetError(f"{asset.rel}: no version to check")
    native = _rgb(asset.version_path(version))
    # with `colors = N` the picture has colours of its own, as in `normalize`
    kept = None if asset.settings().colors else asset_palette(asset)
    palette = kept
    if palette is None:
        own = _own_colors(native)
        palette = Palette(own) if len(own) <= OWN_COLORS else discover_palette(native, OWN_COLORS)
    indexed, _ = quantize_fixed(native, palette)
    if len(palette) > RICH:
        area, side = native.width * native.height, min(native.width, native.height)
        results = [
            check_orphans(indexed, int(area * RICH_ORPHANS)),
            check_line_runs(indexed, int(area * RICH_LINE_RUNS)),
            check_banding(indexed, max(12, int(side * RICH_BAND))),
        ]
    else:
        results = [check_orphans(indexed), check_line_runs(indexed), check_banding(indexed)]
    if kept is not None:
        results.append(check_palette(native, palette))
    log = IssueLog(asset)
    issues = raise_check_issues(log, version, results)
    for issue in issues:  # the scripts can propose a fix for jaggy lines themselves
        if issue.rule == "R-PIX-4":
            lines, count = regularise_lines(indexed)
            if count:
                log.propose_fix(
                    issue.id, _pil(lines), by="script", base=version,
                    op={"script": "regularise_lines", "lines": count},
                )  # fmt: skip
    return results, issues


@dataclass(frozen=True)
class NextStep:
    step: str
    actor: str  # you | ai | scripts | none
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {"step": self.step, "actor": self.actor, "text": self.text}


def next_step(asset: Asset) -> NextStep:
    meta = asset.meta()
    latest = asset.latest()
    if latest is None:
        if asset.inputs() and meta.problem:
            return NextStep("retry", "you", f"The scripts failed: {meta.problem}")
        if asset.inputs():
            return NextStep("normalize", "scripts", "Clean up the input into v001")
        return NextStep("add", "you", "Add an image to start")
    log = IssueLog(asset)
    if log.pending_for_ai():
        return NextStep("ai", "ai", "Waiting on the AI")
    if meta.state == "finished" and meta.final == latest:
        return NextStep("none", "none", f"Finished · {latest}")
    st = log.state()
    open_issues = [i for i in st.issues.values() if i.state == "open"]
    with_fix = [i for i in open_issues if any(st.fixes[f].state == "proposed" for f in i.fixes)]
    if with_fix:
        n = len(with_fix)
        return NextStep("decide", "you", f"{n} fix{'es' if n > 1 else ''} to look at")
    if open_issues:
        return NextStep("fix", "you", f"{len(open_issues)} open issue(s) without a fix")
    return NextStep("finish", "you", f"Finish with {latest}?")


def status(assets: list[Asset]) -> list[dict[str, Any]]:
    rows = []
    for asset in assets:
        meta = asset.meta()
        rows.append(
            {
                "asset": asset.rel,
                "state": meta.state,
                "latest": asset.latest(),
                "final": meta.final,
                "next": next_step(asset).to_dict(),
                "problems": [
                    *([meta.problem] if meta.problem else []),
                    *IssueLog(asset).state().problems,
                ],
            }
        )
    return rows


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")


def asset_name(stem: str) -> str:
    """A kebab-case asset name from a file name: 'Tavern 1.png' → 'tavern-1'."""
    plain = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()  # é → e
    out = "".join(c if c.isalnum() else "-" for c in plain.lower())
    return "-".join(p for p in out.split("-") if p) or "image"


def ingest(project: Project, image: Path, category: str, *, move: bool = False) -> Asset:
    """Make an asset from an image under `category`, then let the scripts run
    (normalise, check). Script failures leave the asset in Processing with the reason, never
    lose the input. With `move`, the original goes only once its copy is verified."""
    from pixelwright.asset import Asset as AssetCls

    base = asset_name(image.stem)
    name, n = base, 2
    parent = project.assets_dir / category
    parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:  # the folder is made here and nowhere else, so on a failure it is ours to remove
            (parent / name).mkdir()
            break
        except FileExistsError:
            name, n = f"{base}-{n}", n + 1
    try:
        asset = AssetCls.create(project, f"{category}/{name}")
        copy = asset.add_input(image)
        with PILImage.open(copy) as im:
            im.load()  # a file cut short fails here
        if move and copy.read_bytes() != image.read_bytes():
            raise AssetError("the file changed while it was copied")
        if move:
            image.unlink(missing_ok=True)
    except Exception:  # the image is still in place, so the next look starts again
        shutil.rmtree(parent / name)
        raise
    process(asset)
    return asset


def process(asset: Asset) -> bool:
    """Normalise the newest input, unless there is a version already, and check it.

    A failure is kept on the asset, for the person to read and try again."""
    try:
        if asset.latest() is None:
            normalize(asset)
        run_checks(asset)
        asset.set_problem(None)
    except Exception as exc:
        asset.set_problem(str(exc) or type(exc).__name__)
        return False
    return True


Seen = dict[Path, tuple[int, int]]  # size and mtime of a file at the previous look


@dataclass
class ScanResult:
    added: list[Asset] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # what was left where it is, and why


def scan(project: Project, seen: Seen) -> ScanResult:
    """Pick up images saved straight into a category folder (not inside an asset).

    `seen` remembers the last look: a file is taken only when it has not changed since, so
    one still being written is left alone. One bad folder or file never stops the others."""
    from pixelwright.asset import NAME

    out = ScanResult()
    now: Seen = {}
    if not project.assets_dir.is_dir():
        return out
    for folder in sorted(
        p for p in project.assets_dir.rglob("*") if p.is_dir() and not p.is_symlink()
    ):
        if (folder / "asset.toml").is_file() or any(
            (parent / "asset.toml").is_file() for parent in folder.parents
        ):
            continue
        category = folder.relative_to(project.assets_dir).as_posix()
        images = [
            p
            for p in sorted(folder.iterdir())
            if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES and not p.name.startswith(".")
        ]
        if images and not all(NAME.fullmatch(part) for part in category.split("/")):
            better = "/".join(asset_name(part) for part in category.split("/"))
            out.problems.append(
                f"{category}: {len(images)} image(s) not read, folder names are lowercase words "
                f"joined by '-'; rename it to {better}"
            )
            continue
        for image in images:
            try:
                stat = image.stat()
                now[image] = (stat.st_size, stat.st_mtime_ns)
                if seen.get(image) != now[image]:
                    continue
                out.added.append(ingest(project, image, category, move=True))
            except Exception as exc:  # whatever is wrong with this file, read the others
                out.problems.append(f"{category}/{image.name}: not read, {exc}")
    seen.clear()
    seen.update(now)
    return out


def _side_by_side(
    images: list[RGBImage],
) -> tuple[RGBImage, npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """Images in one row (transparent padding), their importance, and a per-pixel scale
    that makes each image count the same, small or large."""
    if not images:
        raise ValueError("no images to take colours from")
    h = max(im.height for im in images)
    w = sum(im.width for im in images)
    rgba = np.zeros((h, w, 4), np.uint8)
    imp, scale = np.zeros((h, w)), np.zeros((h, w))
    x = 0
    for im in images:
        rgba[: im.height, x : x + im.width] = im.rgba
        imp[: im.height, x : x + im.width] = importance_map(im)
        opaque = max(1, int((im.rgba[..., 3] >= 128).sum()))
        scale[: im.height, x : x + im.width] = 1e4 / opaque
        x += im.width
    return RGBImage(rgba), imp, scale


def palette_from(images: list[RGBImage], n: int) -> Palette:
    """One palette of about `n` colours (plus accents) shared by several images at pixel
    scale: a scene set's or a cast's colours; each image counts the same."""
    joined, imp, scale = _side_by_side(images)
    return discover_palette(joined, n, importance=imp, scale=scale)


LIGHTS_SHARE, LIGHTS_N = 0.003, 4  # each scene's brightest pixels get colours of their own
DARKS_SHARE, DARKS_N = 0.01, 2  # ... and its darkest, for true blacks
SAME = 0.012  # OKLab distance below which two colours of the set are one


def merge_closest(colors: list[Color], limit: int) -> list[Color]:
    """`colors` cut to at most `limit` by merging the two nearest (OKLab) again and again,
    the merged colour being the first of the pair (an earlier colour is a scene's own)."""
    if limit < 1:
        raise ValueError("limit must be >= 1")
    out = list(colors)
    lab = srgb8_to_oklab(np.array([[c.r, c.g, c.b] for c in out], np.uint8)) if out else None
    while lab is not None and len(out) > limit:
        d = np.linalg.norm(lab[:, None] - lab[None], axis=-1)
        np.fill_diagonal(d, np.inf)
        i, j = np.unravel_index(np.argmin(d), d.shape)
        drop = max(i, j)
        out.pop(drop)
        lab = np.delete(lab, drop, axis=0)
    return out


def palette_per_image(
    images: list[RGBImage], per_image: int, max_colors: int | None = None
) -> Palette:
    """One palette for a set of scenes where each image brings its own `per_image` colours,
    plus colours for its brightest 0.3 % (flame cores, glints) and darkest 1 % (blacks);
    near-equal colours merge, and the closest merge further down to `max_colors` when the
    set is still too large. A palette fitted to all images at once gives the largest areas
    (grass) most colours and leaves a small scene's lights without theirs."""
    picked: list[Color] = []
    for image in images:
        picked += discover_palette(image, per_image, importance=importance_map(image)).colors
        rgb = image.rgba[..., :3][image.rgba[..., 3] >= 128]
        lum = srgb8_to_oklab(rgb)[:, 0]
        for share, n, top in ((LIGHTS_SHARE, LIGHTS_N, True), (DARKS_SHARE, DARKS_N, False)):
            cut = np.quantile(lum, 1 - share if top else share)
            few = rgb[lum >= cut] if top else rgb[lum <= cut]
            strip = RGBImage.from_array(few.reshape(1, -1, 3))
            picked += discover_palette(strip, n).colors[:n]
    lab = srgb8_to_oklab(np.array([[c.r, c.g, c.b] for c in picked], np.uint8))
    out: list[Color] = []
    kept: list[npt.NDArray[np.float64]] = []
    for c, v in zip(picked, lab, strict=True):
        if all(np.linalg.norm(v - k) >= SAME for k in kept):
            out.append(Color(c.r, c.g, c.b))
            kept.append(v)
    if max_colors is not None:
        out = merge_closest(out, max_colors)
    return Palette(out)


def ramp_keys_from(images: list[RGBImage], n: int) -> dict[str, str]:
    """Key colours for `n` ramps: the images' hue families (core.ramps.hue_families)."""
    joined, imp, scale = _side_by_side(images)
    opaque = joined.rgba[..., 3] >= 128
    lab = srgb8_to_oklab(joined.rgba[..., :3][opaque])
    weight = scale * (1 + ACCENT_BOOST * imp**2)  # small lights (fire, candles) count more
    return hue_families(lab, weight[opaque], n)


SWATCH = 24  # px per colour in a palette swatch
SWATCH_ROW = 16


def write_swatch(palette: Palette, path: Path) -> Path:
    """The palette as an image (its own columns, else 16 squares per row), to show an image
    model the colours."""
    per_row = palette.columns or SWATCH_ROW
    rows = -(-len(palette.colors) // per_row)
    size = (SWATCH * min(per_row, len(palette.colors)), SWATCH * rows)
    img = PILImage.new("RGBA", size, (0, 0, 0, 0))  # a short last row stays transparent
    for i, c in enumerate(palette.colors):
        x, y = (i % per_row) * SWATCH, (i // per_row) * SWATCH
        img.paste((c.r, c.g, c.b, 255), (x, y, x + SWATCH, y + SWATCH))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path

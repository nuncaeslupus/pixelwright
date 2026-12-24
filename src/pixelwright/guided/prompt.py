"""Phase 3: what the painter gets. The text, the plain render and the same render lit.

The text joins the style's prompt with what only this scene knows: its brief, where each thing
is, and which light is the strongest and where its shadows fall, measured on the maps.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt
from PIL import Image

from pixelwright.guided import GuidedError
from pixelwright.guided.blender import RENDER
from pixelwright.guided.finish import FinishSettings, GroupLight, lamp_colour, smooth
from pixelwright.guided.maps import Maps, SceneLight, Thing
from pixelwright.guided.raster import GLOWING, Floats, Mask, luma

FOLDER = "to-paint"
FILES = ("prompt.md", "render.png", "render-lit.png")
MATTERS = 0.5  # importance from which the text names a thing
FACES = 0.15  # cosine: a surface turned further away has no shadow, it is just dark
SHADED = 0.35  # of what the lamp would give there if nothing were in the way
SMALL = 0.25  # share of the picture that a lamp must reach before its shadows are the news
DEEP = 0.25  # how much of the plain render is left in the dark, for the painter to see it
SUN = 0.6  # how far the patch of a sun or moon stands out in the lit render
SPECK = 0.0005  # share of the picture: a smaller shadow is not worth a sentence


@dataclass(frozen=True)
class LightSays:
    group: str
    strength: float  # 1 for the strongest of the scene
    says: str


def lights(maps: Maps, settings: FinishSettings) -> list[LightSays]:
    """The lights, strongest first, each with where it falls and where its shadow does."""
    found = []
    for group, names in maps.light_groups().items():
        weight = settings.lights.get(group, GroupLight()).weight
        light = luma(maps[names[0]].astype(float))
        lamps = [lamp for lamp in maps.lights if lamp.group == group]
        found.append((weight * float(light.mean()), group, _falls(maps, light, names[0], lamps)))
    top = max((f[0] for f in found), default=0.0) or 1.0
    return [LightSays(g, s / top, says) for s, g, says in sorted(found, key=lambda f: -f[0])]


def _falls(maps: Maps, light: Floats, name: str, lamps: list[SceneLight]) -> str:
    where, ids, normal, seen = _surfaces(maps, light.shape)
    ideal = np.zeros(light.shape)
    for lamp in lamps:
        ideal += _unhindered(lamp, where, normal)
    ideal[~seen] = 0
    faces = ideal > np.percentile(ideal[seen], 20) if seen.any() else seen
    if not faces.any() or not lamps:
        return "No clear shadow."
    # what a surface gets with nothing in the way: the best lit ones tell the scale
    scale = float(np.percentile(light[faces] / ideal[faces], 95))
    lit = faces & (light > SHADED * scale * ideal)
    dark = faces & ~lit
    if lit.mean() < SMALL and any(lamp.kind == "sun" for lamp in lamps):
        patch = _biggest(seen & (light > SHADED * _peak(light)), light)
        if patch is None:
            return "It reaches nothing in the picture."
        on = _named(maps, ids[patch])
        return f"It only reaches a patch in the {_place(patch)}{on}; all the rest is in its shadow."
    patch = _biggest(dark, ideal)
    if patch is None:
        return "No clear shadow."
    middle = np.median(where[patch], axis=0)
    caster = _between(maps, middle, lamps, set(np.unique(ids[patch]).tolist()))
    of = f" of the {caster}" if caster else ""
    return f"Its main shadow{of} falls in the {_place(patch)}{_named(maps, ids[patch])}."


def _peak(light: Floats) -> float:
    """How strong a light is where it is strongest, without its few stray samples."""
    return max(float(np.percentile(light, 99.7)), 1e-6)


def _surfaces(
    maps: Maps, shape: tuple[int, ...]
) -> tuple[Floats, npt.NDArray[np.int64], Floats, Mask]:
    """Where each sample of the light map is in the room, in metres, and which way it looks."""
    rows, columns = (
        np.arange(n) * m // n for n, m in zip(shape, maps["object"].shape, strict=True)
    )
    pick = rows[:, None], columns[None]
    ids = maps["object"][pick].astype(np.int64)
    away = maps["distance"][pick].astype(float)
    k = shape[1] / maps.scene_size[0]
    x = ((np.arange(shape[1]) + 0.5) / k - maps.scene_size[0] / 2) / maps.camera.focal_px
    z = (maps.camera.horizon - (np.arange(shape[0]) + 0.5) / k) / maps.camera.focal_px
    where = np.stack([x[None] * away, away, z[:, None] * away], -1) + maps.camera.eye
    glows = [i for i, t in maps.things.items() if t.role in GLOWING]
    return where, ids, maps["normal"][pick] / 127.0, (ids > 0) & ~np.isin(ids, glows)


def _unhindered(lamp: SceneLight, where: Floats, normal: Floats) -> Floats:
    if lamp.kind == "sun" and lamp.direction is not None:
        to = -np.array(lamp.direction, float)
        cosine = normal @ (to / np.linalg.norm(to))
        out: Floats = np.where(cosine > FACES, cosine * lamp.power, 0)
        return out
    if lamp.position is None:
        return np.zeros(where.shape[:2])
    way = np.array(lamp.position, float) - where
    far = np.maximum(np.linalg.norm(way, axis=-1), 0.1)
    cosine = (normal * way).sum(-1) / far
    out = np.where(cosine > FACES, cosine * lamp.power / far**2, 0)
    return out


def _biggest(mask: Mask, weight: Floats) -> Mask | None:
    """The patch that counts most: wide, and where the light would be strong."""
    shape = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, label, stats, _ = cv2.connectedComponentsWithStats(shape)
    if n < 2:
        return None
    counts = np.bincount(label.ravel().astype(np.int64), weights=weight.ravel(), minlength=n)
    counts[0] = 0
    counts[stats[:, cv2.CC_STAT_AREA] < SPECK * mask.size] = 0
    best = int(counts.argmax())
    return np.asarray(label == best) if counts[best] > 0 else None


def _place(patch: Mask) -> str:
    rows, columns = np.nonzero(patch)
    return place(
        float(np.median(columns)) / patch.shape[1], float(np.median(rows)) / patch.shape[0]
    )


def place(x: float, y: float) -> str:
    """A part of the picture in words; 0 0 is its upper left corner."""
    across = "left" if x < 1 / 3 else "right" if x > 2 / 3 else "middle"
    down = "upper" if y < 1 / 3 else "lower" if y > 2 / 3 else ""
    if not down:
        return across if across == "middle" else f"middle {across}"
    return f"{down} {across}"


def called(thing: Thing) -> str:
    """The name of a thing in words that a painter understands: `bench.031` is a bench."""
    name = re.sub(r"[._ -]*\d+$", "", thing.icon.split(".")[0] or thing.group or thing.name)
    return re.sub(r"[._]+", " ", name).strip() or thing.material


def _named(maps: Maps, ids: npt.NDArray[np.int64]) -> str:
    counts: dict[str, int] = {}
    for i, n in zip(*np.unique(ids, return_counts=True), strict=True):
        if i in maps.things:
            name = called(maps.things[int(i)])
            counts[name] = counts.get(name, 0) + int(n)
    return f", on the {max(counts, key=lambda c: counts[c])}" if counts else ""


def _between(maps: Maps, spot: Floats, lamps: list[SceneLight], under: set[int]) -> str:
    """What stands between a spot in the shadow and the nearest lamp."""
    ways = [-np.array(p.direction, float) * 100 if p.kind == "sun" and p.direction
            else np.array(p.position, float) - spot for p in lamps
            if p.position or p.direction]  # fmt: skip
    if not ways:
        return ""
    way = min(ways, key=lambda w: float(np.linalg.norm(w)))
    first, name = 0.97, ""
    for thing in maps.things.values():
        if thing.box is None or thing.id in under or thing.role in GLOWING:
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            ends = (np.array(thing.box) - spot) / way
        enters, leaves = np.nanmax(ends.min(0)), np.nanmin(ends.max(0))
        if enters <= leaves and 0.02 < enters < first:
            first, name = float(enters), called(thing)
    return name


# --- the text -----------------------------------------------------------------------------


def text(maps: Maps, style: str, brief: Mapping[str, str], settings: FinishSettings) -> str:
    parts = [style.strip()]
    if told := [f"- {title.capitalize()}: {_line(said)}" for title, said in brief.items() if said]:
        parts.append("## This scene\n" + "\n".join(told))
    if things := _things(maps):
        parts.append("## What is where\n" + "\n".join(things))
    lines = []
    for n, light in enumerate(lights(maps, settings), 1):
        much = "the strongest" if n == 1 else _beside(light.strength)
        colour = next((p.colour for p in maps.lights if p.group == light.group), "ffffff")
        name = light.group.replace("_", " ")
        lines.append(f"{n}. {name.capitalize()}: {much}, colour #{colour}. {light.says}")
    if lines:
        parts.append(
            "## Lights of this scene, strongest first\n" + "\n".join(lines) + "\n\n"
            "There is no other light. Paint each shadow where it is said here, and nowhere else."
        )
    return "\n\n".join(parts) + "\n"


def _beside(strength: float) -> str:
    if strength > 0.5:
        return "nearly as strong"
    return "weaker" if strength > 0.1 else "much weaker, only where it is said"


def _line(said: str) -> str:
    return re.sub(r"\s+", " ", said).strip()


def _things(maps: Maps) -> list[str]:
    """Where the things that matter are, by the middle of what is seen of them."""
    units: dict[str, list[Thing]] = {}
    for t in maps.things.values():
        if t.importance >= MATTERS or t.use or t.icon:
            units.setdefault(t.group or t.name, []).append(t)
    places: dict[str, dict[str, int]] = {}
    ids = maps["object"]
    h, w = ids.shape
    count = np.bincount(ids.ravel(), minlength=2**16)
    rows, columns = (
        np.bincount(ids.ravel(), weights=grid.ravel(), minlength=2**16)
        for grid in np.indices(ids.shape)
    )
    for some in units.values():
        i = [t.id for t in some]
        if n := count[i].sum():
            at = place(float(columns[i].sum() / n / w), float(rows[i].sum() / n / h))
            here = places.setdefault(called(some[0]), {})
            here[at] = here.get(at, 0) + 1
    return [
        f"- {name}: " + ", ".join(at if n == 1 else f"{at} ({n})" for at, n in here.items())
        for name, here in places.items()
    ]


# --- the pictures -------------------------------------------------------------------------


def lit(render: Image.Image, maps: Maps, settings: FinishSettings) -> Image.Image:
    """The plain render in the light that the finished scene will have, with its shadows."""
    rgb = np.asarray(render.convert("RGB"))
    size = rgb.shape[1], rgb.shape[0]
    total: Floats = np.full(size[::-1], 1e-4)
    tint: Floats = np.zeros((*size[::-1], 2))
    colours = {lamp.group: lamp for lamp in reversed(maps.lights)}
    for group, names in maps.light_groups().items():
        chosen = settings.lights.get(group, GroupLight())
        light = luma(maps[names[0]].astype(float))
        strength = chosen.weight * cv2.resize(light, size, interpolation=cv2.INTER_LINEAR)
        total += strength
        if group in colours:
            tint += strength[..., None] * lamp_colour(colours[group]) * chosen.tint
    t = smooth(np.log(total / settings.dark) / np.log(settings.bright / settings.dark))
    for group, names in maps.light_groups().items():  # small patches that the mean would drown
        if group in colours and colours[group].kind == "sun":
            light = luma(maps[names[0]].astype(float))
            patch = np.clip(light / _peak(light), 0, 1) * SUN
            patch = np.asarray(cv2.resize(patch, size, interpolation=cv2.INTER_LINEAR), float)
            t = np.maximum(t, patch)
            tint += (patch * total)[..., None] * lamp_colour(colours[group])
    glows = [i for i, thing in maps.things.items() if thing.role in GLOWING]
    small = np.isin(maps["object"], [0, *glows]).astype(np.uint8)
    glow = cv2.resize(small, size, interpolation=cv2.INTER_NEAREST) > 0
    lab = cv2.cvtColor(rgb.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    gain = np.where(glow, 1, DEEP + (settings.gain - DEEP) * t)
    lab[..., 0] = np.minimum(lab[..., 0] * gain, 97)
    much = np.where(glow, 0, (0.5 + 0.5 * t) * settings.tint)
    lab[..., 1:] = lab[..., 1:] + much[..., None] * tint / total[..., None]
    out = np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB) * 255, 0, 255).round().astype(np.uint8)
    return Image.fromarray(out)


def save(folder: Path, said: str, maps: Maps, settings: FinishSettings) -> list[Path]:
    """`to-paint/`: the text and the two renders; one of them is uploaded with the text."""
    source = folder / "maps" / RENDER
    try:
        with Image.open(source) as image:
            render = image.convert("RGB")
    except FileNotFoundError as exc:
        raise GuidedError(f"{source} not found: run `pw scene maps` again to make it") from exc
    except (OSError, Image.DecompressionBombError) as exc:
        raise GuidedError(f"{source}: not a readable picture ({exc})") from exc
    w, h = maps.scene_size
    if render.width * h != render.height * w:
        raise GuidedError(f"{source}: {render.size} has not the shape of a scene of {w}x{h}")
    out = folder / FOLDER
    out.mkdir(exist_ok=True)
    paths = [out / name for name in FILES]
    paths[0].write_text(said, encoding="utf-8")
    render.save(paths[1])
    lit(render, maps, settings).save(paths[2])
    return paths

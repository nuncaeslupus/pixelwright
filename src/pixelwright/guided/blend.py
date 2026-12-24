"""Several paintings of one scene in one picture: a blend, and things taken from another one."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt
from PIL import Image
from scipy import ndimage as nd

from pixelwright.guided import GuidedError
from pixelwright.guided.maps import Maps, Thing
from pixelwright.guided.raster import Floats, Mask, Raster

MAIN = "painting"  # painting.png; the others are the files in PAINTINGS, by their name
PAINTINGS = "paintings"
PICTURES = (".png", ".jpg", ".jpeg", ".webp")
MATERIAL = "material:"  # before the name of a material, where a part is all that is made of it


@dataclass(frozen=True)
class Paint:
    """`[guided.finish.paint]`: which painting each thing is taken from."""

    base: str = MAIN
    second: str = ""  # `with` in the file
    amount: float = 0  # 0-1 of the second one, in all that `parts` does not name
    parts: Mapping[str, str] = field(default_factory=dict)  # kind of thing, or material
    ground: str = ""  # the painting that gives the sun or moon on the ground

    @property
    def names(self) -> set[str]:
        second = self.second if self.amount else ""
        return {self.base, second, self.ground, *self.parts.values()} - {""}

    @property
    def plain(self) -> bool:
        return self.names <= {MAIN}


def paint_from(raw: object) -> Paint:
    where = "[guided.finish.paint]"
    if not isinstance(raw, Mapping) or set(raw) - {"base", "with", "amount", "parts", "ground"}:
        raise GuidedError(f"{where} takes base, with, amount, parts and ground")
    parts, amount = raw.get("parts", {}), raw.get("amount", 0)
    if not isinstance(parts, Mapping):
        raise GuidedError(f"{where} parts must be a table: thing = painting")
    names = [raw.get("base", MAIN), raw.get("with", ""), raw.get("ground", ""), *parts.values()]
    if not all(isinstance(name, str) for name in names):
        raise GuidedError(f"{where}: a painting is told by its name")
    if isinstance(amount, bool) or not isinstance(amount, int | float) or not 0 <= amount <= 1:
        raise GuidedError(f"{where} amount must be from 0 to 1, got {amount!r}")
    if amount and not names[1]:
        raise GuidedError(f"{where} amount needs `with`, the painting to blend in")
    return Paint(names[0] or MAIN, names[1], float(amount), dict(parts), names[2])


def kind(thing: Thing) -> str:
    """What the model calls things like this one, without their number."""
    return (thing.group or thing.name).split(".")[0]


def others(folder: Path) -> dict[str, Path]:
    """The paintings beside the main one, by name."""
    found: dict[str, Path] = {}
    for path in sorted((folder / PAINTINGS).glob("*")):
        if path.suffix.lower() not in PICTURES:
            continue
        if not re.fullmatch("[a-z0-9_-]+", path.stem) or path.stem == MAIN or path.stem in found:
            raise GuidedError(
                f"{path}: name each painting once, in small letters, digits, - and _, "
                f"and not {MAIN!r}"
            )
        found[path.stem] = path
    return found


def open_painting(path: Path) -> Image.Image:
    try:
        with Image.open(path) as image:
            image.load()
            return image.convert("RGB")
    except (OSError, Image.DecompressionBombError) as exc:
        raise GuidedError(f"{path}: not a readable picture ({exc})") from exc


def to_lab(rgb: npt.NDArray[Any]) -> Floats:
    out = cv2.cvtColor((np.clip(rgb, 0, 255) / 255).astype(np.float32), cv2.COLOR_RGB2LAB)
    return np.asarray(out, float)


def to_rgb(lab: Floats) -> Floats:
    out = cv2.cvtColor(lab.astype(np.float32), cv2.COLOR_LAB2RGB)
    return np.asarray(np.clip(out * 255, 0, 255), float)


def painted_patch(lab: npt.NDArray[Any], ground: Mask) -> Floats:
    """Sun or moon that the painter laid on the ground (0-1): it is already lit."""
    cold = (lab[..., 2] < -8) & (lab[..., 0] > 50) & ground
    return np.asarray(np.clip(1.6 * nd.gaussian_filter(cold.astype(float), 1.2), 0, 1), float)


def ground_of(raster: Raster) -> Mask:
    return np.asarray(np.isin(raster.most(raster.ids), raster.role("paving", "board")))


def check_paint(maps: Maps, paint: Paint, paintings: Collection[str]) -> None:
    """Refuses a painting or a part that is not there."""
    if missing := paint.names - set(paintings):
        raise GuidedError(
            f"[guided.finish.paint] no painting {', '.join(sorted(missing))}: "
            f"there is {', '.join(sorted(paintings))}"
        )
    for part in paint.parts:
        if not _named(maps, part)[1]:
            kinds = ", ".join(sorted({kind(t) for t in maps.things.values()}))
            raise GuidedError(f"[guided.finish.paint] nothing is called {part!r}: {kinds}")


def _named(maps: Maps, part: str) -> tuple[int, list[int]]:
    """The things that a part speaks of, and how closely: a material, a kind, a group, a name."""
    called = {t.id: (MATERIAL + t.material, kind(t), t.group, t.name) for t in maps.things.values()}
    for close in range(4):
        if ids := [i for i, names in called.items() if names[close] == part]:
            return close, ids
    return 0, []


class Mixer:
    """The same choice for the paintings and for what phase 4 made of each."""

    def __init__(self, maps: Maps, paint: Paint, paintings: Mapping[str, Image.Image]) -> None:
        check_paint(maps, paint, paintings)
        self.paint = paint
        self.rasters = {n: Raster.build(maps, paintings[n]) for n in paint.names | {paint.base}}
        some = self.rasters[paint.base]
        self.k, ids, owner = some.k, some.ids, some.most(some.ids)
        # what is said of one thing goes over what is said of all its material
        parts = sorted((*_named(maps, part), name) for part, name in paint.parts.items())
        self.fine = [(name, np.isin(ids, taken)) for _, taken, name in parts]
        self.coarse = [(name, np.isin(owner, taken)) for _, taken, name in parts]
        self.ground = ground_of(some)

    def picture(self, pictures: Mapping[str, npt.NDArray[Any]]) -> Floats:
        """Of phase 4, at the size of the scene."""
        labs = {name: to_lab(pictures[name]) for name in self.rasters}
        out = self._mix(labs, self.coarse)
        if self.paint.ground:
            out = self._ground(out, labs[self.paint.ground], self.cover(labs, out))
        return to_rgb(out)

    def painting(self, pictures: Mapping[str, npt.NDArray[Any]]) -> Image.Image:
        """What the painter would have sent."""
        labs = {name: to_lab(raster.paint) for name, raster in self.rasters.items()}
        out = self._mix(labs, self.fine)
        if self.paint.ground:
            small = {name: to_lab(pictures[name]) for name in self.rasters}
            cover = self.cover(small, self._mix(small, self.coarse))
            full = cover.repeat(self.k, 0).repeat(self.k, 1)
            out = self._ground(out, labs[self.paint.ground], full)
        return Image.fromarray(to_rgb(out).round().astype(np.uint8))

    def _mix(self, labs: Mapping[str, Floats], masks: list[tuple[str, Mask]]) -> Floats:
        p = self.paint
        out = labs[p.base].copy()
        if p.amount:
            out += p.amount * (labs[p.second] - out)
        for name, mask in masks:
            out[mask] = labs[name][mask]
        return out

    def cover(self, labs: Mapping[str, Floats], mixed: Floats) -> Floats:
        """How much of the ground comes from the painting with the light that was chosen."""
        there = [painted_patch(lab, self.ground) for lab in (labs[self.paint.ground], mixed)]
        most = np.maximum(*there) * self.ground
        return np.asarray(np.where(most > 0.04, np.minimum(1, 1.3 * most), 0), float)

    @staticmethod
    def _ground(out: Floats, other: Floats, cover: Floats) -> Floats:
        return np.asarray(out + (other - out) * cover[..., None], float)


def blended(
    folder: Path, maps: Maps, painting: Image.Image, paint: Paint, pictures: Mapping[str, Any]
) -> tuple[Image.Image, list[Floats]]:
    """The painting and what phase 4 made of it, `pictures[name]`, mixed as `paint` says."""
    paths = others(folder)
    paintings = {
        MAIN: painting,
        **{n: open_painting(p) for n, p in paths.items() if n in paint.names},
    }
    mixer = Mixer(maps, paint, paintings)
    needed = {name: pictures[name] for name in mixer.rasters}
    first = {name: some[0] for name, some in needed.items()}
    layers = len(next(iter(needed.values())))
    mixed = [mixer.picture({name: some[i] for name, some in needed.items()}) for i in range(layers)]
    return mixer.painting(first), mixed

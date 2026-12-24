"""Props too small to survive the reduction, drawn from a few shapes in their painted colours.

A thing asks for one in `objects.json`: each of its parts says `"icon": "<shape>.<part>"`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from pixelwright.guided import GuidedError
from pixelwright.guided.raster import Floats, Mask, Raster, luma

SHAPES = {"mug": ("body", "hoop", "foam", "handle")}
SMALLEST_PX = 20  # a mug that covers less than this stays as painted


@dataclass(frozen=True)
class Mug:
    x: int
    top: int
    bottom: int
    width: int
    wood: Floats
    iron: Floats
    cream: Floats
    hidden: bool


def draw_icons(raster: Raster, out: Floats, hide: list[str]) -> None:
    """Paint out what the painter made of them, then draw them. `hide`: groups to leave out."""
    _check(raster)
    h, w = raster.shape
    mugs = []
    old = np.zeros((h, w), bool)
    lit = raster.share(np.isin(raster.ids, raster.role("flame", "candle"))) > 0.1
    for group in _groups(raster, "mug"):
        part = {p: _part(raster, group, f"mug.{p}") for p in SHAPES["mug"]}
        body = part["body"] | part["hoop"] | part["foam"]
        whole = part["body"].any() and part["foam"].any()
        if body.sum() < SMALLEST_PX * raster.k**2 or not whole:
            continue
        k = raster.k
        ys, xs = np.nonzero(body)
        width = round((xs.max() - xs.min() + 1) / k)
        top, bottom = round(ys.min() / k), round((ys.max() + 1) / k)
        x = round(((xs.min() + xs.max() + 1) / k - width) / 2)
        # the painter makes foam and handle bigger than the 3D does
        place = raster.share(body | part["handle"]) > 0.08
        place[top + 1 : bottom - 1, x + width : x + width + 3] = True
        place[max(0, top - 1) : top + 2, x : x + width] = True
        old |= place & ~lit
        wood = _tone(raster, part["body"], 0.45)
        iron = _tone(raster, part["hoop"], 0.6) if part["hoop"].any() else wood * 0.6
        cream = _tone(raster, part["foam"], 0.4)
        mugs.append(Mug(x, top, bottom, width, wood, iron, cream, group in hide))
    if mugs:
        _paint_out(raster, out, old, lit)
    for mug in mugs:
        if not mug.hidden:
            after = [other.x for other in mugs if other.x > mug.x]
            _draw_mug(out, mug, room=min(after, default=mug.x + mug.width + 9) - mug.x - mug.width)


def _check(raster: Raster) -> None:
    known = [f"{shape}.{part}" for shape, parts in SHAPES.items() for part in parts]
    for thing in raster.maps.things.values():
        if thing.icon and thing.icon not in known:
            raise GuidedError(
                f"{thing.name}: no icon part {thing.icon!r}; there is {', '.join(known)}"
            )
        if thing.icon and not thing.group:
            raise GuidedError(f"{thing.name}: an icon needs the group its parts share")


def _groups(raster: Raster, shape: str) -> list[str]:
    things = raster.maps.things.values()
    return list(dict.fromkeys(t.group for t in things if t.icon.startswith(f"{shape}.")))


def _part(raster: Raster, group: str, icon: str) -> Mask:
    out: Mask = np.isin(raster.ids, raster.select(lambda t: t.group == group and t.icon == icon))
    return out


def _tone(raster: Raster, where: Mask, above: float) -> Floats:
    colours, tone = raster.paint[where], raster.light[where]
    out: Floats = np.median(colours[tone >= np.quantile(tone, above)], axis=0)
    return out


def _paint_out(raster: Raster, out: Floats, old: Mask, lit: Mask) -> None:
    """What is behind: the nearest pixels of the same row that are no small thing and no flame."""
    source, w = out.copy(), out.shape[1]
    others = raster.select(lambda t: t.role in ("prop", "rail") and not t.icon)
    busy = old | _wider(raster.share(np.isin(raster.ids, others)) > 0.05) | _wider(lit)
    for y, x in np.argwhere(old):
        beside = [c for g in range(1, 24) for c in (x - g, x + g) if 0 <= c < w and not busy[y, c]]
        if beside:
            out[y, x] = np.median(source[y, beside[:3]], axis=0)


def _wider(m: Mask) -> Mask:
    out = m.copy()
    out[:, 1:] |= m[:, :-1]
    out[:, :-1] |= m[:, 1:]
    return out


def _draw_mug(out: Floats, mug: Mug, room: int) -> None:
    """Foam, staves with two hoops, and a handle with a hole in it."""
    rows, columns = out.shape[:2]
    iron = mug.iron * np.clip(100 / max(float(luma(mug.iron)), 1), 1, 2)
    high, wide = mug.bottom - mug.top, mug.width

    def put(y: int, x: int, colour: Floats) -> None:
        if 0 <= y < rows and 0 <= x < columns:
            out[y, x] = np.clip(colour, 0, 250)

    foam = 3 if high >= 10 else 2
    for r in range(foam):
        for c in range(wide):
            if r == 0 and (c == 0 or c >= wide - 1 - (wide > 6)):
                continue
            bright = r == 0 or c < wide * 0.4
            tone = 1.08 if bright else 0.92 if r < foam - 1 and c < wide - 1 else 0.74
            put(mug.top + r, mug.x + c, mug.cream * tone)
    n, top = high - foam, mug.top + foam
    hoops = {1 if n > 5 else 0, n - 2 if n > 6 else n - 1}
    side = {0: 0.9, 1: 1.18, wide - 2: 0.8, wide - 1: 0.55}  # turned: lit on the left
    for r in range(n):
        for c in range(wide):
            shade = (1.18 if c == 1 else side.get(c, 1)) * (0.66 if r == 0 else 1)
            put(top + r, mug.x + c, (iron if r in hoops else mug.wood) * shade)
    low, right = mug.bottom - 3, mug.x + wide
    behind = out[max(0, top) : max(0, low), right : right + 4]
    dark = behind.size == 0 or np.median(luma(behind)) < 85
    grip = iron * (1.35 if dark else 0.42)  # light on dark, dark on light
    reach = 2 if wide >= 5 and room > 4 else 1
    for x in range(right, right + reach):
        put(top, x, grip)
        put(low, x, grip * 0.8)
    for y in range(top + 1, low):
        put(y, right + reach, grip * 0.9)

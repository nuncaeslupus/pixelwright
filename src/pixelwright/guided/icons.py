"""Props too small to survive the reduction, drawn from a few shapes in their painted colours.

A thing asks for one in `objects.json`: each of its parts says `"icon": "<shape>.<part>"`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from pixelwright.guided import GuidedError
from pixelwright.guided.raster import Floats, Mask, Raster, luma

SHAPES = {"mug": ("body", "hoop", "foam", "handle"), "skull": ("bone", "eye"),
          "chain": ("link",)}  # fmt: skip
SMALLEST_PX = 20  # a mug that covers less than this stays as painted
CHAIN_LIGHT = 105  # 0-255: worn iron catches some light, or its links cannot be told apart
CHAIN_PX = (1, 6)  # px wide
LINK = (  # one seen from the front, then one from its side
    "211",
    "2#1",
    "2#1",
    "111",
    ".2.",
    ".1.",
)
HOOK = (".2..", ".1..", ".1.2", ".121")
CHAIN_TONES = {"2": 1.0, "1": 0.58, "#": 0.13}
SKULL = (  # turned to its left, lit from its upper left; # is a hole
    "..2332...",
    ".233322..",
    "23333221.",
    "333332211",
    "3##3##211",
    "2##2##21.",
    ".22#2221.",
    ".1212121.",
    "..21211..",
)
SKULL_TONES = {"3": 1.15, "2": 0.95, "1": 0.68, "#": 0.2}
SKULL_LIGHT = 185  # 0-255: bone is pale, also where the painter left it in the shade
SKULL_PX = (7, 12)  # px wide: one much smaller or larger stays as painted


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
    _mugs(raster, out, hide)
    _skulls(raster, out, hide)
    _chains(raster, out, hide)


def _mugs(raster: Raster, out: Floats, hide: list[str]) -> None:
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


def _skulls(raster: Raster, out: Floats, hide: list[str]) -> None:
    lit = raster.share(np.isin(raster.ids, raster.role("flame", "candle"))) > 0.1
    k, (rows, columns) = raster.k, raster.shape
    for group in _groups(raster, "skull"):
        bone, eye = (_part(raster, group, f"skull.{p}") for p in SHAPES["skull"])
        whole = bone | eye
        if not bone.any():
            continue
        ys, xs = np.nonzero(whole)
        wide = (np.ptp(xs) + 1) / k
        if not SKULL_PX[0] <= wide <= SKULL_PX[1]:
            continue
        colour, distance = _tone(raster, bone, 0.75), 1 / np.median(raster.inverse[whole])
        colour = colour * np.clip(SKULL_LIGHT / max(float(luma(colour)), 1), 1, 1.4)
        nearer = raster.share(raster.inverse > 1.01 / distance) > 0.5
        place = _wider(raster.share(whole) > 0.08) & ~nearer & ~lit
        _paint_out(raster, out, place, lit)
        if group in hide:
            continue
        high, across = len(SKULL), len(SKULL[0])
        top = round((ys.max() + 1) / k) - high
        ends = _lowest(raster, group)
        if ends - (ys.max() + 1) / k > 1.5:  # something covers its lower part
            top = round(ends) - high
        left = round((xs.min() + xs.max() + 1) / k / 2 - across / 2)
        turned = eye.any() and np.nonzero(eye)[1].mean() > np.nonzero(bone)[1].mean()
        for y, row in enumerate(SKULL, top):
            for x, tone in enumerate(row[::-1] if turned else row, left):
                inside = 0 <= y < rows and 0 <= x < columns
                if tone != "." and inside and not nearer[y, x] and not lit[y, x]:
                    out[y, x] = np.clip(colour * SKULL_TONES[tone], 0, 250)


def _chains(raster: Raster, out: Floats, hide: list[str]) -> None:
    """Links one by one, and a hook at the end: a chain is too thin to survive as it was painted."""
    lit = raster.share(np.isin(raster.ids, raster.role("flame", "candle"))) > 0.1
    k, (rows, columns) = raster.k, raster.shape
    for group in _groups(raster, "chain"):
        whole = _part(raster, group, "chain.link")
        if not whole.any():
            continue
        ys, xs = np.nonzero(whole)
        top, bottom, middle = (
            round(ys.min() / k),
            round((ys.max() + 1) / k),
            int(np.median(xs)) // k,
        )
        wide = np.median(np.bincount(ys)[np.unique(ys)]) / k
        if not CHAIN_PX[0] <= wide <= CHAIN_PX[1] or bottom - top < len(LINK) + len(HOOK):
            continue
        third = np.ptp(ys) / 3
        if abs(np.median(xs[ys < ys.min() + third]) - np.median(xs[ys > ys.max() - third])) > 2 * k:
            continue  # it hangs at a slant: these links only go straight down
        colour = _tone(raster, whole, 0.6)
        colour = (colour + luma(colour)) / 2  # made lighter, a dark blue would shout
        colour = colour * np.clip(CHAIN_LIGHT / max(float(luma(colour)), 1), 1, 4)
        nearer = raster.share(raster.inverse > 1.01 * np.median(raster.inverse[whole])) > 0.5
        _paint_out(raster, out, _wider(raster.share(whole) > 0.05) & ~nearer & ~lit, lit)
        if group in hide:
            continue
        body = bottom - top - len(HOOK)
        links = (LINK * (body // len(LINK) + 1))[-body:]  # what does not fit is at the top
        for y, row in enumerate(links + HOOK, top):
            for x, tone in enumerate(row, middle - 1):
                inside = 0 <= y < rows and 0 <= x < columns
                if tone != "." and inside and not nearer[y, x] and not lit[y, x]:
                    out[y, x] = np.clip(colour * CHAIN_TONES[tone], 0, 250)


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


def _lowest(raster: Raster, group: str) -> float:
    """The row where the parts of an icon end in the model, covered or not; 0 if it does not say."""
    boxes = [t.box for t in raster.maps.things.values() if t.group == group and t.icon and t.box]
    if not boxes:
        return 0
    corners = np.array(boxes).reshape(-1, 3)
    return float(raster.project((0, corners[:, 1].min(), corners[:, 2].min()))[1])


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

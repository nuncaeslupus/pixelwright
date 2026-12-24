"""Single things redrawn on the pixel grid, stone walls, and an even amount of contrast."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy import ndimage as nd

from pixelwright.guided.raster import NEAR4, Floats, Ints, Mask, Raster, luma, shift

SQUARE = np.ones((3, 3), bool)


@dataclass(frozen=True)
class CandleShape:
    """A candle too small to survive a reduction: where to draw it."""

    x: int
    top: int
    bottom: int
    flame: int  # px tall
    width: int
    wax: tuple[float, float, float]


INK = 0.75  # darker than this beside a candle, compared with what is behind it, is its old outline
INK_REACH = 2  # px: how far from the shape of the 3D that outline can be


# --- stone walls ------------------------------------------------------------------------


def walls(
    raster: Raster, out: Floats, stones: list[int], joints: list[int], fill: Floats,
    cover: Floats, *, smallest: float, bulge: float, grey: float, black: float,
) -> tuple[Mask, Floats]:  # fmt: skip
    """One closed joint, a pixel wide, between stones. Which stones there are comes from the 3D;
    where the joint runs, from the painting. Returns the joints and the picture of the walls."""
    (h, w), half = raster.shape, raster.k // 2
    ids = raster.ids[::2, ::2]
    stone = np.isin(ids, stones)
    light = raster.light[::2, ::2]
    around = nd.percentile_filter(light[::2, ::2], 65, 21)
    around = np.repeat(np.repeat(around, 2, 0), 2, 1)[: light.shape[0], : light.shape[1]]
    patch, _ = nd.label(nd.binary_dilation(stone, iterations=8))
    size = np.bincount(patch[stone], minlength=patch.max() + 1)
    wall = size[patch] > smallest * half * half  # a few bare stones in the plaster are no wall
    stone &= wall
    hill = 255 * (1 - nd.gaussian_filter(light, 1) / np.maximum(around, 1))
    marks = np.zeros(ids.shape, np.int32)
    boxes = nd.find_objects(ids)
    for n, i in enumerate(stones, 2):
        box = boxes[i - 1] if i <= len(boxes) else None
        if box is not None and (ids[box] == i).sum() >= 12:
            depth = nd.distance_transform_edt(np.pad(ids[box] == i, 1))[1:-1, 1:-1]
            marks[box][depth > 0.45 * depth.max()] = n
    marks[~nd.binary_closing(stone, np.ones((21, 21))) & ~np.isin(ids, joints)] = 1
    hills = np.repeat(np.clip(hill, 0, 255).astype(np.uint8)[..., None], 3, 2)
    regions = np.maximum(cv2.watershed(hills, marks), 0)  # 0: the ridges between two regions
    top = _most_common(regions.reshape(h, half, w, half).swapaxes(1, 2).reshape(h * w, -1))
    top = top.reshape(h, w)
    line = np.zeros((h, w), bool)
    for dy, dx in ((0, 1), (1, 0)):
        other = shift(top, dy, dx)
        edge = (top != other) & (top > 1) & (other > 1)
        edge[-1] = edge[:, -1] = False
        ys, xs = np.nonzero(edge)
        here = cover[ys, xs] >= cover[ys + dy, xs + dx]
        line[np.where(here, ys, ys + dy), np.where(here, xs, xs + dx)] = True
    for y, x in np.argwhere(line):  # drop what is not needed to keep two stones apart
        if y in (0, h - 1) or x in (0, w - 1):
            continue
        free = [top[y + a, x + b] for a, b in NEAR4 if not line[y + a, x + b]]
        if len(free) >= 2 and all(f == top[y, x] for f in free):
            line[y, x] = False
    rim = np.zeros((h, w), bool)  # the outside of the wall: only where the painter drew it
    for step in NEAR4:
        rim |= (top > 1) & (shift(top, *step) == 1)
    rim &= cover > 0.3
    deep = np.clip((nd.uniform_filter(cover, 3) - 0.2) / 0.35, 0, 1)
    fill = fill * _cushion(np.where(line | (top < 2), 0, top), bulge)[..., None]
    fill[rim] *= 0.8
    tone = np.where(line, grey + (black - grey) * deep, 1)
    cool = np.where(line[..., None], [0.95, 0.97, 1.07], 1)
    outside = ~wall.reshape(h, half, w, half).any((1, 3))
    return line & ~outside, np.where(outside[..., None], out, fill * tone[..., None] * cool)


def _most_common(rows: Ints) -> Ints:
    """Per row, its most frequent value above 0 (the smallest one if two tie)."""
    rows = np.sort(rows, axis=1)
    first = np.ones(rows.shape, bool)
    first[:, 1:] = rows[:, 1:] != rows[:, :-1]
    index = np.arange(rows.shape[1])
    start = np.maximum.accumulate(np.where(first, index, 0), axis=1)
    length = np.where(rows > 0, index - start + 1, 0)
    best: Ints = rows[np.arange(len(rows)), length.argmax(1)]
    return best


def _cushion(stones: Ints, amount: float) -> Floats:
    """Each stone light where it turns up and left, dark down and right, its corners rounded."""

    def to_end(dy: int, dx: int) -> Ints:  # 1: last pixel of the stone that way, 4: far from it
        n = np.full(stones.shape, 4)
        same = np.ones(stones.shape, bool)
        for k in range(1, 4):
            still = shift(stones, dy * k, dx * k) == stones
            n[same & ~still] = k
            same &= still
        return n

    up, down, left, right = (to_end(*v) for v in ((-1, 0), (1, 0), (0, -1), (0, 1)))
    tall = np.clip((up + down - 2) / 3, 0.35, 1)
    wide = np.clip((left + right - 2) / 3, 0.35, 1)
    fall = np.array([0, 1, 0.35, 0.08, 0])
    v = tall * (0.26 * fall[up] - 0.36 * fall[down])
    v = v + wide * (0.12 * fall[left] - 0.24 * fall[right]) + 0.05
    corner = ((up == 1) | (down == 1)) & ((left == 1) | (right == 1))
    v = np.where(corner, np.minimum(v, 0) - 0.1, v)
    out: Floats = np.where(stones > 0, 1 + amount * v, 1)
    return out


# --- small rules ------------------------------------------------------------------------


def slab(out: Floats, m: Mask) -> None:
    """A shelf: lit upper edge, body, dark underside and a shadow below."""
    top, bottom = m & ~shift(m, -1, 0), m & ~shift(m, 1, 0)
    out[top] *= 1.16
    out[bottom & ~top] *= 0.55
    out[shift(bottom, -1, 0) & ~m] *= 0.72


def even(out: Floats, skip: Mask, keep: Mask, *, goal: float, strength: float) -> Floats:
    """The same amount of contrast everywhere: calm what shouts, lift what is flat."""
    tone = np.log(luma(out) + 6)
    detail = tone - nd.median_filter(tone, 7)
    weight = nd.gaussian_filter((~skip).astype(float), 9)
    power = nd.gaussian_filter(np.where(skip, 0, detail**2), 9) / np.maximum(weight, 0.05)
    local = np.sqrt(power)
    wanted = np.median(local[~skip]) * goal
    gain = np.clip((wanted / np.maximum(local, 0.01)) ** strength, 0.6, 1.6)
    gain = np.where(keep, 1, gain)
    result: Floats = out * np.where(skip, 1, np.exp((gain - 1) * detail))[..., None]
    return result


def shade_rails(out: Floats, drawn: Ints, rails: dict[int, bool], amount: float) -> None:
    """Light on the upper (or left) side, dark on the other: a thin rail reads like a beam."""
    for i, steep in rails.items():
        m = drawn == i
        before, after = ((0, -1), (0, 1)) if steep else ((-1, 0), (1, 0))
        first, last = m & (shift(drawn, *before) != i), m & (shift(drawn, *after) != i)
        out[first] *= 1 + 0.16 * amount
        out[last & ~first] *= 1 - 0.42 * amount


def draw_candle(out: Floats, c: CandleShape, frame: int = 0) -> None:
    """A slim stick of wax and a flame wider than it, with a pointed tip that moves by frames."""
    rows, columns = out.shape[:2]
    wax, f = np.array(c.wax), frame % 8
    lean, tall = (0, 0, 1, 0, 0, -1, 0, 0)[f], c.flame - (0, 0, 1, 0, 1, 0, 0, 1)[f]

    def blend(y: int, x: int, colour: tuple[int, int, int], a: float) -> None:
        if 0 <= y < rows and 0 <= x < columns:
            out[y, x] = out[y, x] * (1 - a) + np.array(colour, float) * a

    for y in range(max(0, c.top), min(rows, c.bottom + 1)):
        out[y, c.x] = wax * (1.12 if y < c.top + 2 else 0.95 if y < c.bottom else 0.8)
        if c.width > 1 and c.x + 1 < columns:
            out[y, c.x + 1] = wax * (0.8 if y < c.bottom else 0.62)
    root, x = c.top - 1, c.x + (c.width > 1 and f in (2, 3))
    for dy in range(-tall - 1, 2):  # glow in the air around it
        for dx in range(-2, 3):
            if abs(dx) + abs(dy + 1) * 0.6 <= 2.4:
                blend(root + dy, x + dx, (255, 170, 70), 0.13)
    blend(root, x, (255, 236, 160), 1)
    blend(root - 1, x, (255, 248, 205), 1)
    for side in (-1, 1):
        blend(root - 1, x + side, (255, 160, 48), 0.62 if side == (lean or 1) else 0.4)
        blend(root, x + side, (240, 130, 40), 0.22)
    for k in range(2, tall):
        tip = k == tall - 1
        blend(
            root - k,
            x + (lean if tip else 0),
            (244, 124, 36) if tip else (255, 196, 70),
            0.92 if tip else 1,
        )


# --- one thing alone --------------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    """One thing to redraw. `amount` is its importance: 0 leaves it as painted, 1 is sharpest."""

    ids: Collection[int]
    amount: float
    framed: bool = False  # posts and arms, each lit by itself; otherwise one solid shape
    symmetric: bool = False
    fire: Collection[int] = ()
    wax: Collection[int] = ()
    iron: Collection[int] = ()


@dataclass
class _Shape:
    on: Mask  # pixels of the new shape
    old: Mask  # pixels it covered before
    part: Ints  # which of its parts each pixel shows
    colour: dict[tuple[int, int], Floats] = field(default_factory=dict)


def redraw(
    raster: Raster, out: Floats, job: Job, before: Floats, hidden: Mask, own: Ints,
    *, post: float, ring: float, round_dark: float,
) -> CandleShape | None:  # fmt: skip
    """Snap one thing to the grid and colour it only with its own paint. `before` is the tone
    the scene gave each place, so that the light stays; `hidden` is what stands in front."""
    shape = _snap(raster, job)
    on, part = shape.on, shape.part
    if not shape.colour:
        return None
    for y, x in np.argwhere(shape.old & ~on):  # where the thing no longer is: its surroundings
        a = np.s_[max(0, y - 2) : y + 3, max(0, x - 2) : x + 3]
        free = ~shape.old[a] & ~on[a]
        if free.any():
            out[y, x] = np.median(out[a][free], axis=0)
    middle = float(np.median([luma(c) for c in shape.colour.values()]))
    for (y, x), colour in shape.colour.items():
        if part[y, x] in job.fire:
            out[y, x] = np.minimum(colour * 1.12, 255)
            continue
        gain = 1 + 0.5 * job.amount * (luma(colour) - middle) / max(middle, 20)
        tone = before[y, x] * (1 - job.amount) + job.amount * max(before[y, x], 0.95)
        out[y, x] = colour * np.clip(gain, 0.6, 1.5) * tone
    _darken_iron(out, on, np.isin(part, list(job.iron)))
    if job.symmetric and job.amount >= 0.9:
        _clear_old_outline(out, on, hidden, own)
    if job.framed:
        _light_parts(out, shape, post)
        _outline(out, shape, job, hidden, ring)
        return None
    candle = _candle_of(raster, out, shape, job) if job.fire else None
    if candle:
        _clear_ink(raster, out, shape, hidden, own)
    dark_and_round = middle < 80 and on.sum() >= 20 and job.amount < 0.9
    if dark_and_round and not job.fire and not job.symmetric:
        # one light dot in the middle of a dark pot looks like a camera: light it from the left
        light, columns = luma(out), np.nonzero(on)[1]
        wide = max(int(np.ptp(columns)), 1)
        across = np.clip((np.arange(on.shape[1]) - columns.min()) / wide, 0, 1)
        flat = np.minimum(1, 1.12 * np.median(light[on]) / np.maximum(light, 1))
        out[on] *= (flat * (1 + round_dark - 0.75 * across))[on][:, None]
    _inner_edge(out, shape, job, hidden, middle)
    return candle


def _snap(raster: Raster, job: Job) -> _Shape:
    """Move it by half a pixel at most, to wherever its cells come out cleanest."""
    k = raster.k
    group = np.array(sorted(job.ids))
    m = np.isin(raster.ids, group)
    reach = k // 2
    ys, xs = np.nonzero(m)
    top, left = max(0, int(ys.min()) // k - 1), max(0, int(xs.min()) // k - 1)
    crop = m[top * k : (int(ys.max()) // k + 2) * k, left * k : (int(xs.max()) // k + 2) * k]
    h, w = crop.shape[0] // k, crop.shape[1] // k
    best = None
    for sx in range(-reach, reach + 1):
        for sy in range(-(reach - 1), reach):
            moved = np.roll(crop, (sy, sx), (0, 1))
            cover = moved.reshape(h, k, w, k).mean((1, 3))
            cost = np.minimum(cover, 1 - cover).sum() + 0.05 * (abs(sx) + abs(sy))
            if best is None or cost < best[0]:
                best = (cost, sy, sx, cover)
    assert best is not None
    _, sy, sx, part = best
    cover = np.zeros(raster.shape)
    cover[top : top + h, left : left + w] = part
    paint, ids = np.roll(raster.paint, (sy, sx), (0, 1)), np.roll(raster.ids, (sy, sx), (0, 1))
    on = cover >= (0.42 if job.framed else 0.5)
    if job.symmetric:
        on = _symmetric(cover)
    shape = _Shape(on, raster.share(m) >= 0.35, np.zeros(on.shape, np.int64))
    shine = np.median(raster.light[m]) * 1.4
    fire = list(job.fire)
    enough = max(2, k * k // 6)
    for y, x in np.argwhere(on):
        rows = slice(y * k, (y + 1) * k)
        a = np.s_[rows, x * k : (x + 1) * k]
        inside = np.isin(ids[a], group)
        for reach in range(1, 5):  # a cell added for symmetry borrows the paint beside it
            if inside.sum() >= enough:
                break
            a = np.s_[rows, max(0, x - reach) * k : (x + reach + 1) * k]
            inside = np.isin(ids[a], group)
        if not inside.any():
            on[y, x] = False
            continue
        values, counts = np.unique(ids[a][inside], return_counts=True)
        burning = values[np.isin(values, fire)]
        lit = len(burning) and np.isin(ids[a], fire).mean() > 0.25
        p = int(burning[0] if lit else values[counts.argmax()])
        colours = paint[a][ids[a] == p]
        tone = luma(colours)
        shape.part[y, x] = p
        colour = np.median(colours[tone >= np.quantile(tone, 0.6 if p in fire else 0.35)], axis=0)
        if job.amount >= 0.8 and p not in fire and (tone > shine).mean() > 0.2:
            colour = np.median(colours[tone > shine], axis=0) * 1.1
        shape.colour[int(y), int(x)] = colour
    return shape


def _symmetric(cover: Floats) -> Mask:
    """The same on both sides of its axis: every row has a width of the same parity."""
    h, w = cover.shape
    widths = cover.sum(1)
    axis = (cover.sum(0) * (np.arange(w) + 0.5)).sum() / cover.sum()
    rows = np.flatnonzero(widths >= 0.5)

    def fit(parity: int) -> Ints:
        whole = np.maximum(parity + 2 * np.rint((widths - parity) / 2), 2 - parity)
        out: Ints = whole.astype(np.int64)
        return out

    parity = min((0, 1), key=lambda p: float(np.abs(fit(p) - widths)[rows].sum()))
    fitted, on = fit(parity), np.zeros((h, w), bool)
    for y in rows:
        n = fitted[y]
        left = int(np.floor(axis)) - n // 2 if parity else round(axis - n / 2)
        on[y, max(0, left) : left + n] = True
    return on


def _darken_iron(out: Floats, on: Mask, iron: Mask) -> None:
    """A dark iron handle must not end as a lone light dot."""
    if not iron.any():
        return
    beside = nd.binary_dilation(on & iron, SQUARE)
    grey = (np.ptp(out, axis=-1) < 85) & ~on & (nd.minimum_filter(luma(out), 3) < 75)
    for y, x in np.argwhere(beside & (iron | grey)):
        out[y, x] *= min(1.0, 62 / max(float(luma(out[y, x])), 1))


def _clear_old_outline(out: Floats, on: Mask, hidden: Mask, own: Ints) -> None:
    """Nothing of the wider painted outline may stay beside the new shape."""
    around = nd.binary_dilation(on, SQUARE)
    for y, x in np.argwhere(around & ~on & ~hidden):
        a = np.s_[y, max(0, x - 5) : x + 6]
        side = 1 if on[y, max(0, x - 2) : x].any() else -1
        beyond = min(max(x + side, 0), on.shape[1] - 1)
        free = ~around[a] & ~hidden[a] & (own[a] == own[y, beyond])
        if free.any():
            colours = out[a][free]
            out[y, x] = colours[np.argsort(luma(colours))[len(colours) // 2]]


def _light_parts(out: Floats, shape: _Shape, amount: float) -> None:
    """Posts and arms: each one lit from its upper left, dark on its lower right."""
    padded = np.pad(shape.part, 1)
    for y, x in shape.colour:
        here = shape.part[y, x]
        up, down = padded[y, x + 1] != here, padded[y + 2, x + 1] != here
        left, right = padded[y + 1, x] != here, padded[y + 1, x + 2] != here
        if (right and not left) or (down and not up):
            out[y, x] *= 1 - amount
        elif up or left:
            out[y, x] *= 1 + 0.45 * amount


def _candle_of(raster: Raster, out: Floats, shape: _Shape, job: Job) -> CandleShape | None:
    """Rub out the painted candle and say where to draw a clear one."""
    on, wax = shape.on, list(job.wax)
    hot = np.isin(shape.part, list(job.fire)) & on
    stick = np.isin(shape.part, wax) & on if wax else np.zeros(on.shape, bool)
    if not hot.any() or not stick.any():
        return None
    rows = np.flatnonzero(stick.any(1))
    tone = np.median([c for at, c in shape.colour.items() if stick[at]], axis=0)
    tone = tone * min(1.6, 205 / max(float(luma(tone)), 1))
    width = 2 if stick.sum(1).max() >= 3 else 1
    columns = np.isin(raster.ids, wax).sum(0)
    axis = (columns * (np.arange(len(columns)) + 0.5)).sum() / columns.sum() / raster.k
    bottom, tall = int(rows.max()), int(np.ptp(rows)) + 1
    candle = CandleShape(
        int(np.floor(axis)) if width == 1 else round(axis - 1),
        bottom - max(tall + 1, 4) + 1,
        bottom,
        4 if width == 1 else 5,
        width,
        (float(tone[0]), float(tone[1]), float(tone[2])),
    )
    rubbed = stick | hot
    for y, x in np.argwhere(rubbed):
        a = np.s_[max(0, y - 1) : y + 2, max(0, x - 4) : x + 5]
        free = ~on[a] & ~shape.old[a]
        if free.any():
            out[y, x] = np.median(out[a][free], axis=0)
    on &= ~rubbed
    return candle


def _clear_ink(raster: Raster, out: Floats, shape: _Shape, hidden: Mask, own: Ints) -> None:
    """The painter draws a candle wider than the 3D does: its dark outline must not stay as specks
    beside the slim one. Other small things nearby keep their own dark parts."""
    ours: Mask = nd.binary_dilation(shape.old | shape.on, np.ones((3, INK_REACH * 2 + 1)))
    small = np.isin(own, raster.role("prop", "candle", "flame", "glass"))
    source, light = out.copy(), luma(out)
    for y, x in np.argwhere(ours & ~shape.on & ~hidden & ~small):
        a = np.s_[max(0, y - 2) : y + 3, max(0, x - 7) : x + 8]
        free = ~(small | hidden)[a] & (own[a] == own[y, x])  # with some of the outline in it...
        tones = light[a][free]
        behind = np.median(
            source[a][free][tones >= np.median(tones)], axis=0
        )  # ...so its light half
        if light[y, x] < INK * luma(behind):
            out[y, x] = behind


def _inner_edge(out: Floats, shape: _Shape, job: Job, hidden: Mask, middle: float) -> None:
    """The outline of a small thing goes inside its shape, so that it does not grow."""
    on, amount = shape.on, job.amount
    hot = np.isin(shape.part, list(job.fire))
    right, below, left, above = (~shift(on, *v) & on for v in ((0, 1), (1, 0), (0, -1), (-1, 0)))
    strong = 0.6 if amount >= 0.9 else 0.66
    k = np.select(
        [right & left, right, below, left, above],
        [1.0, strong, strong + 0.1, 0.66 if job.symmetric else 0.84, 0.85],
        1.06,
    )
    out *= np.where(on & ~hot, 1 - (1 - k) * min(1, 0.35 + 0.65 * amount), 1)[..., None]
    beside = shift(on, 0, -1) | shift(on, -1, 0) | shift(on, 0, 1)
    ring = beside & ~on & ~hidden & (luma(out) < 1.15 * middle)
    out[ring] *= 1 - (0.42 * amount if amount < 0.9 else 0.12)


def _outline(out: Floats, shape: _Shape, job: Job, hidden: Mask, strength: float) -> None:
    """A dark pixel around it, stronger where it would melt into what is behind."""
    on = shape.on
    cold = on & ~np.isin(shape.part, list(job.fire))
    colours = [c for at, c in shape.colour.items() if cold[at]]
    ink = np.median(colours or [np.array([30.0, 20, 20])], axis=0)
    ring = np.zeros(on.shape, bool)
    for step in NEAR4:
        ring |= shift(cold, *step)
    for y, x in np.argwhere(ring & ~on & ~hidden):
        a = np.s_[max(0, y - 1) : y + 2, max(0, x - 1) : x + 2]
        if on[a].sum() < 2:
            continue
        mine, behind = float(luma(np.median(out[a][on[a]], axis=0))), float(luma(out[y, x]))
        alike = 1 - min(1, abs(mine - behind) / (0.75 * max(mine, behind, 20)))
        k = job.amount * min(1, 0.3 + 0.7 * alike) * strength
        out[y, x] = out[y, x] * (1 - k) + np.minimum(ink * 0.42, out[y, x]) * k

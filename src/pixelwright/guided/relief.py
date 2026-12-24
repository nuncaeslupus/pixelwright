"""Use what the 3D knows to make each thing readable: joints, contrast, form, contour, gloss.

Rules read roles, materials, groups and importance. Nothing is placed by hand and no rule knows
the name of a thing.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from itertools import pairwise
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import ndimage as nd

from pixelwright.guided import redraw as rd
from pixelwright.guided.raster import (
    GLOWING,
    NEAR4,
    Floats,
    Ints,
    Mask,
    Raster,
    luma,
    shift,
)
from pixelwright.guided.strokes import upright

GLOSS = {
    "green_glass": 1.2, "copper": 1.0, "brass": 0.9, "ceramic": 0.8, "clay": 0.8,
    "iron": 0.45, "polished_wood": 0.45,
}  # fmt: skip
SHINY = {"brass", "copper"}  # one or two pixels of these are a glint, not a crumb


@dataclass(frozen=True)
class PixelSettings:
    """Phase 4, `[guided.pixels]`. The defaults are the balance approved on the first scene."""

    contrast: float = 14.0  # lightness (0-255) that two touching things should differ by
    contrast_thin: float = 0.8  # that much more for thin things
    lighten: float = 15.0  # at most
    darken: float = 11.0
    form: float = 0.8  # light side and shadow side
    gloss: float = 0.9
    detail: float = 0.5  # bring out what the painting has inside small things
    dusk: float = 0.48  # walls and roof go dark with height, away from lamps
    contour: float = 0.45  # tone of the dark pixel behind an edge
    contour_mix: float = 0.3
    contour_below: float = 0.3  # only where the two sides differ by less than this
    line: float = 0.63  # no line darker than this beside what surrounds it
    joint: float = 0.66  # stone joints: tone where the painter's line is thin...
    joint_deep: float = 0.5  # ...and where it swells
    cushion: float = 0.75  # how much stones bulge
    wall_px: float = 667.0  # bare stones in a patch smaller than this are no wall
    fine: float = 0.7  # the painter's thin lines on small carpentry: tone where thin...
    fine_deep: float = 0.2  # ...and in deep gaps
    even: float = 0.6  # pull every zone towards the same contrast
    even_goal: float = 1.0
    rail: float = 0.65
    under_rail: float = 0.6  # tone of the slit between a rail and what it stands on
    post: float = 0.25
    ring: float = 1.15
    round_dark: float = 0.42


@dataclass
class Result:
    picture: Floats  # 0-255, without the small candles
    candles: list[rd.CandleShape]
    light: Floats  # what the lamps of the 3D give each pixel
    fire: Mask  # big flames, for the animation


class View:
    """Per pixel of the scene: which thing it shows, and that surface's place and direction."""

    def __init__(self, raster: Raster, owner: Ints, drawn: Ints) -> None:
        self.raster, self.drawn = raster, drawn
        self.own = np.where(drawn > 0, drawn, owner)
        cells = raster.cells
        mine = cells(raster.ids) == self.own[..., None]
        count = mine.sum(2)

        def pool(a: npt.NDArray[Any]) -> Floats:
            out: Floats = np.where(mine, cells(a), 0).sum(2) / np.maximum(count, 1)
            return out

        towards = raster.maps["normal"] / 127
        n = np.stack([pool(towards[..., c]) for c in range(3)], -1)
        self.normal = n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6)
        near = raster.inverse
        self.near = np.where(count > 0, pool(near), cells(near).mean(2))
        self.distance = 1 / np.maximum(self.near, 1e-3)
        cam, (h, w) = raster.maps.camera, raster.shape
        rows, columns = np.mgrid[:h, :w]
        self.place = np.stack(
            [
                cam.eye[0] + (columns + 0.5 - w / 2) / cam.focal_px * self.distance,
                cam.eye[1] + self.distance,
                cam.eye[2] - (rows + 0.5 - cam.horizon) / cam.focal_px * self.distance,
            ],
            -1,
        )
        things = raster.maps.things
        names: dict[str, int] = {}
        size = max(things, default=0) + 1
        code = np.zeros(size, np.int64)
        names[""] = 0
        for i, t in sorted(things.items()):
            code[i] = names.setdefault(t.group or f"#{i}", len(names))
        seen, group = np.unique(code[self.own], return_inverse=True)
        self.group: Ints = group.reshape(h, w)  # things that belong together share a number
        by_code = list(names)
        self.groups = [by_code[c] for c in seen]
        self.inside = np.zeros((h, w), bool)
        self.inside[1:-1, 1:-1] = True

    def role(self, *roles: str) -> Mask:
        return np.isin(self.own, self.raster.role(*roles))

    def made_of(self, *materials: str) -> Mask:
        return np.isin(self.own, self.raster.select(lambda t: t.material in materials))

    @cached_property
    def glow(self) -> Mask:
        """What gives light of its own, open sky included: it keeps its painted colours."""
        out: Mask = self.role(*GLOWING) | (self.own == 0)
        return out

    @cached_property
    def level(self) -> Mask:
        up: Mask = self.normal[..., 2] > 0.8
        return up

    @cached_property
    def ground(self) -> Mask:
        return self.level & (self.place[..., 2] < 0.25)

    @cached_property
    def pieces(self) -> Ints:
        """Connected pieces of each group, numbered from 1."""
        out = np.zeros(self.group.shape, np.int64)
        total = 0
        for g in range(len(self.groups)):
            labels, n = nd.label(self.group == g)
            out += np.where(labels > 0, labels + total, 0)
            total += n
        return out

    @cached_property
    def lamps(self) -> tuple[Floats, Floats, Floats]:
        """Light on every pixel, highlights, and the colour of that light."""
        light, shine = np.zeros(self.own.shape), np.zeros(self.own.shape)
        tint = np.zeros((*self.own.shape, 3))
        eye = np.array(self.raster.maps.camera.eye) - self.place
        eye /= np.linalg.norm(eye, axis=-1, keepdims=True)
        for lamp in self.raster.maps.lights:
            if lamp.kind != "point" or lamp.position is None:
                continue
            to = np.array(lamp.position) - self.place
            d = np.linalg.norm(to, axis=-1)
            to /= np.maximum(d, 1e-3)[..., None]
            strength = lamp.power / (d**2 + 0.15)
            facing = np.clip((self.normal * to).sum(-1), 0, 1) * strength
            half = to + eye
            half /= np.maximum(np.linalg.norm(half, axis=-1, keepdims=True), 1e-6)
            shine += np.clip((self.normal * half).sum(-1), 0, 1) ** 18 * np.minimum(strength, 40)
            light += facing
            tint += facing[..., None] * [int(lamp.colour[c : c + 2], 16) for c in (0, 2, 4)]
        return light, shine, tint / np.maximum(light, 1e-6)[..., None]


def relief(raster: Raster, out: Floats, owner: Ints, drawn: Ints, g: PixelSettings) -> Result:
    view = View(raster, owner, drawn)
    fill, cover = _ink(raster)
    joints, sharp = _painted_lines(view, out, fill, cover, g)
    before = out.copy()
    _contrast(view, out, g)
    _form(view, out, g)
    out = _contour(view, out, before, g)
    _detail(view, out, g)
    _gloss(view, out, g)
    _dusk(view, out, g)
    _crumbs(view, out)
    _soften_lines(view, out, ~sharp, g)
    skip = view.glow | ~view.inside | view.made_of("iron")
    out = rd.even(out, skip, joints, goal=g.even_goal, strength=g.even)
    candles = _single_things(view, out, fill, g)
    big_fire = view.role("flame") & ~np.isin(view.own, _in_candles(raster))
    return Result(np.clip(out, 0, 255), candles, view.lamps[0], big_fire)


# --- the painter's lines ----------------------------------------------------------------


def _ink(raster: Raster) -> tuple[Floats, Floats]:
    """Per pixel: its colour without the painter's dark lines, and how much of it they cover."""
    (h, w), half = raster.shape, raster.k // 2
    small = raster.light.reshape(h * 2, half, w * 2, half).mean((1, 3))
    around = nd.percentile_filter(small, 65, 13)
    around = np.repeat(np.repeat(around, half, 0), half, 1)
    clear = raster.light >= 0.58 * around
    colour = np.where(raster.cells(clear)[..., None], raster.cells(raster.paint), 0).sum(2)
    weight = raster.cells(clear).sum(2).astype(float)
    blur_c = nd.uniform_filter(colour, (3, 3, 1))
    blur = blur_c / np.maximum(nd.uniform_filter(weight, 3), 1e-3)[..., None]
    enough = np.clip(weight / (raster.k**2 / 3), 0, 1)[..., None]
    own = colour / np.maximum(weight, 1)[..., None]
    return enough * own + (1 - enough) * blur, 1 - weight / raster.k**2


def _ridge(cover: Floats) -> Mask:
    """The centre, one pixel wide, of every dark line."""
    out = np.zeros(cover.shape, bool)
    for dy, dx in ((0, 1), (1, 0)):
        a, b = shift(cover, dy, dx), shift(cover, -dy, -dx)
        far = np.minimum(shift(cover, 2 * dy, 2 * dx), shift(cover, -2 * dy, -2 * dx))
        peak = (cover > 0.2) & (cover >= a) & (cover > b)
        out |= peak & (cover - far > 0.15) & (cover - np.minimum(a, b) > 0.12)
    return out


def _painted_lines(
    view: View, out: Floats, fill: Floats, cover: Floats, g: PixelSettings
) -> tuple[Mask, Mask]:
    """Stone joints and the thin lines of small carpentry. Returns the joints and where."""
    raster = view.raster
    masonry = view.role("stone", "joint") & ~view.ground
    carpentry = view.role("joinery", "step")
    sharp = masonry | carpentry
    free = (view.drawn == 0) & ~view.glow
    ridge, deep = _ridge(cover), np.clip((cover - 0.2) / 0.55, 0, 1)
    tone = np.where(ridge, g.fine + (g.fine_deep - g.fine) * deep**2, 1 - 0.25 * cover)
    tone = np.maximum(tone, np.where(view.made_of("beam"), 0.55, 0))
    cool = np.where(ridge[..., None], [0.96, 0.97, 1.06], 1)
    lined = fill * tone[..., None] * cool
    out[sharp & free] = lined[sharp & free]
    joints, picture = rd.walls(
        raster, out, raster.role("stone"), raster.role("joint"), fill, cover,
        smallest=g.wall_px, bulge=g.cushion, grey=g.joint, black=g.joint_deep,
    )  # fmt: skip
    out[masonry & free] = picture[masonry & free]
    return joints & masonry & free, sharp


# --- tone -------------------------------------------------------------------------------


def _contrast(view: View, out: Floats, g: PixelSettings) -> None:
    """Things that touch and share a tone are pushed apart; the smaller one moves more."""
    group, n = view.group, len(view.groups)
    index = np.arange(n)
    light = luma(out)
    tone = np.asarray(nd.median(light, group, index))
    size = np.bincount(group.ravel(), minlength=n)
    low = np.asarray(nd.mean(view.place[..., 2] < 0.25, group, index)) > 0.85
    still = (np.asarray(nd.mean(view.glow, group, index)) > 0.3) | low
    pairs: dict[tuple[int, int], int] = {}
    for step in ((0, 1), (1, 0)):
        other = shift(group, *step)
        edge = (group != other) & view.inside
        for s, t in zip(group[edge].tolist(), other[edge].tolist(), strict=True):
            pair = (min(s, t), max(s, t))
            pairs[pair] = pairs.get(pair, 0) + 1
    rim = np.zeros(group.shape, bool)
    for step in NEAR4:
        rim |= shift(group, *step) != group
    thin = np.clip((np.asarray(nd.mean(rim, group, index)) - 0.45) / 0.4, 0, 1)
    near = np.asarray(nd.median(view.near, group, index))
    colourful = np.ptp(out, axis=-1) / np.maximum(out.max(-1), 20)
    vivid = np.asarray(nd.mean(colourful, group, index)) > 0.5
    weight = np.where(still | (size > 1500), 0, 1 / np.sqrt(size + 4))
    cap = np.where(size > 350, 0.45, 1)
    lowest, highest = np.where(vivid, 0, -g.darken * cap), g.lighten * cap
    move = np.zeros(n)
    big = [(s, t, c) for (s, t), c in pairs.items() if c >= 4 and min(size[s], size[t]) >= 8]
    for _ in range(60):
        push, total = np.zeros(n), np.zeros(n) + 1e-6
        for s, t, c in big:
            z = tone[s] + move[s] - tone[t] - move[t]
            want = g.contrast * (1 + g.contrast_thin * max(thin[s], thin[t]))
            gap = want * min(1, (tone[s] + tone[t]) / 120 + 0.3) - abs(z)
            both = weight[s] + weight[t]
            if gap <= 0 or both == 0:
                continue
            if abs(tone[s] - tone[t]) < 6:  # alike: the nearer one becomes the lighter one
                sign = 1 if near[s] > near[t] else -1
            else:
                sign = 1 if z >= 0 else -1
            f = c / np.sqrt(min(size[s], size[t]))
            push[s] += sign * gap * weight[s] / both * f
            push[t] -= sign * gap * weight[t] / both * f
            total[s] += f
            total[t] += f
        move = np.clip(move + 0.4 * push / total, lowest, highest)
    _alike_together(view, tone, move, size, weight, pairs)
    ratio = np.clip((tone + move) / np.maximum(tone, 8), 0.65, 1.22)
    out *= np.where(view.glow, 1, ratio[group])[..., None]


def _alike_together(
    view: View, tone: Floats, move: Floats, size: Ints, weight: Floats,
    pairs: dict[tuple[int, int], int],
) -> None:  # fmt: skip
    """`seat.1`, `seat.2`...: things of one family change together, unless they touch."""
    material = {
        t.group: t.material for _, t in sorted(view.raster.maps.things.items(), reverse=True)
    }
    families: dict[tuple[str, str], list[int]] = {}
    for n, name in enumerate(view.groups):
        if "." in name:
            families.setdefault((name.split(".")[0], material.get(name, "")), []).append(n)
    for family in families.values():
        members = [
            t for t in family
            if size[t] > 40 and weight[t] > 0
            and not any((min(t, u), max(t, u)) in pairs for u in family if u != t)
        ]  # fmt: skip
        if 1 < len(members) < 30:
            moves = move[members]
            same = np.ptp(tone[members]) < 14
            move[members] = moves[np.abs(moves).argmax()] if same else np.median(moves)


def _form(view: View, out: Floats, g: PixelSettings) -> None:
    """Lit side and shadow side, relative to the thing's own mean: the painted light stays."""
    group, (h, w) = view.group, view.group.shape
    light = np.log(view.lamps[0] + 0.4)
    mean = np.asarray(nd.mean(light, group, np.arange(len(view.groups))))
    turned = np.clip(light - mean[group], -0.6, 0.9)
    down = np.zeros((h, w))  # 0.5 at the top of a thing, -0.5 at its bottom
    for x in range(w):
        cuts = [0, *(np.flatnonzero(np.diff(group[:, x])) + 1).tolist(), h]
        for a, b in pairwise(cuts):
            if 3 <= b - a <= 24:
                down[a:b, x] = 0.5 - (np.arange(b - a) + 0.5) / (b - a)
    on_ground = view.place[..., 2] < np.where(view.level, 0.25, 0.06)
    rails = (view.drawn > 0) & ~view.made_of("iron")  # they keep the light they were painted with
    amount = np.where(on_ground, 0, np.where(rails, 0.25, 1)) * g.form
    boards = view.role("board") & view.made_of("floor_wood") & view.level & (view.distance < 6)
    flat = view.role("wall", "joint", "stone", "paving") | view.glow | boards | ~view.inside
    out *= np.where(flat, 1, 1 + amount * (0.13 * turned + 0.26 * down))[..., None]


def _contour(view: View, out: Floats, before: Floats, g: PixelSettings) -> Floats:
    """The pixel behind an edge is a clean dark line or clean background, never half of each."""
    group, near, free = view.group, view.near, (view.drawn == 0) & ~view.glow
    light = luma(out)

    def hides(dy: int, dx: int) -> Mask:  # the neighbour is another thing, and nearer
        other: Mask = (shift(group, dy, dx) != group) & (shift(near, dy, dx) > near * 1.012)
        return other

    behind, front = np.zeros(group.shape, bool), np.full(group.shape, -1)
    for step in NEAR4:
        edge = hides(*step) & ~shift(view.glow, *step) & view.inside
        behind |= edge
        front[edge] = shift(group, *step)[edge]
    flat = view.level | view.role("paving")  # contact shadows stay as painted
    index = np.arange(len(view.groups))
    low = np.asarray(nd.mean(view.place[..., 2] < 0.2, group, index)) > 0.9
    pieces = view.pieces
    area = np.bincount(pieces.ravel())
    rim, covered = np.zeros(len(area)), np.zeros(len(area))
    for step in NEAR4:
        np.add.at(rim, pieces, shift(group, *step) != group)
        np.add.at(covered, pieces, hides(*step))
    scrap = (area <= 9) & (covered >= 0.7 * np.maximum(rim, 1))  # it peeps through nearer things
    slit = (hides(-1, 0) & hides(1, 0)) | (hides(0, -1) & hides(0, 1))
    slot = (scrap[pieces] | slit) & view.inside & free
    new, inked = out.copy(), np.zeros(group.shape, bool)
    for y, x in np.argwhere((behind | slot) & free & (~flat | slot)):
        small = np.s_[max(0, y - 2) : y + 3, max(0, x - 2) : x + 3]
        if slot[y, x]:  # one pixel wide: one dark line
            around = (group[small] != group[y, x]) & ~slot[small]
            if around.sum() >= 3:
                new[y, x] = np.median(out[small][around], axis=0) * g.contour
            continue
        if view.drawn[max(0, y - 1) : y + 2, max(0, x - 1) : x + 2].any():
            continue  # beside a rail: clear enough without an outline
        nearer = group[small] == front[y, x]
        if low[front[y, x]] or nearer.sum() < 2:  # a step in the floor is not an outline
            continue
        wide = np.s_[max(0, y - 3) : y + 4, max(0, x - 3) : x + 4]
        mine = (group[wide] == group[y, x]) & ~behind[wide]
        ahead = np.median(out[small][nearer], axis=0)
        la, here = float(luma(ahead)), float(light[y, x])
        if mine.sum() < 4:
            if abs(la - here) < g.contour_below * max(la, here):
                new[y, x] *= 0.75
            continue
        back = np.median(out[wide][mine], axis=0)
        lb = float(luma(back))
        if abs(la - lb) / max(la, lb, 12) < g.contour_below:
            inked[y, x] = True
            new[y, x] = np.minimum(out[y, x], (ahead + back) / 2 * g.contour)
        elif here < lb * 0.94:
            new[y, x] = back * 0.94
    bits, _ = nd.label(inked, np.ones((3, 3)))
    speck = (np.bincount(bits.ravel())[bits] <= 3) & inked & ~slot
    new[speck] = before[speck]
    result: Floats = np.where(slot[..., None], new, out + (new - out) * g.contour_mix)
    return result


def _detail(view: View, out: Floats, g: PixelSettings) -> None:
    light = luma(out)
    for n in range(len(view.groups)):
        m = (view.group == n) & ~view.glow & (view.drawn == 0) & view.inside
        if not 25 <= m.sum() <= 700:
            continue
        ys, xs = np.nonzero(m)
        box = np.s_[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
        inside, tone = m[box].astype(float), light[box]
        mean = nd.uniform_filter(tone * inside, 5)
        mean /= np.maximum(nd.uniform_filter(inside, 5), 1e-3)
        gain = np.clip(1 + g.detail * (tone - mean) / np.maximum(tone, 20), 0.7, 1.3)
        out[box] *= np.where(inside > 0, gain, 1)[..., None]


def _gloss(view: View, out: Floats, g: PixelSettings) -> None:
    """Pottery, glass and metal shine where a lamp would really shine on them."""
    _, shine, tint = view.lamps
    material = np.zeros(max(view.raster.maps.things, default=0) + 1)
    for i, t in view.raster.maps.things.items():
        material[i] = GLOSS.get(t.material, 0)
    gloss = material[view.own]
    for n in range(len(view.groups)):
        whole = view.group == n
        m = whole & ~view.glow
        area = int(m.sum())
        if not 7 <= area <= 900 or gloss[m].max() == 0:
            continue
        spot = shine[m] * gloss[m] * np.where(nd.binary_erosion(whole)[m], 1, 0.3)
        if spot.max() < 0.25:
            continue
        ys, xs = np.nonzero(m)
        amount = 0.55 * g.gloss * min(1, gloss[m].max())
        for rank, j in enumerate(np.argsort(-spot)[: max(1, min(4, round(area / 28)))]):
            y, x, a = ys[j], xs[j], amount * (1 if rank == 0 else 0.6)
            out[y, x] = out[y, x] * (1 - a) + (tint[y, x] * 0.5 + 127) * a


def _dusk(view: View, out: Floats, g: PixelSettings) -> None:
    """Lamps are low: walls and roof go darker and a little cooler with height."""
    lit = nd.gaussian_filter(np.clip(view.lamps[0] / 12, 0, 1), 5)
    height = np.clip((view.place[..., 2] - 2.3) / 1.6, 0, 1)
    dark = g.dusk * height * (1 - 0.45 * lit) * ~view.glow
    out *= 1 - dark[..., None] * np.array([1.0, 0.95, 0.78])


def _crumbs(view: View, out: Floats) -> None:
    """One or two pixels of something nobody can recognise take the colour around them."""
    free = view.drawn == 0
    small = np.bincount(view.pieces.ravel())[view.pieces] <= 2
    crumb = small & ~view.glow & ~view.made_of(*SHINY) & free & view.inside
    for y, x in np.argwhere(crumb):
        a = np.s_[y - 1 : y + 2, x - 1 : x + 2]
        m = ~crumb[a] & free[a]
        if m.sum() >= 2:
            groups = view.group[a][m]
            out[y, x] = np.median(out[a][m][groups == np.bincount(groups).argmax()], axis=0)


def _soften_lines(view: View, out: Floats, where: Mask, g: PixelSettings) -> None:
    """No line darker, beside what surrounds it, than the joints of a painted stone floor."""
    light = luma(out)
    around = nd.percentile_filter(light, 60, 7)
    limit = around * g.line
    thin = nd.grey_closing(light, 3) - light > 0.12 * around
    change = (light < limit) & thin & where & ~view.glow & view.inside & ~view.made_of("iron")
    lift = np.where(change, (limit * 0.75 + light * 0.25) / np.maximum(light, 4), 1)
    out *= np.minimum(lift, 2.2)[..., None]


# --- things one by one ------------------------------------------------------------------


def _in_candles(raster: Raster) -> list[int]:
    groups = {raster.maps.things[i].group for i in raster.role("candle")} - {""}
    return raster.select(lambda t: t.group in groups)


def _single_things(view: View, out: Floats, fill: Floats, g: PixelSettings) -> list[rd.CandleShape]:
    """Rails, shelves, and every thing whose importance is above 0, far to near."""
    raster, own = view.raster, view.own
    things = raster.maps.things
    rails = {i: upright(things[i]) for i in raster.role("rail")}
    rd.shade_rails(out, view.drawn, rails, g.rail)
    wide_tone = nd.gaussian_filter(luma(out), 2)
    before = np.clip(wide_tone / np.maximum(nd.gaussian_filter(luma(fill), 2), 4), 0.5, 1.1)
    for i in raster.role("slab"):
        m = own == i
        if m.any():
            rd.slab(out, m)
    _under_rails(view, out, [i for i, steep in rails.items() if not steep], g)
    members: dict[str, list[int]] = {}
    for i, t in things.items():
        if t.importance > 0:
            members.setdefault(t.group or f"#{i}", []).append(i)
    jobs: list[tuple[bool, float, int, rd.Job]] = []
    for ids in members.values():
        shown = np.isin(own, ids)
        big_enough = np.isin(raster.ids, ids).sum() >= 4 * raster.k**2
        if not big_enough or not shown.any():
            continue
        parts = [things[i] for i in ids]
        candle = any(t.role == "candle" for t in parts)
        job = rd.Job(
            ids,
            max(t.importance for t in parts),
            framed=any(t.role in ("frame", "joinery") for t in parts),
            symmetric=any(t.round and t.axis is None for t in parts),
            fire=[t.id for t in parts if candle and t.role in ("flame", "glass")],
            wax=[t.id for t in parts if t.role == "candle"],
            iron=[t.id for t in parts if t.material == "iron"],
        )
        jobs.append((not job.framed, float(-np.median(view.distance[shown])), len(jobs), job))
    candles = []
    for *_, job in sorted(jobs, key=lambda j: j[:3]):  # furniture first, then what stands on it
        hidden = view.near > np.median(view.near[np.isin(own, list(job.ids))]) * 1.02
        shape = rd.redraw(
            raster, out, job, before, hidden, own,
            post=g.post, ring=g.ring, round_dark=g.round_dark,
        )  # fmt: skip
        if shape is not None:
            candles.append(shape)
    return candles


def _under_rails(view: View, out: Floats, rails: list[int], g: PixelSettings) -> None:
    """The slit between a rail and what it stands on is one shadow, not a row of crumbs."""
    rail, base = np.isin(view.own, rails), view.role("joinery")
    h = rail.shape[0]
    gaps = []
    for y, x in np.argwhere(rail & ~shift(rail, 1, 0)):
        for down in range(1, 6):
            if y + down < h and base[y + down, x]:
                gaps.append((y, x, down))
                break
    if not gaps:
        return
    deep = int(np.median([down for _, _, down in gaps]))
    shadow = np.zeros(rail.shape, bool)
    for y, x, down in gaps:  # as wide all along as it is on average
        shadow[y + 1 : y + deep, x] = True
        if down > deep:
            out[y + deep : y + down, x] = out[y + down, x]
    if shadow.any():
        out[shadow] = np.median(out[rail], axis=0) * g.under_rail

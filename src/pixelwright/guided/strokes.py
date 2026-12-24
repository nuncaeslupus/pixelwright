"""Thin things (rails, legs, ropes) are drawn from their axis in the 3D, not sampled.

At this size a painted rail changes width at every step. Here it keeps one whole width and
regular steps, and every pixel takes its colour from the same spot of the painted part.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage as nd

from pixelwright.guided.maps import Thing
from pixelwright.guided.raster import Floats, Ints, Mask, Raster, luma

WIDEST = 3.6  # px: wider things are well enough as painted
SLOPES = [1.0, *(1 / k for k in range(2, 13)), 2 / 3]  # steps that repeat evenly
LEAN = 0.8  # px: less than this from end to end counts as upright or level


@dataclass(frozen=True)
class Stroke:
    thing: Thing
    a: Floats  # column, row of each end
    b: Floats
    width: float
    length: float
    near: float  # 1 / distance

    @property
    def steep(self) -> bool:
        d = np.abs(self.b - self.a)
        return bool(d[1] >= d[0] - 1e-6)


def upright(thing: Thing) -> bool:
    """A post or a baluster, not a rail that climbs."""
    if thing.axis is None:
        return False
    along = np.subtract(*thing.axis)
    return bool(abs(along[2]) > 0.9 * np.linalg.norm(along))


def find_strokes(raster: Raster) -> list[Stroke]:
    """Thin things to redraw, far to near."""
    seen = set(np.unique(raster.ids).tolist())
    found = []
    for i in raster.role("thin", "rail"):
        thing = raster.maps.things[i]
        if i not in seen or thing.axis is None or thing.width is None:
            continue
        stroke = _stroke(raster, thing)
        if stroke is not None and _worth_it(stroke):
            found.append(stroke)
    return sorted(found, key=lambda s: s.near)


def _stroke(raster: Raster, thing: Thing) -> Stroke | None:
    assert thing.axis is not None and thing.width is not None
    a, b = (np.array(p) for p in thing.axis)
    eye = raster.maps.camera.eye[1]
    near, far = sorted((a[1] - eye, b[1] - eye))
    if near < 3 or far / near > 1.35:  # it runs towards the camera: a surface, not a line
        return None
    pa, pb = raster.project(a), raster.project(b)
    length = float(np.hypot(*(pb - pa)))
    if length < 4:
        return None
    side = np.array([pa[1] - pb[1], pb[0] - pa[0]]) / length
    width = max(2 * _half_width(raster, thing, p, side) for p in (a, b))
    if width > WIDEST or length < 2 * width:
        return None
    return Stroke(thing, pa, pb, width, length, float(2 / (near + far)))


def _half_width(raster: Raster, thing: Thing, at: Floats, side: Floats) -> float:
    assert thing.axis is not None and thing.width is not None
    if thing.round:
        camera = raster.maps.camera
        return float(thing.width[0] / 2 * camera.focal_px / (at[1] - camera.eye[1]))
    along = np.subtract(thing.axis[1], thing.axis[0])
    along = along / np.linalg.norm(along)
    up = np.array([0.0, 0, 1]) if abs(along[2]) < 0.95 else np.array([0.0, 1, 0])
    across = np.cross(up, along)
    across /= np.linalg.norm(across)
    y, z = across * thing.width[0] / 2, np.cross(along, across) * thing.width[1] / 2
    middle = raster.project(at)
    corners = [raster.project(at + s * y + t * z) - middle for s in (-1, 1) for t in (-1, 1)]
    return float(max(abs(c @ side) for c in corners))


def _worth_it(s: Stroke) -> bool:
    lean = min(np.abs(s.b - s.a))
    if s.thing.role == "rail" and upright(
        s.thing
    ):  # balusters bulge: at this size they must be straight
        return s.length > 5 and lean < LEAN
    if s.length < 6.5 * s.width:  # short and stout: the painting is good enough
        return False
    # a short leaning leg has too few steps to be regular
    return lean < LEAN or s.length > 26 or s.thing.round


def _regular(slope: float, length: float) -> float:
    """The nearest slope with equal steps, if the end moves by a pixel or so at most."""
    if abs(slope) * length < 1.3:
        return 0.0
    for t in SLOPES:
        if abs(abs(slope) - t) * length / 2 < 1.1:
            return float(np.copysign(t, slope))
    return slope


def draw_strokes(raster: Raster, strokes: list[Stroke], out: Floats) -> Ints:
    """Draw them on `out`; returns the thing drawn on each pixel, 0 for none."""
    drawn = np.zeros(raster.shape, np.int64)
    thin = np.isin(raster.ids, [s.thing.id for s in strokes])
    for stroke in strokes:
        _draw(raster, stroke, thin, out, drawn)
    return drawn


def _draw(raster: Raster, s: Stroke, thin: Mask, out: Floats, drawn: Ints) -> None:
    k, i = raster.k, s.thing.id
    iron = s.thing.round and s.thing.material == "iron"
    rope = s.thing.material == "rope"
    # work along u, the axis it advances most on; v is the other one
    axis = 1 if s.steep else 0
    ids, inverse, paint = raster.ids, raster.inverse, raster.paint
    if s.steep:
        ids, inverse, thin, paint = ids.T, inverse.T, thin.T, paint.transpose(1, 0, 2)
    v_size, u_size = ids.shape[0] // k, ids.shape[1] // k
    u0, u1 = sorted((s.a[axis], s.b[axis]))
    d = s.b - s.a
    slope = d[1 - axis] / (d[axis] or 1e-6)
    u_mid, v_mid = (u0 + u1) / 2, (s.a + s.b)[1 - axis] / 2
    even = _regular(slope, u1 - u0)
    width = s.width * np.hypot(1, slope)
    n = max(1, int(np.floor(width + 0.3)))
    todo = []
    for u in range(max(0, round(u0)), min(u_size, round(u1) + (u1 - u0 < 1))):
        ahead = u + 0.5 - u_mid
        centre = v_mid + slope * ahead
        first = int(np.floor(v_mid + even * ahead - n / 2 + 0.5))
        columns = slice(u * k, (u + 1) * k)
        top = max(0, int((centre - width / 2) * k))
        strip = ids[top : max(1, int(np.ceil((centre + width / 2) * k))), columns]
        if strip.size == 0 or (strip == i).mean() < 0.3:  # hidden here
            continue
        for j in range(n):
            v = first + j
            if not 0 <= v < v_size:
                continue
            cell = np.s_[v * k : (v + 1) * k, columns]
            before = (ids[cell] != i) & (inverse[cell] > s.near * 1.03) & ~thin[cell]
            if before.mean() > 0.5:  # something stands in front
                continue
            band = (centre - width / 2 + width * j / n, centre - width / 2 + width * (j + 1) / n)
            grow = 5 if iron or rope else 2
            if rope:  # a painter moves a rope by a pixel: look beside it
                band = band[0] - 0.7, band[1] + 0.7
            low, high = max(0, round(band[0] * k)), max(1, round(band[1] * k))
            a = np.s_[low:high, max(0, u * k - grow) : (u + 1) * k + grow]
            colours = paint[a].reshape(-1, 3) if rope else paint[a][ids[a] == i]
            if len(colours) < 6:
                continue
            tone = luma(colours)
            if iron:
                colours = colours[tone <= np.quantile(tone, 0.5)]
            if rope:  # its lit strands, not the ink around them
                colours = colours[tone >= np.quantile(tone, 0.8)]
            todo.append((u, v, np.median(colours, axis=0)))
    columns_ = np.zeros(u_size + 1, bool)
    columns_[[u for u, _, _ in todo]] = True
    runs, _ = nd.label(columns_)
    long_enough = np.bincount(runs)[runs] >= 4
    for u, v, colour in todo:
        if long_enough[u]:
            at = (u, v) if s.steep else (v, u)
            out[at] = colour
            drawn[at] = i

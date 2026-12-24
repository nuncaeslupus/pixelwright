"""Pixel plan: the 3D scene decides what every pixel is, the painting gives colour and texture.

0. Whatever is wider than ~4 px stays as painted; only thin parts are redrawn.
1. Elements: each pixel of the 320x180 image belongs to ONE object, the one that covers it most.
2. Strokes: legs, rails, bars and beams are drawn from their true 3D axis, with a whole, constant
   width and regular steps, never sampled from the painting.
3. Colour: each pixel only takes painted colour from its own object. Along a stroke each band
   (light side, core, dark side) keeps one tone, which only follows the slow change of the light.
4. Edges: a stroke too close in tone to
   what is behind it gets a dark pixel beside it.
plan.py painting base320 masks_dir out320 [plan_view]"""
import json, sys, numpy as np, OpenEXR
from collections import defaultdict
from PIL import Image
from scipy import ndimage as nd
WIDE = 3.6                                                          # wider than this the painting is good enough: left alone
K, W, H, F, HY, EYE = 6, 320, 180, 230, 80, 1.6                     # samples per pixel, canvas, focal, horizon row, eye
FLATWORK = {"floorboard", "gallery", "ceiling", "tabletop", "panel", "door", "counter", "shelf", "hoop", "log", "torch", "wheel", "blade", "guard", "log"}
SAME = {"stone", "flagstone", "voussoir", "floorboard", "ceiling", "gallery", "panel", "door", "stave", "book", "leaf", "herb", "flame", "tabletop", "counter", "hoop", "lid", "mortar", "tread", "riser", "log"}
LUM = np.array([.3, .59, .11])
def red(p): return next(v.pixels for k, v in OpenEXR.File(p, separate_channels=True).channels().items() if k.endswith("R"))
src, basep, D, dst = sys.argv[1:5]
paint = np.asarray(Image.open(src).convert("RGB").resize((W * K, H * K), Image.LANCZOS), float)
base = np.asarray(Image.open(basep).convert("RGB"), float)
ids = np.rint(red(D + "/ids.exr")).astype(int); inv = red(D + "/depth.exr")
names = {int(k): v for k, v in json.load(open(D + "/ids.json")).items()}; P = json.load(open(D + "/parts.json"))
kind = {i: n.split(".")[0] for i, n in names.items()}
def proj(p): p = np.asarray(p, float); return np.array([W / 2 + F * p[0] / p[1], HY - F * (p[2] - EYE) / p[1]])

# ---------------------------------------------------------------- strokes, from the true axis
class Stroke: pass
strokes = []
for i, n in names.items():
    q = P.get(n)
    if not q or kind[i] in FLATWORK or not (ids == i).any(): continue
    a, b = np.array(q["a"]), np.array(q["b"])
    if min(a[1], b[1]) < 3 or max(a[1], b[1]) / min(a[1], b[1]) > 1.35: continue            # runs towards the camera: a surface, not a line
    A, B = proj(a), proj(b); d = B - A; L = np.hypot(*d)
    if L < 4: continue
    nrm = np.array([-d[1], d[0]]) / L
    def half(c):
        if "r" in q: return q["r"] * F / c[1]
        return max(abs((proj(c + s * np.array(q["y"]) + t * np.array(q["z"])) - proj(c)) @ nrm) for s in (-1, 1) for t in (-1, 1))
    w0, w1 = 2 * half(a), 2 * half(b)
    if max(w0, w1) > WIDE or L < 2 * max(w0, w1): continue
    s = Stroke(); s.i, s.A, s.B, s.w0, s.w1, s.nrm, s.near, s.L = i, A, B, w0, w1, nrm, 2 / (a[1] + b[1]), L
    s.steep = abs(d[1]) >= abs(d[0]); strokes.append(s)
def keep(s):                                                         # what to redraw
    d = np.abs(s.B - s.A); lean = min(d)
    if kind[s.i] == "baluster": return s.L > 5 and lean < .8          # turned bars bulge: at this size they must be straight
    if s.L < 6.5 * max(s.w0, s.w1): return False                     # short and stout: the painting is good enough
    if kind[s.i] == "bench": return False                            # a board with grain, not a line
    return lean < .8 or s.L > 26 or kind[s.i] in ("rod", "chain")    # a short leaning leg has too few steps to be regular: leave it as painted
strokes = [s for s in strokes if keep(s)]
strokes.sort(key=lambda s: s.near)
is_stroke = np.isin(ids, [s.i for s in strokes]); ringed = np.zeros_like(is_stroke)       # --: the painted wheel is better than a drawn ring
gone = nd.binary_dilation(is_stroke | ringed, iterations=4)               # the painted outline sits just outside the part

# ---------------------------------------------------------------- one owner per pixel
solid = ids.copy(); solid[is_stroke | ringed] = 0
iy, ix = nd.distance_transform_edt(solid == 0, return_distances=False, return_indices=True); filled = solid[iy, ix]
cells = filled.reshape(H, K, W, K).transpose(0, 2, 1, 3).reshape(H, W, K * K)
owner = np.zeros((H, W), int); pure = np.zeros((H, W), bool)
for y in range(H):
    for x in range(W):
        v, c = np.unique(cells[y, x], return_counts=True); k = c.argmax(); owner[y, x] = v[k]; pure[y, x] = c[k] >= .93 * K * K
touched = gone.reshape(H, K, W, K).mean((1, 3)) > .05
lum = paint @ LUM
def pick(o, y, x, avoid):
    for g in (0, 3, 6, 12, 24):
        a = np.s_[max(0, y * K - g):(y + 1) * K + g, max(0, x * K - g):(x + 1) * K + g]
        ok = (ids[a] == o) & ~(gone[a] if avoid else False)
        if ok.sum() >= 14:
            c, l = paint[a][ok], lum[a][ok]; return np.median(c[l >= np.quantile(l, .3)], axis=0)      # its fill, not the ink line
    return None
out = base.copy(); label = np.array([[kind.get(o, "") for o in r] for r in owner])
for y in range(H):
    for x in range(W):
        if not touched[y, x]: continue
        o = owner[y, x]
        if not touched[y, x] and label[y, x] in SAME:                # a joint between stones or boards: the painting's line is good
            near = {label[yy, xx] for yy in range(max(0, y - 1), min(H, y + 2)) for xx in range(max(0, x - 1), min(W, x + 2))}
            if len(near) == 1: continue
        c = pick(o, y, x, True)
        if c is not None: out[y, x] = c
z = np.array([[np.median(inv[y * K:(y + 1) * K, x * K:(x + 1) * K]) for x in range(W)] for y in range(H)])

# ---------------------------------------------------------------- draw the strokes, far to near
def tidy(slope, length):
    """Nearest slope with equal steps (1:1, 1:2, 1:3...), if the end moves by under a pixel or so."""
    if abs(slope) * length < 1.3: return 0.0
    for t in [1.0] + [1 / k for k in range(2, 13)] + [2 / 3]:
        if abs(abs(slope) - t) * length / 2 < 1.1: return float(np.copysign(t, slope))
    return slope
MATS = json.load(open(D + "/what.json"))["material"] if __import__("os").path.exists(D + "/what.json") else {}
drawn = np.zeros((H, W), int); view = np.zeros((H, W, 3), float)
def draw_stroke(s):
    """Unbend the painted part onto regular pixel steps: shape from the 3D, every pixel's colour from the same spot of the painting."""
    ax = 1 if s.steep else 0; u0, u1 = sorted((s.A[ax], s.B[ax])); dv = (s.B - s.A)[1 - ax] / ((s.B - s.A)[ax] or 1e-6)
    um = (u0 + u1) / 2; vm = (s.A + s.B)[1 - ax] / 2; slope = tidy(dv, u1 - u0); w = max(s.w0, s.w1) * np.hypot(1, dv); n = whole(w)
    metal = kind[s.i] in ("rod", "chain") and MATS.get(names[s.i], "iron") == "iron"; rope = kind[s.i] == "rope"; todo = []
    I = ids if not s.steep else ids.T; Z = inv if not s.steep else inv.T; PT = paint if not s.steep else paint.transpose(1, 0, 2)      # now [v, u]
    ks = is_stroke if not s.steep else is_stroke.T
    for u in range(max(0, round(u0)), min((W, H)[ax], round(u1) + (u1 - u0 < 1))):
        c = vm + dv * (u + .5 - um); st = int(np.floor(vm + slope * (u + .5 - um) - n / 2 + .5)); cols = np.s_[u * K:(u + 1) * K]
        strip = np.s_[max(0, int((c - w / 2) * K)):max(1, int(np.ceil((c + w / 2) * K))), cols]
        if I[strip].size == 0 or (I[strip] == s.i).mean() < .3: continue                                     # hidden here
        for j in range(n):
            y = st + j
            if not 0 <= y < (H, W)[ax]: continue
            cell = np.s_[y * K:(y + 1) * K, cols]
            if ((I[cell] != s.i) & (Z[cell] > s.near * 1.03) & ~ks[cell]).mean() > .5: continue               # something stands in front
            a0, a1 = c - w / 2 + w * j / n, c - w / 2 + w * (j + 1) / n; g = 5 if metal or rope else 2           # the same band of the painted part
            if rope: a0, a1 = a0 - .7, a1 + .7                                                       # the painter moves a rope by a pixel: look beside it
            a = np.s_[max(0, int(round(a0 * K))):max(1, int(round(a1 * K))), max(0, u * K - g):(u + 1) * K + g]
            col = PT[a][I[a] == s.i] if not rope else PT[a].reshape(-1, 3)
            if len(col) < 6: continue
            if metal: l = col @ LUM; col = col[l <= np.quantile(l, .5)]
            if rope: l = col @ LUM; col = col[l >= np.quantile(l, .8)]                                 # its lit strands, not the ink around them
            todo.append((u, y, j, np.median(col, axis=0)))
    us = sorted({t[0] for t in todo}); runs = np.split(us, np.flatnonzero(np.diff(us) > 1) + 1) if us else []; ok = {u for r in runs if len(r) >= 4 for u in r}
    for u, y, j, c in todo:
        if u not in ok: continue
        p = (u, y) if s.steep else (y, u); out[p] = c; drawn[p] = s.i; view[p] = (255, 200, 90) if j == 0 else (190, 110, 40)
def whole(w): return max(1, int(np.floor(w + .3)))
def share(y, x, i): return (ids[y * K:(y + 1) * K, x * K:(x + 1) * K] == i).mean()
def mid_c(col, fill): return np.median(col[fill], axis=0)
def draw_ring(c, r, h, half):
    c = np.array(c); th = np.linspace(0, np.pi, 720); th = -th if half == "near" else th; q = ringed & True
    yy, xx = np.nonzero(q); col = paint[yy, xx]; l = col @ LUM; tone = np.median(col[l > np.quantile(l, .3)], axis=0); seen = {}
    for t in th:
        p = c + [r * np.cos(t), r * np.sin(t), h / 2]; a, b = proj(p), proj(p - [0, 0, h]); seen.setdefault(int(a[0]), []).append((a[1], b[1]))
    for x, v in seen.items():
        t0, t1 = min(a for a, _ in v), max(a for a, _ in v); n = max(2, round(np.median([b - a for a, b in v]))); y0 = int(round((t0 + t1) / 2)) if t1 - t0 < 1.5 else int(round(t0)); y1 = y0 + n + (0 if t1 - t0 < 1.5 else int(t1 - t0))
        for y in range(y0, y1): out[y, x] = tone * (1.25 if y == y0 else .55 if y == y1 - 1 else .9) * (1 if half == "near" else .7); drawn[y, x] = -1; view[y, x] = (255, 200, 90) if y == y0 else (190, 110, 40)
rings = []; todo = [(s.near, 0, s) for s in strokes]
for c, r, h in rings: todo += [(1 / (c[1] + r), 1, (c, r, h, "far")), (1 / (c[1] - r), 1, (c, r, h, "near"))]
for _, k, s in sorted(todo, key=lambda t: t[0]): draw_ring(*s) if k else draw_stroke(s)
import os
edit = out
if os.path.exists(D + "/what.json") and "--no-relief" not in sys.argv:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from relief import relief
    only = [a[7:].split(",") for a in sys.argv if a.startswith("--only=")]
    par = {a.split("=")[0]: float(a.split("=")[1]) for a in sys.argv[6:] if "=" in a and a[0] != "-"}
    edit = relief(out, D, owner, names, drawn, *only, paint=paint, **par)
if "--no-cap" not in sys.argv:                                         # relief may not make a thing brighter than it was painted
    edit = np.array(edit, float); big = np.repeat(np.repeat(owner, K, 0), K, 1); pl = lum
    for o in np.unique(owner):
        if o not in names or kind[o] in ("flame", "fire", "candle", "log"): continue
        m = owner == o; v = pl[(big == o) & (ids == o)]
        if v.size < 40: continue
        top = max(np.quantile(v, .985), (base[m] @ LUM).max()) + 3; l = edit[m] @ LUM; edit[m] *= np.minimum(1, top / np.maximum(l, 1))[:, None]
Image.fromarray(np.clip(edit.round(), 0, 255).astype(np.uint8)).save(dst)
if "-v" in sys.argv:
    for s in strokes: print(names[s.i], round(max(s.w0, s.w1), 1), "L", round(s.L), ((s.A + s.B) / 2).round())
print(len(strokes), "strokes,", (drawn != 0).sum(), "px drawn")
if len(sys.argv) > 5 and sys.argv[5][0] != "-":                                                # the plan itself: one flat colour per element + strokes
    rng = np.random.default_rng(3); pal = rng.integers(50, 170, (max(names) + 2, 3)); v = pal[owner].astype(float); v[drawn != 0] = view[drawn != 0]
    Image.fromarray(v.astype(np.uint8)).save(sys.argv[5])

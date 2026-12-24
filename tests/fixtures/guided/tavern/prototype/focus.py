"""Third part of the pixel plan.
  walls      every stone gets a closed joint one pixel wide: which stones exist comes from the 3D, where the joint runs from the painting
  even       the same amount of contrast everywhere: calm what shouts, lift what is flat
  rails      light upper side, dark lower side, so a thin rail reads as well as a thick beam
  redraw     a thing seen alone: snapped to the pixel grid, coloured only with its own paint, dark line where it would melt into what is behind"""
import numpy as np, cv2
from scipy import ndimage as nd
K, H, W = 6, 180, 320; LUM = np.array([.3, .59, .11]); lum = lambda a: a @ LUM
near4 = ((0, 1), (0, -1), (1, 0), (-1, 0)); sh = lambda a, dy, dx: np.roll(a, (-dy, -dx), (0, 1))
def walls(img, paint, ids, stones, fill, cover, G, mortar=()):
    i = ids[::2, ::2]; st = np.isin(i, list(stones)); l = lum(paint)[::2, ::2]; ref = nd.percentile_filter(l[::2, ::2], 65, 21); ref = np.repeat(np.repeat(ref, 2, 0), 2, 1)
    g_, _ = nd.label(nd.binary_dilation(st, iterations=8)); big = np.bincount(g_[st], minlength=g_.max() + 1); wall = big[g_] > G["wall"]; st &= wall      # a few bare stones in the plaster are not a wall: leave them as painted
    hill = np.clip(255 * (1 - nd.gaussian_filter(l, 1) / np.maximum(ref, 1)), 0, 255).astype(np.uint8); mark = np.zeros(i.shape, np.int32)
    for n, s in enumerate(stones, 2):
        m = i == s
        if m.sum() < 12: continue
        d = nd.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1]; mark[d > .45 * d.max()] = n
    mark[~nd.binary_closing(st, np.ones((21, 21))) & ~np.isin(i, list(mortar))] = 1
    lab = cv2.watershed(np.repeat(hill[..., None], 3, 2), mark.copy())
    b = lab.reshape(H, 3, W, 3).transpose(0, 2, 1, 3).reshape(H, W, 9); top = np.array([(np.bincount(np.maximum(r, 0), minlength=2) * np.r_[0, np.ones(max(1, max(r.max(), 1)), int)]).argmax() for r in b.reshape(-1, 9)]).reshape(H, W)
    line = np.zeros((H, W), bool)
    for dy, dx in ((0, 1), (1, 0)):
        o = sh(top, dy, dx); e = (top != o) & (top > 1) & (o > 1); e[-1] = 0; e[:, -1] = 0; ys, xs = np.nonzero(e); me = cover[ys, xs] >= cover[ys + dy, xs + dx]
        line[np.where(me, ys, ys + dy), np.where(me, xs, xs + dx)] = 1
    for y, x in np.argwhere(line):                                     # keep the net one pixel wide: drop what is not needed to keep two stones apart
        if y in (0, H - 1) or x in (0, W - 1): continue
        t = top[y, x]; free = [top[y + a, x + b] for a, b in near4 if not line[y + a, x + b]]
        if all(f == t for f in free) and len(free) >= 2: line[y, x] = 0
    edge = np.zeros((H, W), bool)                                      # the outside of the wall: only where the painter drew it
    for a in near4: edge |= (top > 1) & (sh(top, *a) == 1)
    edge &= cover > .3; t = np.clip((nd.uniform_filter(cover, 3) - .2) / .35, 0, 1); fill = fill * bulge(np.where(line | (top < 2), 0, top), G["bulge"])[..., None]; fill[edge] *= .8; k = np.where(line, G["jgrey"] + (G["jblack"] - G["jgrey"]) * t, 1); small = ~wall.reshape(H, 3, W, 3).any((1, 3)); return line & ~small, np.where(small[..., None], img, fill * k[..., None] * np.where(line[..., None], [.95, .97, 1.07], 1))
def run(lab, dy, dx, far=4):
    """Pixels from here to the end of the same stone in one direction, 1 = last one."""
    n = np.full(lab.shape, far); same = np.ones(lab.shape, bool)
    for k in range(1, far): o = sh(lab, dy * k, dx * k) == lab; n[same & ~o] = k; same &= o
    return n
def bulge(lab, a):
    """Each stone as a cushion: light where it turns up and left, shade where it turns down and right, corners rounded off."""
    u, d, l, r = (run(lab, *v) for v in ((-1, 0), (1, 0), (0, -1), (0, 1))); tall = np.clip((u + d - 2) / 3, .35, 1); wide = np.clip((l + r - 2) / 3, .35, 1); fall = np.array([0, 1, .35, .08, 0])
    v = tall * (.26 * fall[u] - .36 * fall[d]) + wide * (.12 * fall[l] - .24 * fall[r]) + .05; corner = ((u == 1) | (d == 1)) & ((l == 1) | (r == 1)); v = np.where(corner, np.minimum(v, 0) - .1, v)
    return np.where(lab > 0, 1 + a * v, 1)
def slab(out, m):
    """A shelf: lit upper edge, body, dark under side."""
    up, dn = m & ~sh(m, -1, 0), m & ~sh(m, 1, 0); out[up] *= 1.16; out[dn & ~up] *= .55; out[sh(dn, -1, 0) & ~m] *= .72; return out
def candle(out, x, y0, y1, h, wide, wax, f=0):
    """A candle: a slim stick of wax (rows y0..y1) and a flame wider than the stick, with a pointed tip. f = frame."""
    B = lambda y, x, c, a: out.__setitem__((y, x), out[y, x] * (1 - a) + np.array(c, float) * a); lean = (0, 0, 1, 0, 0, -1, 0, 0)[f % 8]; big = h - (0, 0, 1, 0, 1, 0, 0, 1)[f % 8]
    for y in range(y0, y1 + 1):
        out[y, x] = wax * (1.12 if y < y0 + 2 else .95 if y < y1 else .8)
        if wide > 1: out[y, x + 1] = wax * (.8 if y < y1 else .62)
    r = y0 - 1; m = x + (wide > 1) * (f % 8 in (2, 3))
    for dy in range(-big - 1, 2):                                      # glow in the air around it
        for dx in range(-2, 3):
            if abs(dx) + abs(dy + 1) * .6 <= 2.4 and 0 <= r + dy: B(r + dy, m + dx, (255, 170, 70), .13)
    B(r, m, (255, 236, 160), 1); B(r - 1, m, (255, 248, 205), 1)
    for d in (-1, 1): B(r - 1, m + d, (255, 160, 48), .62 if d == (lean or 1) else .4); B(r, m + d, (240, 130, 40), .22)
    for k in range(2, big): B(r - k, m + (lean if k == big - 1 else 0), (255, 196, 70) if k < big - 1 else (244, 124, 36), 1 if k < big - 1 else .92)
    return out
def even(out, skip, G, keep=False):
    l = np.log(lum(out) + 6); base = nd.median_filter(l, 7); d = l - base; v = np.where(skip, 0, d ** 2); w = nd.gaussian_filter((~skip).astype(float), 9)
    lc = np.sqrt(nd.gaussian_filter(v, 9) / np.maximum(w, .05)); goal = np.median(lc[~skip]) * G["goal"]; g = np.clip((goal / np.maximum(lc, .01)) ** G["even"], .6, 1.6); g = np.where(keep, 1, g)
    return out * np.where(skip, 1, np.exp((g - 1) * d))[..., None], lc
def rails(out, drawn, kinds, G):
    for i, steep in kinds.items():
        m = drawn == i; a, b = ((0, -1), (0, 1)) if steep else ((-1, 0), (1, 0)); first, last = m & (sh(drawn, *a) != i), m & (sh(drawn, *b) != i)
        out[first] *= 1 + .16 * G["rail"]; out[last & ~first] *= 1 - .42 * G["rail"]
    return out
def redraw(out, paint, ids, group, amount, before, hide, G, fire=(), part_lines=False, inner=False, flames=None, wick=(), sym=False, dull=(), own=None):
    """group: ids of one thing. before: tone multiplier the scene pass gave this place, so that the light stays."""
    m = np.isin(ids, group); shine = np.median(lum(paint[m])) * 1.4; ys, xs = np.nonzero(m); y0, x0 = ys.min(), xs.min(); best = None
    for sx in range(-3, 4):                                            # half a pixel sideways or up at most, whatever gives the cleanest cells
        for sy in range(-2, 3):
            c = np.roll(m, (sy, sx), (0, 1)).reshape(H, K, W, K).mean((1, 3)); s = np.minimum(c, 1 - c).sum() + .05 * (abs(sx) + abs(sy))
            if best is None or s < best[0]: best = (s, sy, sx, c)
    _, sy, sx, c = best; P = np.roll(paint, (sy, sx), (0, 1)); I = np.roll(ids, (sy, sx), (0, 1)); on = c >= (.5 if inner else .42); old = m.reshape(H, K, W, K).mean((1, 3)) >= .35; new = {}; part = np.zeros((H, W), int)
    if sym:                                                            # turned things are the same on both sides of their axis
        wd = c.sum(1); ax = (c.sum(0) * (np.arange(W) + .5)).sum() / c.sum(); rows_ = np.flatnonzero(wd >= .5); fit = lambda P: np.maximum(P + 2 * np.rint((wd - P) / 2), 2 - P).astype(int); P_ = min((0, 1), key=lambda P: np.abs(fit(P) - wd)[rows_].sum()); w_ = fit(P_); on = np.zeros((H, W), bool)
        for y in rows_: l_ = int(round(ax - w_[y] / 2)) if not P_ else int(np.floor(ax)) - w_[y] // 2; on[y, l_:l_ + w_[y]] = 1
    for y, x in np.argwhere(on):
        a = np.s_[y * K:(y + 1) * K, x * K:(x + 1) * K]; i = I[a]; inn = np.isin(i, group)
        for k in range(1, 5):                                          # a cell added for symmetry borrows the paint next to it
            if inn.sum() >= 6: break
            a = np.s_[y * K:(y + 1) * K, max(0, x - k) * K:(x + k + 1) * K]; i = I[a]; inn = np.isin(i, group)
        if not inn.any(): on[y, x] = 0; continue
        v, n = np.unique(i[inn], return_counts=True); f = v[np.isin(v, fire)]; p = f[0] if len(f) and np.isin(i, fire).mean() > .25 else v[n.argmax()]
        col = P[a][i == p]; l = lum(col); part[y, x] = p
        new[y, x] = np.median(col[l >= np.quantile(l, .6 if p in fire else .35)], axis=0)
        if amount >= .8 and p not in fire and (l > shine).mean() > .2: new[y, x] = np.median(col[l > shine], axis=0) * 1.1
    gone = old & ~on
    for y, x in np.argwhere(gone):
        a = np.s_[max(0, y - 2):y + 3, max(0, x - 2):x + 3]; f = ~old[a] & ~on[a]
        if f.any(): out[y, x] = np.median(out[a][f], axis=0)
    t = np.array([lum(v) for v in new.values()]); mid = np.median(t); drawn_ = np.zeros((H, W), bool)
    for (y, x), v in new.items():
        if part[y, x] in fire: out[y, x] = np.minimum(v * 1.12, 255)
        else: g = 1 + .5 * amount * (lum(v) - mid) / max(mid, 20); out[y, x] = v * np.clip(g, .6, 1.5) * (before[y, x] * (1 - amount) + amount * max(before[y, x], .95))
        drawn_[y, x] = 1
    for y, x in np.argwhere(nd.binary_dilation(on & np.isin(part, list(dull)), np.ones((3, 3))) & (np.isin(part, list(dull)) | (np.ptp(out, axis=-1) < 85) & ~on & (nd.minimum_filter(lum(out), 3) < 75))): out[y, x] *= min(1, 62 / max(lum(out[y, x]), 1))      # a dark iron handle must not end as a lone white dot
    if sym and amount >= .9:                                           # nothing of the wider painted outline may stay beside the new shape
        near_ = nd.binary_dilation(on, np.ones((3, 3))) & ~on & ~hide
        for y, x in np.argwhere(near_):
            a = np.s_[y:y + 1, max(0, x - 5):x + 6]; g = ~nd.binary_dilation(on, np.ones((3, 3)))[a] & ~hide[a]; side = 1 if on[y, max(0, x - 2):x].any() else -1; g &= own[a] == own[y, x + side]
            if g.any(): v = out[a][g]; out[y, x] = v[np.argsort(lum(v))[len(v) // 2]]
    if part_lines:                                                     # posts and arms: each one lit from its upper left, dark on its lower right
        for y, x in new:
            r, d = part[y, x + 1] != part[y, x], part[y + 1, x] != part[y, x]; u = part[y - 1, x] != part[y, x]; le = part[y, x - 1] != part[y, x]
            out[y, x] *= (1 - G["post"] if (r and not le) or (d and not u) else 1 + .45 * G["post"] if u or le else 1)
    if fire and flames is not None:
        hot = np.isin(part, list(fire)) & on; ys, xs = np.nonzero(np.isin(ids, list(fire)))
        if hot.any():
            wx = np.argwhere(np.isin(part, wick) & on) if wick else []; stick = np.zeros((H, W), bool)
            if len(wx):
                stick[wx[:, 0], wx[:, 1]] = 1; tone = np.median([v for (y, x), v in new.items() if stick[y, x]], axis=0); tone = tone * min(1.6, 205 / max(lum(tone), 1)); wd = stick.sum(1).max(); y1, y0 = wx[:, 0].max(), wx[:, 0].min(); n = y1 - y0 + 1; wide = 2 if wd >= 3 else 1
                ax = (np.isin(ids, wick).sum(0) * (np.arange(ids.shape[1]) + .5)).sum() / np.isin(ids, wick).sum() / K; flames.append((int(np.floor(ax)) if wide == 1 else int(round(ax - 1)), y1 - max(n + 1, 4) + 1, y1, 4 if wide == 1 else 5, wide, *tone))
                rub = stick | hot
                for y, x in np.argwhere(rub):
                    a = np.s_[max(0, y - 1):y + 2, max(0, x - 4):x + 5]; g = ~on[a] & ~old[a]; out[y, x] = np.median(out[a][g], axis=0) if g.any() else out[y, x]
                on &= ~rub
    if inner and not fire and amount < .9 and mid < 80 and not sym and on.sum() >= 20:      # a round dark pot with one light dot in the middle looks like a camera lens: light it from the left instead
        l = lum(out); xs = np.nonzero(on)[1]; t = np.clip((np.arange(W) - xs.min()) / max(np.ptp(xs), 1), 0, 1)[None].repeat(H, 0); ref = np.median(l[on])
        out[on] *= (np.minimum(1, 1.12 * ref / np.maximum(l, 1)) * (1.42 - .75 * t))[on][:, None]
    if inner:
        r, d, le, u = (~sh(on, *v) & on for v in ((0, 1), (1, 0), (0, -1), (-1, 0))); hot = np.isin(part, list(fire))
        strong = .6 if amount >= .9 else .66
        f = np.where(r & le, 1, np.where(r, strong, np.where(d, strong + .1, np.where(le, .66 if sym else .84, np.where(u, .85, 1.06))))); f = np.where(on & ~hot, 1 - (1 - f) * min(1, .35 + .65 * amount), 1); out *= f[..., None]
        ring = (sh(on, 0, -1) | sh(on, -1, 0) | sh(on, 0, 1)) & ~on & ~hide & (lum(out) < 1.15 * mid); out[ring] *= 1 - (.42 * amount if amount < .9 else .12); return out, on
    ink = np.median([v for (y, x), v in new.items() if part[y, x] not in fire] or [[30, 20, 20]], axis=0) * .42; ring = np.zeros((H, W), bool); hot = np.isin(part, list(fire)) & on
    for dy, dx in near4: ring |= sh(on & ~hot, dy, dx)
    ring &= ~on & ~hide
    for y, x in np.argwhere(ring):
        a = np.s_[max(0, y - 1):y + 2, max(0, x - 1):x + 2]; me = lum(np.median(out[a][on[a]], axis=0)); bg = lum(out[y, x]); same = 1 - min(1, abs(me - bg) / (.75 * max(me, bg, 20)))
        if on[a].sum() < 2: continue
        k = amount * min(1, .3 + .7 * same) * G["ring"]; out[y, x] = out[y, x] * (1 - k) + np.minimum(ink, out[y, x]) * k
    return out, on

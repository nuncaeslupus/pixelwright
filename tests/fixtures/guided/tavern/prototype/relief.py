"""Second half of the pixel plan: use what the 3D knows (thing, material, surface direction, distance, lamps)
to make each thing readable. General rules only, nothing is placed by hand:
  joints    stones and boards get one clean dark pixel where one ends and the next begins
  contrast  things that touch and share a tone are pushed apart, the smaller one moves more
  contour   an edge gets a dark pixel only where the tones on both sides still melt together
  form      light side and shadow side follow the surface direction and the real lamps
  gloss     pottery, glass and metal get a highlight where the lamp would really shine
relief(img, masks_dir, owner, strength) -> img"""
import json, os, numpy as np, OpenEXR, focus
from scipy import ndimage as nd
K, W, H, F, HY, EYE = 6, 320, 180, 230, 80, 1.6
LUM = np.array([.3, .59, .11])
GLOSS = {"ceramic": .8, "copper": 1.0, "clay": .8, "green_glass": 1.2, "brass": .9, "iron": .45, "polished_wood": .45, "blue_cloth": .0}
GLOW = {"fire_red", "fire_orange", "fire_yellow", "ember", "night_glass", "lamp_glass", "wax"}
FINE = ("stringer", "tread", "riser")
JOINT = {"stone": .5}                                                # flagstones and boards already come out well from the painting
def chan(p):
    c = next(iter(OpenEXR.File(p, separate_channels=True).parts)).channels; return {k[-1]: c[k].pixels for k in c}
def ink(paint, ref=None):
    """Split the big painting, per game pixel, into its colour without lines and how much of the pixel its dark lines cover."""
    l = paint @ LUM; s = l.reshape(H * 2, 3, W * 2, 3).mean((1, 3)); r = nd.percentile_filter(s, 65, 13); r = np.repeat(np.repeat(r, 3, 0), 3, 1)
    dark = l < .58 * r; c = dark.reshape(H, K, W, K).mean((1, 3)); g = ~dark
    f = np.where(g[..., None], paint, 0).reshape(H, K, W, K, 3).sum((1, 3)); w = g.reshape(H, K, W, K).sum((1, 3)).astype(float)
    b = lambda a: nd.uniform_filter(a, (3, 3) + (1,) * (a.ndim - 2)); few = np.clip(w / 12, 0, 1)[..., None]
    return few * f / np.maximum(w, 1)[..., None] + (1 - few) * b(f) / np.maximum(b(w), 1e-3)[..., None], c
def ridge(c, lo):
    """One pixel wide centre of every dark line."""
    sh = lambda a, dy, dx: np.roll(a, (-dy, -dx), (0, 1)); out = np.zeros(c.shape, bool)
    for dy, dx in ((0, 1), (1, 0)):
        a, b = sh(c, dy, dx), sh(c, -dy, -dx); out |= (c > lo) & (c >= a) & (c > b) & (c - np.minimum(sh(c, 2 * dy, 2 * dx), sh(c, -2 * dy, -2 * dx)) > .15) & (c - np.minimum(a, b) > .12)
    return out
def fine(img, paint, where, G, floor=0):
    """Thin lines that change along their way: grey where the painter's line is thin, nearly black where it swells (corners, deep gaps)."""
    f, c = ink(paint); r = ridge(c, G["lo"]); t = np.clip((c - G["lo"]) / (G["hi"] - G["lo"]), 0, 1)
    k = np.where(r, G["grey"] + (G["black"] - G["grey"]) * t ** G["pow"], 1 - G["side"] * c); k = np.maximum(k, floor); new = f * k[..., None] * np.where(r[..., None], np.array([.96, .97, 1.06]), 1)
    return np.where(where[..., None], new, img), r & where
def relief(img, D, owner, names, drawn, on=("joints", "contrast", "contour", "form", "gloss", "dusk", "tidy"), paint=None, **par):
    G = dict(T=14, thin=.8, edge=.3, ink=.45, mix=.3, joint=.78, line=.63, dusk=.48, front=6, up=15, down=11, clean=.94, form=.8, shine=.9, crisp=.5, lo=.2, hi=.75, grey=.7, black=.2, side=.25, pow=2, beam=.55, jgrey=.66, bulge=.75, stool=.3, prop=.7, wall=6000, bevel=.12, jblack=.5, slit=.6, goal=1.0, even=.6, rail=.65, post=.25, chair=.42, ring=1.15); G.update(par); T = G["T"]
    J = json.load(open(D + "/what.json")); nm = chan(D + "/normal.exr"); N = np.stack([nm[k] for k in "RGB"], -1) * 2 - 1
    inv = chan(D + "/depth.exr")["R"]; ids = np.rint(chan(D + "/ids.exr")["R"]).astype(int)
    own = np.where(drawn > 0, drawn, owner); up = np.repeat(np.repeat(own, K, 0), K, 1); ok = (ids == up)
    cnt = ok.reshape(H, K, W, K).sum((1, 3)); pool = lambda a: (np.where(ok, a, 0).reshape(H, K, W, K).sum((1, 3)) / np.maximum(cnt, 1))
    n = np.stack([pool(N[..., k]) for k in range(3)], -1); n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6); q = pool(inv)
    q = np.where(cnt > 0, q, inv.reshape(H, K, W, K).mean((1, 3))); dist = 1 / np.maximum(q, 1e-3)
    mat = {i: J["material"].get(m, "") for i, m in names.items()}; M = np.array([[mat.get(o, "") for o in r] for r in own])
    code = {}; T_of = {i: J["thing"].get(m, m) for i, m in names.items()}
    order = sorted(names); chest = [i for i in order if names[i].startswith("chest")]                      # a chest, its lid, bands and lock are one thing
    for i in chest: T_of.update({j: "chest.0" for j in range(i, i + 5)})
    # stones of one wall, boards of one floor: one thing
    def whole(i):
        m = names[i].split(".")[0]
        return T_of[i] if i in T_of and T_of[i] != names[i] else T_of[i] if T_of.get(i) == "chest.0" else m if m in ("stone", "voussoir", "flagstone", "floorboard", "ceiling", "gallery", "panel", "door", "tabletop", "counter", "herb", "leaf", "rug", "wheel", "tread", "riser", "book") and m != "book" else names[i]
    th = np.array([[code.setdefault(whole(o) if o in names else "", len(code)) for o in r] for r in own])
    yy, xx = np.mgrid[:H, :W]; pos = np.stack([(xx + .5 - W / 2) / F * dist, dist, EYE - (yy + .5 - HY) / F * dist], -1)
    glow = np.isin(M, list(GLOW)); out = img.astype(float).copy(); lum = lambda a: a @ LUM
    sh = lambda a, dy, dx: np.roll(a, (-dy, -dx), (0, 1))             # value of the neighbour at (dy, dx)
    inside = np.zeros((H, W), bool); inside[1:-1, 1:-1] = 1
    # light on every pixel, from the lamps the 3D scene really has
    light, spec = np.zeros((H, W)), np.zeros((H, W)); view = np.array([0, 0, EYE]) - pos; view /= np.linalg.norm(view, axis=-1, keepdims=True)
    tint = np.zeros((H, W, 3))
    for p, c, w in J["lamps"]:
        v = np.array(p) - pos; d = np.linalg.norm(v, axis=-1); v /= np.maximum(d, 1e-3)[..., None]; a = w / (d ** 2 + .15)
        dif = np.clip((n * v).sum(-1), 0, 1) * a; light += dif; h = v + view; h /= np.maximum(np.linalg.norm(h, axis=-1, keepdims=True), 1e-6)
        s = np.clip((n * h).sum(-1), 0, 1) ** 18 * np.minimum(a, 40); spec += s; tint += dif[..., None] * np.array([int(c[k:k + 2], 16) for k in (0, 2, 4)])
    tint /= np.maximum(light, 1e-6)[..., None]
    seats = [i for i in names if T_of[i].startswith("settle")] or list(range(1017, 1027)); chair = {i for i in names if i in seats or names[i].split(".")[0] in FINE}
    sharp = np.isin(M, ["stone", "mortar"]) & ~((n[..., 2] > .8) & (pos[..., 2] < .25)) | np.isin(own, list(chair))
    lines_ = np.zeros((H, W), bool)
    if paint is not None:
        out, lines_ = fine(out, paint, sharp & (drawn == 0) & ~glow, G, np.where(M == "beam", G["beam"], 0)); stones = [i for i in names if mat[i] == "stone"]
        f_, c_ = ink(paint); w_ = np.isin(M, ["stone", "mortar"]) & sharp & (drawn == 0) & ~glow; lines_, flat_ = focus.walls(out, paint, ids, stones, f_, c_, G, [i for i in names if mat[i] == "mortar"]); lines_ &= w_
        out[w_] = flat_[w_]; img = out.copy(); DBG = os.environ.get("DBG"); DBG and __import__("PIL.Image").Image.fromarray(np.clip(np.where((lines_)[..., None], [255, 60, 0], f_ * .6), 0, 255).astype(np.uint8)).save(DBG)
    if "joints" in on and paint is None:
        b = np.zeros((H, W), bool)
        for dy, dx in ((0, 1), (1, 0)): b |= (sh(own, dy, dx) != own) & (sh(M, dy, dx) == M)
        for m, k in JOINT.items():
            g = b & (M == m) & inside; med = nd.median_filter(lum(out), 5); fill = (M == m) & ~b
            out[g] *= np.clip(G["joint"] * med[g] / np.maximum(lum(out)[g], 1), .3, 1.0)[:, None]
    if "contrast" in on:
        floorish = (n[..., 2] > .8) & (pos[..., 2] < .25)             # what lies on the ground keeps its painted tone
        k = len(code); L0 = lum(out); med = np.array([0.] * k); size = np.bincount(th.ravel(), minlength=k)
        hold = np.zeros(k, bool)
        for t in range(k):
            m = th == t; med[t] = np.median(L0[m]); hold[t] = glow[m].mean() > .3 or (pos[..., 2][m] < .25).mean() > .85
        pair = {}
        for dy, dx in ((0, 1), (1, 0)):
            a, b_ = th, sh(th, dy, dx); e = (a != b_) & inside
            for s, t in zip(a[e], b_[e]): p = (min(s, t), max(s, t)); pair[p] = pair.get(p, 0) + 1
        rimpx = np.zeros((H, W), bool)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)): rimpx |= sh(th, dy, dx) != th
        slim = nd.mean(rimpx, th, range(k)); slim = np.clip((slim - .45) / .4, 0, 1)      # 1: all edge, no inside
        near_ = nd.median(q, th, range(k)); vivid = nd.mean(np.ptp(out, axis=-1) / np.maximum(out.max(-1), 20), th, range(k)) > .5
        d = np.zeros(k); w = np.where(hold | (size > 1500), 0, 1 / np.sqrt(size + 4))
        for _ in range(60):
            push = np.zeros(k); tot = np.zeros(k) + 1e-6
            for (s, t), c in pair.items():
                if c < 4 or min(size[s], size[t]) < 8: continue
                z = med[s] + d[s] - med[t] - d[t]; want = T * (1 + G["thin"] * max(slim[s], slim[t])) * min(1, (med[s] + med[t]) / 120 + .3); gap = want - abs(z)
                if gap <= 0: continue
                sg = (1 if near_[s] > near_[t] else -1) if abs(med[s] - med[t]) < G["front"] else 1 if z >= 0 else -1      # alike: the nearer one is the lighter one
                ws = w[s] + w[t]
                if ws == 0: continue
                f = c / np.sqrt(min(size[s], size[t])); push[s] += sg * gap * w[s] / ws * f; push[t] -= sg * gap * w[t] / ws * f; tot[s] += f; tot[t] += f
            d += .4 * push / tot; cap = np.where(size > 350, .45, 1); d = np.clip(d, np.where(vivid, 0, -G["down"] * cap), G["up"] * cap)
        kin = {}                                                      # three equal stools change together, unless they touch each other
        for nme, t in code.items():
            if "." in nme: kin.setdefault((nme.split(".")[0], next((mat[i] for i in names if T_of[i] == nme), "")), []).append(t)
        for g in kin.values():
            g = [t for t in g if 40 < size[t] and w[t] > 0 and not any((min(t, u), max(t, u)) in pair for u in g if u != t)]
            if len(g) > 1 and len(g) < 30: d[g] = d[g][np.argmax(np.abs(d[g]))] if np.ptp(med[g]) < 14 else np.median(d[g])
        ratio = np.clip((med + d) / np.maximum(med, 8), .65, 1.22); out *= np.where(glow, 1, ratio[th])[..., None]
    solid = np.isin(M, ["plaster", "flagstone", "mortar", "night_glass"]) | glow
    if "form" in on:                                                  # relative to the thing's own mean, so the painting's light stays
        l = np.log(light + .4); k = len(code); mean = nd.mean(l, th, range(k)); dev = np.clip(l - mean[th], -.6, .9)
        run = np.zeros((H, W)); pos_ = np.zeros((H, W))               # where in its own thickness: 0 top, 1 bottom. A gradient, never a drawn edge
        for x in range(W):
            cut = np.flatnonzero(np.diff(th[:, x])) + 1
            for a, b in zip(np.r_[0, cut], np.r_[cut, H]): run[a:b, x] = b - a; pos_[a:b, x] = (np.arange(b - a) + .5) / (b - a)
        grad = np.where((run >= 3) & (run <= 24), .5 - pos_, 0)
        ground = pos[..., 2] < np.where(n[..., 2] > .8, .25, .06); calm = np.where(ground, 0, np.where((drawn > 0) & (M != "iron"), .25, 1))      # rails keep the light they were painted with
        f = 1 + calm * G["form"] * (.13 * dev + .26 * grad); skip = solid | (M == "stone") | np.isin(M, ["floor_wood"]) & (n[..., 2] > .8) & (dist < 6)
        out *= np.where(skip | ~inside, 1, f)[..., None]
    if "contour" in on:                                               # the pixel behind every edge is either a clean dark line or clean background, never half of each
        l = lum(out); back = np.zeros((H, W), bool); nearth = np.full((H, W), -1)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            e = (sh(th, dy, dx) != th) & ~sh(glow, dy, dx) & (sh(q, dy, dx) > q * 1.012) & inside; back |= e; nearth[e] = sh(th, dy, dx)[e]
        floor = (n[..., 2] > .8) | np.isin(M, ["flagstone"])          # contact shadows on floors and table tops stay as painted
        low_ = {t for t in range(len(code)) if (pos[..., 2][th == t] < .2).mean() > .9}
        new = out.copy(); inked = np.zeros((H, W), bool)
        nr = lambda dy, dx: (sh(th, dy, dx) != th) & (sh(q, dy, dx) > q * 1.012)
        lab = np.zeros((H, W), int); c = 0
        for t in range(len(code)):
            a, m_ = nd.label(th == t); lab += np.where(a > 0, a + c, 0); c += m_
        area = np.bincount(lab.ravel(), minlength=c + 1); per, cov = np.zeros(c + 1), np.zeros(c + 1)
        for v in ((-1, 0), (1, 0), (0, -1), (0, 1)): np.add.at(per, lab, sh(th, *v) != th); np.add.at(cov, lab, nr(*v))
        scrap = (area[lab] <= 9) & (cov[lab] >= .7 * np.maximum(per[lab], 1))        # what peeps through between nearer things
        slot = scrap & inside & ~glow & (drawn == 0) | ((nr(-1, 0) & nr(1, 0)) | (nr(0, -1) & nr(0, 1))) & inside & ~glow & (drawn == 0)
        for y, x in np.argwhere((back | slot) & ~glow & (drawn == 0) & (~floor | slot)):
            a = np.s_[max(0, y - 3):y + 4, max(0, x - 3):x + 4]; b = np.s_[max(0, y - 2):y + 3, max(0, x - 2):x + 3]
            m = (th[b] != th[y, x]) & ~slot[b]
            if slot[y, x]:
                if m.sum() < 3: continue
                new[y, x] = np.median(out[b][m], axis=0) * G["ink"]; continue      # a slit one pixel wide: one dark line
            if drawn[max(0, y - 1):y + 2, max(0, x - 1):x + 2].max() > 0: continue      # beside a rail: no outline, it is clear enough
            own_ = (th[a] == th[y, x]) & ~back[a]; near = th[b] == nearth[y, x]
            if (th[b][near][0] if near.any() else -1) in low_: continue                    # a step in the floor is not an outline
            if near.sum() < 2 and not slot[y, x]: continue
            fn = np.median(out[b][near], axis=0)
            if own_.sum() < 4:
                if abs(lum(fn) - l[y, x]) < G["edge"] * max(lum(fn), l[y, x]): new[y, x] *= .75
                continue
            fo = np.median(out[a][own_], axis=0); gap = abs(lum(fn) - lum(fo)) / max(lum(fn), lum(fo), 12)
            if gap < G["edge"]: inked[y, x] = 1; new[y, x] = np.minimum(out[y, x], (fn * .5 + fo * .5) * G["ink"])
            else: new[y, x] = np.where(l[y, x] < lum(fo) * G["clean"], fo * G["clean"], out[y, x])
        bits, m_ = nd.label(inked, np.ones((3, 3))); few = (np.bincount(bits.ravel())[bits] <= 3) & inked & ~slot
        new[few] = img[few]; out = np.where(slot[..., None], new, out + (new - out) * G["mix"])                                # a line of three pixels or less is a speck, not a contour
    if G["crisp"]:                                                    # small things: bring out what the painting has inside them
        l = lum(out)
        for t in range(len(code)):
            m = (th == t) & ~glow & (drawn == 0) & inside; c = m.sum()
            if not 25 <= c <= 700: continue
            ys, xs = np.nonzero(m); y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1; mm = m[y0:y1, x0:x1].astype(float); ll = l[y0:y1, x0:x1]
            mean = nd.uniform_filter(ll * mm, 5) / np.maximum(nd.uniform_filter(mm, 5), 1e-3); g = 1 + G["crisp"] * (ll - mean) / np.maximum(ll, 20)
            out[y0:y1, x0:x1] *= np.where(mm > 0, np.clip(g, .7, 1.3), 1)[..., None]
    if "gloss" in on:
        for t in range(len(code)):
            m = (th == t) & ~glow; g = np.array([GLOSS.get(x, 0) for x in M[m]])
            if m.sum() < 7 or m.sum() > 900 or g.max(initial=0) == 0: continue
            s = spec[m] * g; core = nd.binary_erosion(th == t)[m]; s = np.where(core, s, s * .3)
            if s.max() < .25: continue
            c = max(1, min(4, round(m.sum() / 28))); top = np.argsort(-s)[:c]; ys, xs = np.nonzero(m); a = .55 * G["shine"] * min(1, g.max())
            for r, j in enumerate(top): y, x = ys[j], xs[j]; out[y, x] = out[y, x] * (1 - a * (1 if r == 0 else .6)) + (tint[y, x] * .5 + 127) * a * (1 if r == 0 else .6)
    if "dusk" in on and G["dusk"]:                                    # the lamps are low: walls and roof go dark with height, except close to a lamp
        near_l = nd.gaussian_filter(np.clip(light / 12, 0, 1), 5); up_ = np.clip((pos[..., 2] - 2.3) / 1.6, 0, 1)
        dark = G["dusk"] * up_ * (1 - .45 * near_l) * ~glow; out *= (1 - dark[..., None] * np.array([1.0, .95, .78]))           # and a little cooler
    if "tidy" in on:                                                  # crumbs: one or two pixels of something nobody can recognise
        lab = np.zeros((H, W), int); c = 0
        for t in range(len(code)):
            a, m_ = nd.label(th == t); lab += np.where(a > 0, a + c, 0); c += m_
        size = np.bincount(lab.ravel()); crumb = (size[lab] <= 2) & ~glow & ~np.isin(M, ["brass", "copper"]) & (drawn == 0) & inside
        for y, x in np.argwhere(crumb):
            a = np.s_[y - 1:y + 2, x - 1:x + 2]; m = ~crumb[a] & (drawn[a] == 0)
            if m.sum() >= 2: v = th[a][m]; t = np.bincount(v).argmax(); out[y, x] = np.median(out[a][m][v == t], axis=0)
    if G["line"]:                                                     # no line darker, next to what surrounds it, than the joints of the stone floor
        l = lum(out); ref = nd.percentile_filter(l, 60, 7); lim = ref * G["line"]; thin_ = nd.grey_closing(l, 3) - l > .12 * ref
        lift = np.where((l < lim) & thin_ & ~glow & inside & (M != "iron") & (~sharp | (paint is None)), (lim * .75 + l * .25) / np.maximum(l, 4), 1); out *= np.minimum(lift, 2.2)[..., None]
    if paint is not None:
        out, _ = focus.even(out, glow | ~inside | (M == "iron") | (M == "night_glass"), G, lines_); hide = lambda g: q > np.median(q[np.isin(own, g)]) * 1.02 if np.isin(own, g).any() else np.zeros((H, W), bool)
        kinds = {i: names[i].split(".")[0] == "baluster" for i in names if names[i].split(".")[0] in ("handrail", "rail", "baluster", "newel")}; out = focus.rails(out, drawn, kinds, G)
        f_, _ = ink(paint); before = np.clip(nd.gaussian_filter(lum(out), 2) / np.maximum(nd.gaussian_filter(lum(f_), 2), 4), .5, 1.1)
        p = D + "/importance.json"; imp = {k: v for k, v in json.load(open(p)).items() if k != "_"} if os.path.exists(p) else {}; groups = {}
        for i in names: groups.setdefault(T_of[i], []).append(i)
        seat = seats; back = nd.binary_dilation(np.isin(own, seat), iterations=2) & ~np.isin(own, seat) & (q < np.median(q[np.isin(own, seat)]))
        out[back] *= 1 - .3 * G["chair"]; out, _ = focus.redraw(out, paint, ids, seat, G["chair"], before, hide(seat), G, (), True)
        jobs = [(groups[t] , .8, [i for i in groups[t] if mat[i] in GLOW and mat[i] != "wax"]) for t in groups if t.startswith("candle")]
        jobs += [([i for i in names if names[i] == k or T_of[i] == k or T_of[i] == T_of[next(j for j in names if names[j] == k)]], v, []) for k, v in imp.items()]
        PROP = ("jug", "bottle", "mug", "plate", "turned", "ham", "pot", "book", "herb"); FIRST = [w_["thing"].get(k, k) for w_ in [J] for k in imp]
        for k in ("mantel", "shelf"): out = focus.slab(out, np.isin(own, [i for i in names if names[i].split(".")[0] == k]))
        # the slit between the lower rail and the side of the stairs is one shadow, not a row of crumbs
        low = np.isin(own, [i for i in names if names[i].split(".")[0] == "rail"]); side = np.isin(own, [i for i in names if names[i].split(".")[0] == "stringer"]); slit = np.zeros((H, W), bool)
        gaps = [(y, x, next((g_ for g_ in range(1, 6) if y + g_ < H and side[y + g_, x]), 0)) for y, x in np.argwhere(low & ~sh(low, 1, 0))]; gaps = [g_ for g_ in gaps if g_[2]]
        deep = int(np.median([g_[2] for g_ in gaps])) if gaps else 0                       # as wide all along as it is on average, so the stairs run straight
        for y, x, g_ in gaps:
            slit[y + 1:y + deep, x] = 1
            if g_ > deep: out[y + deep:y + g_, x] = out[y + g_, x]
        if slit.any(): out[slit] = np.median(out[low], axis=0) * G["slit"]
        props = [(groups[t], G["prop"], []) for t in groups if t.split(".")[0] in PROP and t not in FIRST and not np.isin(M[np.isin(own, groups[t])], ["leaves", "iron"]).all() and 5 <= np.isin(own, groups[t]).sum() <= 260]
        for t in groups:
            if t.startswith("stool"): out, _ = focus.redraw(out, paint, ids, groups[t], G["stool"], before, hide(groups[t]), G, (), True)
        fl = []
        for g, v, fire in sorted(props + jobs, key=lambda j: -np.median(dist[np.isin(own, j[0])]) if np.isin(own, j[0]).any() else 0):
            if np.isin(ids, g).sum() >= 4 * K * K: out, _ = focus.redraw(out, paint, ids, g, v, before, hide(g), G, fire, inner=True, flames=fl, wick=[i for i in g if mat[i] == "wax"] if fire else (), sym=any(T_of[i].startswith("bottle") for i in g), dull=[i for i in g if mat[i] == "iron"], own=own)
        if DBG: np.savez(DBG + ".npz", bg=np.clip(out, 0, 255), fl=np.array(fl), fire=np.isin(M, ["fire_red", "fire_orange", "fire_yellow"]) & ~np.isin(own, [i for t in groups if t.startswith("candle") for i in groups[t]]), light=light)
        for f in fl: out = focus.candle(out, *f[:5], np.array(f[5:]))
    return np.clip(out, 0, 255)

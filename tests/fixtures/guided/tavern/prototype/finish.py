"""finish.py in.png in.npz masks painting out.png out.npz [night=.6]
After the pixel plan: 1) beer mugs drawn as small icons in their painted colours; 2) night: places that no lamp reaches get darker and colder.
The light comes from masks/light.npy (tavern.py --light: only fire, candles, lanterns and moon, on white surfaces, with true shadows)."""
import sys, json, numpy as np, OpenEXR, cv2
from PIL import Image
from scipy import ndimage as nd
src, npz, D, paintp, dst, dstz = sys.argv[1:7]; night = float(([a[6:] for a in sys.argv if a.startswith("night=")] or [.6])[0])
W, H, K = 320, 180, 6; LUM = np.array([.3, .59, .11])
ids = np.rint(next(v.pixels for k, v in OpenEXR.File(D + "/ids.exr", separate_channels=True).channels().items() if k.endswith("R"))).astype(int)
names = {int(k): v for k, v in json.load(open(D + "/ids.json")).items()}; J = json.load(open(D + "/what.json")); kind = {i: n.split(".")[0] for i, n in names.items()}
paint = np.asarray(Image.open(paintp).convert("RGB").resize((W * K, H * K), Image.LANCZOS), float)
img = np.asarray(Image.open(src).convert("RGB"), float).copy(); z = dict(np.load(npz)); bg = z["bg"].astype(float).copy()
cell = lambda m: m.reshape(H, K, W, K).mean((1, 3))

def mugs(outs, gone=()):
    """gone: canvas points (x, y); a mug that covers one is painted out instead of drawn."""
    todo = []; old = np.zeros((H, W), bool); LIT = cell(np.isin(ids, [i for i in names if kind[i] == "flame" or J["material"][names[i]] == "wax"])) > .1
    for i in [i for i in names if kind[i] == "mug"]:
        foam = next(j for j in range(i, i + 6) if kind[j] == "foam"); hoops = list(range(i + 1, foam)); hand = [j for j in range(foam + 1, foam + 5) if kind.get(j) == "handle"]; body = np.isin(ids, [i, foam] + hoops)
        if body.sum() < 20 * K * K: continue
        ys, xs = np.nonzero(body); w = int(round((xs.max() - xs.min() + 1) / K)); y0, y1 = int(round(ys.min() / K)), int(round((ys.max() + 1) / K)); x0 = int(round(((xs.min() + xs.max() + 1) / K - w) / 2))
        def tone(g, q): v = paint[np.isin(ids, g)]; l = v @ LUM; return np.median(v[l >= np.quantile(l, q)], axis=0)
        o = cell(np.isin(ids, [i, foam] + hoops + hand)) > .08; o[y0 + 1:y1 - 1, x0 + w:x0 + w + 3] = 1; o[y0 - 1:y0 + 2, x0:x0 + w] = 1; old |= o & ~LIT      # the painter makes foam and handle bigger than the 3D
        todo.append((x0, y0, y1, w, tone([i], .45), tone(hoops, .6), tone([foam], .4), any(x0 <= x < x0 + w and y0 <= y < y1 for x, y in gone)))
    for out in outs:
        src = out.copy(); PR = cell(np.isin(ids, [i for i in names if kind[i] in ("jug", "bottle", "turned", "bread", "plate", "ham", "newel", "handrail")])) > .05
        for y, x in np.argwhere(old):                                 # what is behind, before drawing: the nearest pixels of the same row that are no mug and no flame
            row = [xx for g in range(1, 24) for xx in (x - g, x + g) if 0 <= xx < W and not old[y, xx] and not PR[y, max(0, xx - 1):xx + 2].any() and not LIT[y, max(0, xx - 1):xx + 2].any()][:3]
            if row: out[y, x] = np.median(src[y, row], axis=0)
        for x0, y0, y1, w, wood, iron, cream, skip in todo:
            if skip: continue
            iron = iron * np.clip(100 / max(iron @ LUM, 1), 1, 2); h = y1 - y0; nf = 3 if h >= 10 else 2
            def put(y, x, c): out[y, x] = np.clip(c, 0, 250)
            for r in range(nf):
                for c in range(w):
                    if r == 0 and (c == 0 or c >= w - 1 - (w > 6)): continue
                    put(y0 + r, x0 + c, cream * (1.08 if r == 0 or c < w * .4 else .92 if r < nf - 1 and c < w - 1 else .74))
            n = h - nf; rings = {1 if n > 5 else 0, n - 2 if n > 6 else n - 1}
            for r in range(n):
                for c in range(w): put(y0 + nf + r, x0 + c, (iron if r in rings else wood) * (1.18 if c == 1 else .9 if c == 0 else .55 if c == w - 1 else .8 if c == w - 2 else 1) * (.66 if r == 0 else 1))
            t, b = y0 + nf, y1 - 3; near = min([x - x0 - w for x, *_ in todo if x > x0] or [9]); g = 2 if w >= 5 and near > 4 else 1                # a real C with a hole in it
            back = np.median(out[t:b, x0 + w:x0 + w + 4] @ LUM); grip = iron * (1.35 if back < 85 else .42)                                     # light on dark, dark on light
            for x in range(x0 + w, x0 + w + g): put(t, x, grip); put(b, x, grip * .8)
            for y in range(t + 1, b): put(y, x0 + w + g, grip * .9)
gone = [tuple(map(int, a[5:].split(","))) for a in sys.argv if a.startswith("gone=")]
mugs([img, bg], gone)

def darken(out):
    a = np.load(D + "/light.npy"); l = cv2.resize(nd.gaussian_filter(a @ LUM, 2.5).astype(np.float32), (W, H), interpolation=cv2.INTER_AREA)
    own = np.array([[np.bincount(ids[y * K:(y + 1) * K, x * K:(x + 1) * K].ravel()).argmax() for x in range(W)] for y in range(H)])
    t = np.clip((np.log(l + 1e-4) - np.log(.03)) / (np.log(.24) - np.log(.03)), 0, 1); t = t * t * (3 - 2 * t)
    lab = cv2.cvtColor((np.clip(out, 0, 255) / 255).astype(np.float32), cv2.COLOR_RGB2LAB)
    moon = nd.gaussian_filter(((lab[..., 2] < -8) & (lab[..., 0] > 50) & (np.arange(H)[:, None] > 110)).astype(float), 1.5); t = np.maximum(t, np.clip(moon * 1.6, 0, 1))
    glow = np.isin(own, [i for i in names if kind[i] in ("flame", "embers", "night") or J["material"][names[i]] in ("lamp", "wax", "fire1", "fire2", "fire3")]); t[glow] = 1
    d = (1 - t) * night
    lab[..., 0] *= 1 - .72 * d; k = .45 * d; lab[..., 1] = lab[..., 1] * (1 - k) + 3 * k; lab[..., 2] = lab[..., 2] * (1 - k) - 9 * k      # colder, never pure black
    return np.clip(cv2.cvtColor(lab.astype(np.float32), cv2.COLOR_LAB2RGB) * 255, 0, 255)
OWN = np.array([[np.bincount(ids[y * K:(y + 1) * K, x * K:(x + 1) * K].ravel()).argmax() for x in range(W)] for y in range(H)])
def drama(out, wf, wc, wm, low, high, floor, tint=1, gain=1.12):
    """Relight: fire, candles and moon each with its own weight (masks/lights.npz); below `low` the picture is almost gone, above `high` it glows."""
    z_ = np.load(D + "/lights.npz"); f = lambda k, s: cv2.resize(nd.gaussian_filter(z_[k] @ LUM, s).astype(np.float32), (W, H), interpolation=cv2.INTER_AREA)
    F, C, M_ = wf * f("fire", 1.2), wc * f("candles", 1.2), wm * f("moon", 1.2); l = F + C + M_
    own = OWN; curve = lambda l: (lambda t: t * t * (3 - 2 * t))(np.clip((np.log(l + 1e-4) - np.log(low)) / (np.log(high) - np.log(low)), 0, 1)); t = curve(l)
    t = np.maximum(t, np.where(np.isin(own, [i for i in names if kind[i] in ("mug", "turned", "foam", "handle", "jug", "bottle", "bread", "plate")]), .33, 0))     # what the player looks for never goes black
    lab = cv2.cvtColor((np.clip(out, 0, 255) / 255).astype(np.float32), cv2.COLOR_RGB2LAB)
    patch = nd.gaussian_filter(((lab[..., 2] < -8) & (lab[..., 0] > 50) & (np.arange(H)[:, None] > 110)).astype(float), 1.2); patch = np.clip(patch * 1.6, 0, 1); t = np.maximum(t, patch * .85)
    glow = np.isin(own, [i for i in names if kind[i] in ("flame", "embers", "night") or J["material"][names[i]] in ("lamp", "wax", "fire1", "fire2", "fire3")])
    g = floor + (gain - floor) * t; g[glow] = 1
    amp = float(([a[8:] for a in sys.argv if a.startswith("flicker=")] or [1])[0]); fr = []      # share of each light: strong beside the fire, fading outwards; the moon stays still
    sf = nd.gaussian_filter(np.clip(F / l, 0, 1) ** .7 * (1 - patch) * np.clip((np.log(F + 1e-5) - np.log(.004)) / (np.log(.6) - np.log(.004)), .12, 1), 1); sc = nd.gaussian_filter(np.clip(C / l, 0, 1) * t * (1 - patch), 1)
    near = np.isin(own, [i for i in names if kind[i] in ("flagstone", "floorboard")]) & (np.arange(H)[:, None] > 118); sf[near] = sc[near] = 0      # big flat stones by the camera: their drawn light and shadow must not be broken up
    yy, xx = np.mgrid[:H, :W]; w1 = .5 + .5 * np.sin(xx / 13 + yy / 17); w2 = 1 - w1                              # two patches of light out of step, so the room never dims all at once
    for n in range(32):
        a = 2 * np.pi * n / 32; f1 = .03 * np.sin(2 * a) + .025 * np.sin(3 * a + 1) + .02 * np.sin(5 * a + 2); f2 = .03 * np.sin(2 * a + 2.6) + .025 * np.sin(3 * a + 4) + .02 * np.sin(4 * a)
        ff = f1 * w1 + f2 * w2; cc = .006 * np.sin(2 * a + 2.5) + .004 * np.sin(3 * a)
        fr.append(np.where(glow, 1, 1 + amp * (ff * sf + cc * sc)))
    z["flick"] = np.array(fr)
    warm = F / l * (1 - patch); cold = np.maximum(M_ / l, patch); k = np.where(glow, 0, .5 + .5 * t) * tint
    lab[..., 0] = 92 * (1 - np.exp(-lab[..., 0] * g / 92 * (1 + .25 * g)))  if gain > 1.3 else np.minimum(lab[..., 0] * g, 97)
    c = np.where(glow, 1, 1 - .35 * (1 - t) ** 2 + .08 * t) if tint < 1 else np.where(glow, 1, .55 + .6 * t); lab[..., 1] = lab[..., 1] * c + k * (9 * warm - 1 * cold) * np.minimum(1, lab[..., 0] / 30); lab[..., 2] = lab[..., 2] * c + k * (13 * warm - 12 * cold * (1 - .75 * patch)) * np.minimum(1, lab[..., 0] / 30)
    return np.clip(cv2.cvtColor(lab.astype(np.float32), cv2.COLOR_LAB2RGB) * 255, 0, 255)
par = [a[6:] for a in sys.argv if a.startswith("drama=")]
if par: v = [float(x) for x in par[0].split(",")]; img, bg = drama(img, *v), drama(bg, *v); night = 0
if night: img, bg = darken(img), darken(bg)
z["bg"] = bg; np.savez(dstz, **z); Image.fromarray(img.round().astype(np.uint8)).save(dst)

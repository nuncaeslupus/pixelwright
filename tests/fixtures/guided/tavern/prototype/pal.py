"""pal.py in out [n]: n colours, where a rare but distinct colour (a green bottle) counts as much as a common one."""
import sys, numpy as np, cv2
a = cv2.imread(sys.argv[1]); n = int(sys.argv[3]) if len(sys.argv) > 3 else 256
lab = cv2.cvtColor(a.astype(np.float32) / 255, cv2.COLOR_BGR2LAB).reshape(-1, 3)
b, inv, c = np.unique(np.round(lab / 3).astype(int), axis=0, return_inverse=True, return_counts=True); inv = inv.ravel()
p = np.stack([np.bincount(inv, lab[:, k]) / c for k in range(3)], 1); w = c ** .65
cen = [p[c.argmax()]]; d = ((p - cen[0]) ** 2).sum(1)
for _ in range(n - 1): cen.append(p[(d * w).argmax()]); d = np.minimum(d, ((p - cen[-1]) ** 2).sum(1))      # farthest first
cen = np.array(cen)
for _ in range(25):
    l = ((p[:, None] - cen[None]) ** 2).sum(-1).argmin(1); s = np.bincount(l, w, n)
    for k in range(3): cen[:, k] = np.where(s > 0, np.bincount(l, w * p[:, k], n) / np.maximum(s, 1e-9), cen[:, k])
out = cen[((lab[:, None] - cen[None]) ** 2).sum(-1).argmin(1)].astype(np.float32).reshape(a.shape)
out = np.clip(cv2.cvtColor(out, cv2.COLOR_LAB2BGR) * 255, 0, 255).round().astype(np.uint8); cv2.imwrite(sys.argv[2], out)
e = np.linalg.norm(cv2.cvtColor(out.astype(np.float32) / 255, cv2.COLOR_BGR2LAB).reshape(-1, 3) - lab, axis=1); print("colours", len(np.unique(out.reshape(-1, 3), axis=0)), "error mean %.2f max %.1f" % (e.mean(), e.max()))

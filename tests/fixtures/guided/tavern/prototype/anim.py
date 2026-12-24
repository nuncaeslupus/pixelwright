"""anim.py still320 plan.npz out.gif : flames only. Candles use the drawn sprite, big fires sway inside their own shape; no new colours besides the flame ones."""
import sys, numpy as np
from PIL import Image
import focus
still = np.asarray(Image.open(sys.argv[1]).convert("RGB"), float); z = np.load(sys.argv[2]); fire = z["fire"]; H, W = fire.shape; N = len(z["flick"]) if "flick" in z.files else 16; frames = []
from scipy import ndimage as nd
lab, n = nd.label(nd.binary_dilation(fire, iterations=1)); boxes = nd.find_objects(lab); yy, xx = np.mgrid[:H, :W]
for f in range(N):
    out = still.copy()
    for k, b in enumerate(boxes, 1):
        m = (lab == k) & fire; h = b[0].stop - b[0].start
        if m.sum() < 6: continue
        up = np.clip((b[0].stop - yy) / h, 0, 1); a = 2 * np.pi * f / N
        dx = np.rint((.4 + 1.5 * min(1, h / 20)) * up * np.sin(2 * a + yy * .75 + k * 2)).astype(int); dy = np.rint(.9 * up * np.sin(3 * a + xx * .9 + k)).astype(int)
        sy, sx = np.clip(yy + dy, 0, H - 1), np.clip(xx + dx, 0, W - 1); ok = m & m[sy, sx]; out[ok] = still[sy, sx][ok]
    lit = z["flick"][f][..., None] if "flick" in z.files else 1; bg_ = z["bg"] * lit; still_ = still * lit; out = out * lit      # light on the walls, from finish.py
    for j, v in enumerate(z["fl"]):
        x, y0, y1, h, w = (int(k) for k in v[:5]); s = np.s_[max(0, y0 - h - 4):y1 + 1, x - 4:x + 6]; out[s] = np.where(np.abs(z["bg"][s] - still[s]).max(-1, keepdims=True) > 10, bg_[s], still_[s]); focus.candle(out, x, y0, y1, h, w, v[5:], f // 2 + j * 3)
    frames.append(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)))
if N > 16:                                                          # a pixel only changes colour when the light has really moved, so flat areas do not blink
    A = np.array([np.asarray(g, float) for g in frames]); quiet = np.abs(A - still).max((0, 3)) < 4; A[:, quiet] = still[quiet]; frames = [Image.fromarray(a.astype(np.uint8)) for a in A]
# one palette for all frames, by pal.py: a plain median cut dulls the few bright fire colours
import os, subprocess, tempfile, cv2
t = tempfile.mkdtemp(); cv2.imwrite(t + "/a.png", np.vstack([np.asarray(g) for g in frames[::4]])[..., ::-1])
subprocess.run([sys.executable, os.path.dirname(os.path.abspath(__file__)) + "/pal.py", t + "/a.png", t + "/b.png", "255"], check=True)
P = np.unique(cv2.imread(t + "/b.png")[..., ::-1].reshape(-1, 3), axis=0); lab_ = lambda a: cv2.cvtColor((a[None].astype(np.float32) / 255), cv2.COLOR_RGB2LAB)[0] * (1, 2.5, 2.5)     # keep the hue: a lamp makes things lighter or darker, not another colour
from scipy.spatial import cKDTree
tree = cKDTree(lab_(P)); q = []
for g in frames:
    im = Image.fromarray(tree.query(lab_(np.asarray(g).reshape(-1, 3)))[1].astype(np.uint8).reshape(H, W)); im.putpalette(P.astype(np.uint8).tobytes()); q.append(im.resize((W * 4, H * 4), 0))
q[0].save(sys.argv[3], save_all=True, append_images=q[1:], duration=95, loop=0)

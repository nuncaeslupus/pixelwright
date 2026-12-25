"""A quiet square in an old town by day, built by code with Blender (bpy). Units: metres.

Every element has its place, so that none hides another.
Camera: eyes at 1.6 m, level, horizon on row 108 of 180, 368 px focal, two screens wide (640 px).
Run it with `pw scene maps square`. Each thing says its role, group and importance where it is made.
"""

import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector, noise

R = random.Random(38)
noise.seed_set(38)
S = bpy.context.scene
K = 1.6  # how much farther everything stands than with a 230 px lens: same picture, no wide-angle stretch
PX = 230.0 * K  # game pixels per metre, one metre from the camera

COLOURS = {
    "stone": "c9b48e", "stone_warm": "d6b98a", "stone_grey": "b3a78f", "stone_dark": "a08d6e",
    "brown": "a88a66", "brown_light": "b89b74", "brown_dark": "8f7457", "plaster": "d9ccb0",
    "scar": "84725a", "carved": "d3bf98", "statue": "ddd2b8", "mortar": "6d6152", "cobble": "9b938a", "cobble_dark": "868079",
    "slab": "aaa194", "fountain": "a9a498", "fountain_dark": "8d897f", "water": "5d9a83",
    "door_blue": "3f5a6b", "door_oak": "8a5a34", "iron": "2f3338", "pane": "e6dfc2", "window": "3a4650",
    "tile": "b5663f", "awning": "9c3b30", "awning_light": "e3d3ae", "bark": "5e5044", "leaf": "6f9a3c",
    "leaf_light": "93b84c", "leaf_dark": "4a7434", "wood": "9a6b3f", "pigeon": "7b8492", "red": "b5372c",
    "pot": "b0603c", "earth": "6b5540", "hollow": "2c2a2c", "chalk": "e5dcc6",
}  # fmt: skip


def linear(h):
    c = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x < 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c) + (1.0,)


def material(name, colour):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = linear(colour)
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = linear(colour)
    return m


M = {name: material(name, colour) for name, colour in COLOURS.items()}
COUNT = {}
FRAME = [Matrix.Identity(4)]  # where the wall being built stands: x along it, y into it, z up


# --- shapes -----------------------------------------------------------------------------


def add(bm, mat, name, role, at=(0, 0, 0), turn=None, group="", smooth=False, **says):
    COUNT[name] = COUNT.get(name, 0) + 1
    me = bpy.data.meshes.new(name)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = smooth
    o = bpy.data.objects.new(f"{name}.{COUNT[name]:03d}", me)
    me.materials.append(M[mat])
    o.matrix_world = FRAME[0] @ Matrix.Translation(at) @ (turn.to_4x4() if turn else Matrix.Identity(4))
    o["role"], o["group"] = role, group
    if "axis" in says:
        a = says["axis"]
        says["axis"] = [*(FRAME[0] @ Vector(a[:3])), *(FRAME[0] @ Vector(a[3:]))]
    for key, value in says.items():
        o[key] = value
    S.collection.objects.link(o)
    return o


def turned(x=0.0, y=0.0, z=0.0):
    return Matrix.Rotation(z, 3, "Z") @ Matrix.Rotation(y, 3, "Y") @ Matrix.Rotation(x, 3, "X")


def box(at, size, mat, name, role, turn=None, bevel=0.015, rough=0.0, cuts=0, **says):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        v.co = Vector(v.co[i] * size[i] for i in range(3))
    if cuts:
        long = max(range(3), key=lambda i: size[i])
        edges = [e for e in bm.edges if abs((e.verts[0].co - e.verts[1].co)[long]) > 0.9 * size[long]]
        bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts)
    if bevel:
        sharp = [e for e in bm.edges if e.calc_face_angle(0) > 0.5]
        bmesh.ops.bevel(bm, geom=sharp, offset=min(bevel, min(size) * 0.3), segments=1, affect="EDGES")
    if rough:
        off = Vector((R.random() * 99, R.random() * 99, R.random() * 99))
        for v in bm.verts:
            v.co += noise.noise_vector(v.co * 3 + off) * rough
    return add(bm, mat, name, role, at, turn, **says)


def beam(a, b, w, h, mat, name, role="thin", rough=0.01, **says):
    """A timber or a bar from a to b; w across, h upwards."""
    a, b = Vector(a), Vector(b)
    d = b - a
    x = d.normalized()
    up = Vector((0, 0, 1)) if abs(x.z) < 0.95 else Vector((0, 1, 0))
    y = up.cross(x).normalized()
    turn = Matrix((x, y, x.cross(y))).transposed()
    return box((a + b) / 2, (d.length, w, h), mat, name, role, turn, 0.02, rough,
               max(1, int(d.length / 0.5)), axis=[*a, *b], width=[w, h], **says)  # fmt: skip


def lathe(profile, at, mat, name, role="prop", turn=None, sides=14, smooth=True, **says):
    bm = bmesh.new()
    rings = [
        [bm.verts.new((r * math.cos(2 * math.pi * i / sides), r * math.sin(2 * math.pi * i / sides), z))
         for i in range(sides)]
        for r, z in profile
    ]  # fmt: skip
    for low, high in zip(rings, rings[1:]):
        for i in range(sides):
            j = (i + 1) % sides
            bm.faces.new((low[i], low[j], high[j], high[i]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    return add(bm, mat, name, role, at, turn, smooth=smooth, round=sides > 6, **says)


def rod(a, b, r, mat, name, role="thin", **says):
    a, b = Vector(a), Vector(b)
    d = b - a
    return lathe([(r, 0), (r, d.length)], a, mat, name, role, d.to_track_quat("Z", "Y").to_matrix(), 8,
                 axis=[*a, *b], width=[2 * r, 2 * r], **says)  # fmt: skip


def outline(points, y0, y1, mat, name, role, bevel=0.0, **says):
    """An x, z outline from y0 to y1."""
    bm = bmesh.new()
    face = bm.faces.new([bm.verts.new((x, y0, z)) for x, z in points])
    out = bmesh.ops.extrude_face_region(bm, geom=[face])
    for v in out["geom"]:
        if isinstance(v, bmesh.types.BMVert):
            v.co.y = y1
    if bevel:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=1, affect="EDGES")
    return add(bm, mat, name, role, **says)


def blob(at, size, mat, name, role="plain", rough=0.25, turn=None, smooth=True, **says):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1)
    off = Vector((R.random() * 99, R.random() * 99, R.random() * 99))
    for v in bm.verts:
        v.co *= 1 + rough * noise.noise(v.co * 1.7 + off)
        v.co = Vector(v.co[i] * size[i] for i in range(3))
    return add(bm, mat, name, role, at, turn, smooth=smooth, **says)


# --- walls of stones --------------------------------------------------------------------


def masonry(place, u0, u1, z0, z1, holes=(), high=0.34, wide=0.62):
    """Courses of stones from u0 to u1. A hole is (z0, z1, f), and f(z) gives where it starts and ends."""
    edges = sorted({z0, z1, *(z for h in holes for z in h[:2] if z0 < z < z1)})
    row = 0
    for low, top in zip(edges, edges[1:]):
        n = max(1, round((top - low) / high))
        cuts = [low + (top - low) * (i + (R.uniform(-0.14, 0.14) if 0 < i < n else 0)) / n for i in range(n + 1)]
        for a, b in zip(cuts, cuts[1:]):
            free = [(u0, u1)]
            for h0, h1, f in holes:
                if h0 < (a + b) / 2 < h1:
                    left, right = f(a)
                    free = [part for p, q in free for part in ((p, min(q, left)), (max(p, right), q))
                            if part[1] - part[0] > 0.06]  # fmt: skip
            for p, q in free:
                u, first = p, True
                while u < q - 0.03:
                    w = wide * R.uniform(0.65, 1.4) * (0.55 if first and row % 2 else 1)
                    first = False
                    if q - u - w < 0.2:
                        w = q - u
                    place(u + w / 2, (a + b) / 2, w - 0.03, b - a - 0.03)
                    u += w
            row += 1


# --- walls with doors, windows and scars ---------------------------------------------------


def stand(a, b=None):
    """Build from here on along the wall from a to b, seen from the square; with nothing, in the open."""
    if b is None:
        FRAME[0] = Matrix.Translation((*a, 0))
        return 0.0
    d = Vector((b[0] - a[0], b[1] - a[1], 0))
    x = d.normalized()
    FRAME[0] = Matrix.Translation((*a, 0)) @ Matrix((x, (-x.y, x.x, 0), (0, 0, 1))).transposed().to_4x4()
    return d.length


def scars(n, length, high, keep, big=0.36):
    """What a bomb left: holes, bigger and closer together the lower they are."""
    out = []
    while len(out) < n:
        u, t = R.uniform(0.1, length - 0.1), R.random() ** 1.8
        z, r = 0.1 + t * high, (big * (1 - t) ** 1.3 + 0.09) * R.uniform(0.5, 1.0)
        if any(a - r < u < b + r and c - r < z < d + r for a, b, c, d in keep):
            continue
        out.append((u, z, r, min(0.17, r * 0.62)))
    return out


def dressed(tones, holes=(), rough=0.012, role="stone", flat=None):
    """A stone with a flat face, where the scars go across from one stone to the next. With the role "plain" its
    painted face stays as it is, flat and with its scars; with "stone" it gets a round face and a joint.
    flat: u0, u1, z: the stones behind something with holes, such as a wheel, that must stay as painted."""

    def place(u, z, w, h):
        near = [s for s in holes if abs(s[0] - u) < w / 2 + s[2] and abs(s[1] - z) < h / 2 + s[2]]
        step = 0.06 if near else 0.3
        nu, nz = max(2, round(w / step)), max(2, round(h / step))
        out, off = R.uniform(-0.018, 0.018), Vector((R.random() * 99, 0, 0))
        bm, grid = bmesh.new(), []
        us = [0, 0.03, *(0.03 + (w - 0.06) * i / nu for i in range(1, nu)), w - 0.03, w]
        zs = [0, 0.03, *(0.03 + (h - 0.06) * j / nz for j in range(1, nz)), h - 0.03, h]
        for j in range(nz + 3):
            row = []
            for i in range(nu + 3):
                x, y = u - w / 2 + us[i], z - h / 2 + zs[j]
                deep = out + (0.025 if i in (0, nu + 2) or j in (0, nz + 2) else 0)
                deep += noise.noise(Vector((x * 2, y * 2, 0)) + off) * rough
                for a, b, r, d in near:
                    q = math.hypot(x - a, y - b) / (r * (1 + 0.35 * noise.noise(Vector((x * 5, y * 5, a)))))
                    if q < 1:
                        deep = max(deep, d * min(1, 2.2 * (1 - q)) + out)
                row.append(bm.verts.new((x, deep, y)))
            grid.append(row)
        for p, q in zip(grid, grid[1:]):
            for i in range(nu + 2):
                face = bm.faces.new((p[i], p[i + 1], q[i + 1], q[i]))
                face.material_index = int(sum(v.co.y for v in face.verts) / 4 > out + 0.045)
        rim = [e for e in bm.edges if e.is_boundary]
        for v in bmesh.ops.extrude_edge_only(bm, edges=rim)["geom"]:
            if isinstance(v, bmesh.types.BMVert):
                v.co.y = 0.27
        kind = "plain" if flat and flat[0] < u < flat[1] and z < flat[2] else role
        o = add(bm, R.choice(tones), "wall stone", kind, group="wall")
        o.data.materials.append(M["scar"])  # inside a hole the stone is rough and darker

    return place


def gap(q):
    return q[2], q[3], lambda z: (q[0], q[1])


def frame(q, mat="stone_warm", t=0.2, sill=True, group="", out=0.07):
    """Jambs, lintel and sill round an opening u0, u1, z0, z1."""
    a, b, c, d = q
    for x in (a - t / 2, b + t / 2):
        box((x, 0.12 - out, (c + d) / 2), (t, 0.3, d - c), mat, "jamb", "plain", None, 0.02, 0, group=group)
    box(((a + b) / 2, 0.12 - out, d + t / 2), (b - a + 2 * t, 0.3, t), mat, "lintel", "plain", None, 0.02, 0, group=group)
    if sill:
        box(((a + b) / 2, 0.08 - out, c - 0.06), (b - a + 2 * t + 0.1, 0.36, 0.13), mat, "window sill", "slab", None,
            0.02, 0, group=group)  # fmt: skip


def window(q, bars=1, **says):
    a, b, c, d = q
    frame(q, **says)
    box(((a + b) / 2, 0.25, (c + d) / 2), (b - a, 0.04, d - c), "window", "window pane", "wall", bevel=0)
    for i in range(1, bars + 1):
        x = a + (b - a) * i / (bars + 1)
        box((x, 0.2, (c + d) / 2), (0.09, 0.06, d - c), "wood", "window bar", "plain", None, 0.01, 0)
    box(((a + b) / 2, 0.2, c + (d - c) * 0.6), (b - a, 0.06, 0.09), "wood", "window bar", "plain", None, 0.01, 0)


def door(q, name, leaves=1, mat="door_blue", panels=(0.1, 0.42, 0.5, 0.94), **says):
    """Flat leaves with raised panels, on the ground."""
    a, b, c, d = q
    g = {"group": name, "use": "door"}
    w = (b - a) / leaves
    box(((a + b) / 2, 0.27, (c + d) / 2), (b - a, 0.02, d - c), "hollow", "door gap", "joint", bevel=0)
    for i in range(leaves):
        x = a + w * (i + 0.5)
        box((x, 0.21, (c + d) / 2), (w - 0.05, 0.07, d - c - 0.04), mat, "door leaf", "plain", None, 0.012, 0, **g)
        for lo, hi in zip(panels[::2], panels[1::2]):
            box((x, 0.16, c + (d - c) * (lo + hi) / 2), (w * 0.68, 0.05, (d - c) * (hi - lo) * 0.9), mat, "door panel",
                "plain", None, 0.025, 0, **g)  # fmt: skip
    if says.get("ring", True):
        blob((b - w - 0.12 if leaves > 1 else b - 0.16, 0.12, c + 1.05), (0.06, 0.05, 0.06), "iron", "door knob", "prop", 0, **g)


def lantern(u, z, n, out=0.75, big=1.0):
    """The old street lamps: a glass box with a roof, on an iron bracket."""
    g = {"group": f"lantern.{n}", "importance": 0.0}
    y = -out
    box((u, -0.02, z - 0.1), (0.14, 0.05, 0.6), "iron", "lamp plate", "plain", None, 0.01, 0, **g)
    beam((u, 0, z - 0.3), (u, y, z - 0.12), 0.09, 0.09, "iron", "lamp bracket", "plain", 0, **g)
    beam((u, 0, z + 0.08), (u, y * 0.55, z - 0.2), 0.08, 0.08, "iron", "lamp bracket", "plain", 0, **g)
    turn = turned(z=math.pi / 4)
    k = big
    lathe([(0.1 * k, 0), (0.1 * k, 0.06 * k)], (u, y, z - 0.12), "iron", "lamp foot", "plain", turn, 4, False, **g)
    lathe([(0.155 * k, 0), (0.28 * k, 0.5 * k)], (u, y, z - 0.06 * k), "pane", "lamp glass", "plain", turn, 4, False, **g)
    lathe([(0.325 * k, 0), (0.315 * k, 0.05 * k), (0.12 * k, 0.24 * k), (0.12 * k, 0.31 * k), (0.04 * k, 0.4 * k)],
          (u, y, z + 0.44 * k), "iron", "lamp roof", "plain", turn, 4, False, **g)  # fmt: skip
    for a in (math.pi / 4 + i * math.pi / 2 for i in range(4)):
        lo = Vector((u + 0.155 * k * math.cos(a), y + 0.155 * k * math.sin(a), z - 0.06 * k))
        hi = Vector((u + 0.28 * k * math.cos(a), y + 0.28 * k * math.sin(a), z + 0.44 * k))
        beam(lo, hi, 0.05, 0.05, "iron", "lamp edge", "plain", 0, **g)


def core(length, high, holes=(), y=0.42):
    """What is behind the stones, with the passages left open: u0, u1, top."""
    u = 0.0
    for a, b, top in [*holes, (length, length, 0)]:
        if a - u > 0.01:
            box(((u + a) / 2, y, high / 2), (a - u, 0.28, high), "mortar", "core", "joint", bevel=0)
        if b > a:
            box(((a + b) / 2, y, (top + high) / 2), (b - a, 0.28, high - top), "mortar", "core", "joint", bevel=0)
        u = b


def eaves(length, z, u0=0.0):
    """Roof tiles over a cornice."""
    box(((u0 + length) / 2, -0.1, z), (length - u0, 0.5, 0.16), "carved", "cornice", "slab", None, 0.03, 0, group="eaves")
    u = u0 + 0.14
    while u < length:
        rod((u, -0.42, z + 0.13), (u, 2.6, z + 1.05), 0.12, "tile", "roof tile", "plain", group="roof")
        u += 0.29
    box(((u0 + length) / 2, 1.2, z + 0.55), (length - u0, 3.2, 0.06), "tile", "roof", "plain", turned(0.29), 0, 0, group="roof")


def leaves(at, size, group, hang=0.0, long=0.2, many=230):
    """A mass of leaves: solid in the middle, loose at its rim, with sprays that hang."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1)
    off = Vector((R.random() * 99, R.random() * 99, 0))
    size = Vector(size)
    for v in bm.verts:
        v.co *= 0.72 * (1 + 0.45 * noise.noise(v.co * 1.6 + off))
        v.co = Vector(v.co[i] * size[i] for i in range(3))

    def leaf(p, long):
        a, b = R.uniform(0, 2 * math.pi), R.uniform(-1.1, 0.3)
        d = Vector((math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)))
        s = d.cross(Vector((R.uniform(-1, 1), R.uniform(-1, 1), 1))).normalized() * long * 0.3
        d *= long / 2
        bm.faces.new([bm.verts.new(p + q) for q in (-d, s, d, -s)])

    for _ in range(int(many * size.x * size.y)):
        p = Vector((R.gauss(0, 1), R.gauss(0, 1), R.gauss(0, 1))).normalized() * R.uniform(0.7, 1.08)
        leaf(Vector(p[i] * size[i] for i in range(3)), long * R.uniform(0.75, 1.3))
    for _ in range(int(hang)):
        a, r = R.uniform(0, 2 * math.pi), R.uniform(0.2, 0.9)
        x, y, low = math.cos(a) * r * size.x, math.sin(a) * r * size.y, R.uniform(0.5, 1.15)
        for k in range(int(low * 14)):
            t = k / 14
            leaf(Vector((x + 0.12 * t, y, -size.z * 0.55 - t)), 0.2 * (1.1 - 0.5 * t / low))
    add(bm, R.choice(["leaf", "leaf", "leaf_light", "leaf_dark"]), "leaves", "plain", at, group=group)


CHURCH = ["stone", "stone", "stone_warm", "stone_grey"]
BROWN = ["brown", "brown", "brown_light", "brown_dark"]

# the four sides of the square that the picture shows, from left to right
WEST, CORNER = (-23.3, 3.0 * K), (-22.0, 21.0 * K)
HOUSE, ARCH = (-3.0, 21.0 * K), (4.1, 20.5 * K)
EAST, NEAR = (9.4, 19.3 * K), (15.0, 2.7 * K)



def corner(p, z, mat="mortar", r=0.3):
    """What closes the joint between two walls."""
    stand(p)
    lathe([(r, -0.1), (r, z)], (0, 0, 0), mat, "corner", "joint", sides=8, smooth=False)


corner((CORNER[0] - 0.28, CORNER[1] + 0.33), 12.6)
corner((HOUSE[0] + 0.05, HOUSE[1] + 0.36), 8.4)
corner((ARCH[0] + 0.08, ARCH[1] + 0.36), 7.9)
corner((EAST[0] + 0.33, EAST[1] + 0.22), 10.6)

# --- the church -----------------------------------------------------------------------------

L, H, D = stand(CORNER, HOUSE), 12.6, 9.0  # D: the middle of the door
SLIM = 0.84  # the portal is slender
DOOR = (D - 1.25 * SLIM, D + 1.25 * SLIM, 0.0, 4.2)
SIDE = [(D - 6.75, D - 5.85, 0, 2.3), (D + 6.05, D + 6.95, 0, 2.3)]
HIGH = [(D - 6.55, D - 5.75, 6.6, 7.8), (D + 6.05, D + 6.85, 6.6, 7.8)]
NICHE_Z = 6.95
keep = [(D - 2.65, D + 2.65, 0, 10.4), *SIDE, *[(a - 0.3, b + 0.3, c - 0.3, d + 0.3) for a, b, c, d in HIGH]]
HOLES = scars(420, L, 6.2, keep)
masonry(dressed(CHURCH, HOLES, role="plain"), 0, L, 0, H, [gap(q) for q in (DOOR, *SIDE, *HIGH)], high=0.56, wide=0.95)
core(L, H)
door(DOOR, "church door", 2, panels=(0.05, 0.4, 0.45, 0.78, 0.83, 0.97))
for i, q in enumerate(SIDE, 1):
    door(q, f"side door.{i}", panels=(0.08, 0.92))
for q in HIGH:
    window(q)

FRAME[0] = FRAME[0] @ Matrix.Translation((D, 0, 0)) @ Matrix.Diagonal((SLIM, 1, 1, 1)) @ Matrix.Translation((-D, 0, 0))
G = {"group": "church portal"}
C = "carved"


def pair(x, y, z, size, name, **says):
    for s in (-1, 1):
        box((D + s * x, y, z), size, C, name, "plain", None, 0.025, 0, **{**G, **says})


pair(2.02, 0.0, 0.3, (1.2, 0.62, 0.6), "pillar foot")
pair(2.2, 0.0, 2.35, (0.62, 0.5, 3.5), "pillar")
pair(1.55, 0.06, 2.25, (0.5, 0.36, 4.5), "door jamb")
pair(2.2, -0.04, 4.2, (0.76, 0.62, 0.24), "pillar head")
box((D, 0.05, 4.38), (3.4, 0.36, 0.36), C, "door lintel", "plain", None, 0.03, 0, **G)
box((D, -0.05, 4.68), (5.1, 0.62, 0.26), C, "frieze", "plain", None, 0.03, 0, **G)
pair(1.95, -0.14, 4.92, (1.3, 0.86, 0.2), "cornice")  # broken in the middle, by the arch
N, Z = 9, 4.86
for i in range(N):  # the curved pediment
    a0, a1 = math.pi * i / N, math.pi * (i + 1) / N
    outline([(D + q * math.cos(a), Z + q * 0.98 * math.sin(a)) for q, a in ((1.0, a0), (1.36, a0), (1.36, a1), (1.0, a1))],
            -0.42, 0.1, C, "pediment", "plain", 0.02, **G)  # fmt: skip
outline([(D + math.cos(math.pi * i / 12), Z + 0.98 * math.sin(math.pi * i / 12)) for i in range(13)], -0.08, 0.1,
        "stone_grey", "pediment field", "plain", **G)  # fmt: skip
shield = [(-0.36, 0.78), (0.36, 0.78), (0.38, 0.4), (0.2, 0.14), (0, 0.02), (-0.2, 0.14), (-0.38, 0.4)]
outline([(D + x, Z + 0.08 + z * 0.95) for x, z in shield], -0.26, 0.0, "statue", "coat of arms", "prop", 0.03, **G)
box((D, -0.12, 6.36), (4.7, 0.62, 0.24), C, "upper frieze", "plain", None, 0.03, 0, **G)
box((D, -0.2, 6.6), (5.0, 0.84, 0.2), C, "upper cornice", "slab", None, 0.03, 0, **G)
pair(1.75, 0.05, 5.65, (0.5, 0.34, 1.25), "upper pillar")

# the niche of the saint
NW, NS = 0.62, NICHE_Z + 1.75  # half its width, where its arch starts
box((D, -0.1, 6.82), (2.9, 0.6, 0.26), C, "niche foot", "plain", None, 0.03, 0, **G)
pair(0.92, -0.08, NICHE_Z + 0.88, (0.42, 0.5, 1.75), "niche pillar")
pair(0.95, -0.12, NS + 0.06, (0.6, 0.62, 0.16), "niche head")
for i in range(9):
    a0, a1 = math.pi * i / 9, math.pi * (i + 1) / 9
    outline([(D + q * math.cos(a), NS + 0.12 + q * math.sin(a)) for q, a in ((NW, a0), (1.06, a0), (1.06, a1), (NW, a1))],
            -0.36, 0.1, C, "niche arch", "plain", 0.02, **G)  # fmt: skip
box((D, 0.02, NICHE_Z + 1.2), (2 * NW + 0.1, 0.06, 2.6), "stone_dark", "niche back", "wall", None, 0, 0, **G)
blob((D, -0.2, NS + 1.3), (0.2, 0.16, 0.24), C, "niche crest", "prop", 0.1, **G)
says = {"group": "saint", "importance": 0.7}
lathe([(0.36, 0), (0.37, 0.1), (0.3, 0.5), (0.27, 0.95), (0.33, 1.3), (0.27, 1.5), (0.1, 1.6)], (D, -0.24, NICHE_Z),
      "statue", "robe", "prop", **says)  # fmt: skip
blob((D + 0.03, -0.27, NICHE_Z + 1.76), (0.15, 0.16, 0.19), "statue", "head", "prop", 0.05, **says)
beam((D - 0.3, -0.34, NICHE_Z + 1.36), (D + 0.12, -0.56, NICHE_Z + 1.0), 0.15, 0.17, "statue", "arm", "plain", 0.01, **says)
box((D + 0.2, -0.52, NICHE_Z + 1.06), (0.26, 0.1, 0.34), "statue", "book", "prop", turned(0.2, 0.2), 0.01, 0, **says)
beam((D - 0.16, -0.5, NICHE_Z + 0.05), (D + 0.2, -0.46, NICHE_Z + 0.95), 0.1, 0.14, "statue", "fold", "plain", 0.01, **says)
for i, s in enumerate((-1, 1), 1):  # a stone vase on each side, and the scroll that joins it to the niche
    lathe([(0.24, 0), (0.24, 0.16), (0.1, 0.26), (0.28, 0.55), (0.3, 0.78), (0.16, 1.0), (0.2, 1.08), (0.07, 1.3), (0.12, 1.42),
           (0.02, 1.62)], (D + s * 2.05, -0.16, 6.7), C, "stone vase", "prop", group=f"stone vase.{i}")  # fmt: skip
    curl = [(1.1, 6.9), (1.78, 6.9), (1.74, 7.12), (1.46, 7.3), (1.3, 7.62), (1.24, 8.05), (1.1, 8.2)]
    outline([(D + s * x, z) for x, z in curl], -0.12, 0.1, C, "scroll", "plain", 0.02, **G)
stand(CORNER, HOUSE)
lantern(D - 3.75, 3.9, 1)
lantern(D + 3.75, 3.9, 2)

# --- the left side, in the shade ----------------------------------------------------------------

W = stand(WEST, CORNER)
GATE = (W - 2.75 * K - 0.95, W - 2.75 * K + 0.95, 0, 3.1)
LEFT = [(W - 4.15 * K - 0.5, W - 4.15 * K + 0.5, 5.3, 7.0), (W - 1.12 * K - 0.45, W - 1.12 * K + 0.45, 5.4, 6.8),
        (W - 1.12 * K - 0.45, W - 1.12 * K + 0.45, 8.6, 10.0), (W - 4.15 * K - 0.5, W - 4.15 * K + 0.5, 8.6, 10.1)]
masonry(dressed(BROWN, scars(60, W, 3.4, [(GATE[0] - 0.7, GATE[1] + 0.7, 0, 4.4)])), W - 9 * K, W, 0, 12.4,
        [gap(q) for q in (GATE, *LEFT)], high=0.42, wide=0.85)  # fmt: skip
core(W, 12.4)
door(GATE, "left door", 2)
m, g = (GATE[0] + GATE[1]) / 2, {"group": "left portal"}
frame(GATE, C, 0.34, False, "left portal", 0.12)
box((m, -0.12, 3.62), (3.2, 0.6, 0.18), C, "cornice", "slab", None, 0.03, 0, **g)
outline([(m - 1.55, 3.72), (m + 1.55, 3.72), (m, 4.55)], -0.3, 0.1, C, "gable", "plain", 0.03, **g)
for q in LEFT:
    window(q)
lantern(W - 1.2 * K, 3.7, 3)

# --- the white house, straight ahead ------------------------------------------------------------

L2 = stand(HOUSE, ARCH)
SHOP = (4.85, 6.05, 0, 2.6)
FRONT = [(1.0, 2.0, 5.0, 6.7), (4.95, 5.95, 5.0, 6.7), (0.75, 1.5, 1.2, 2.4)]
masonry(dressed(["plaster", "plaster", "stone", "stone_warm"], scars(46, L2, 3.4, [(q[0] - 0.4, q[1] + 0.4, q[2] - 0.4, q[3] + 0.5) for q in (SHOP, *FRONT)], 0.28), role="plain"),
        0, L2, 0, 7.9, [gap(q) for q in (SHOP, *FRONT)], high=0.56, wide=1.05)  # fmt: skip
core(L2, 7.9)
door(SHOP, "museum door", 2, "door_oak", (0.06, 0.45, 0.52, 0.94))
frame(SHOP, C, 0.24, False, "museum portal", 0.1)
box((5.45, -0.08, 2.94), (2.1, 0.5, 0.16), C, "cornice", "slab", None, 0.03, 0, group="museum portal")
for q in FRONT:
    window(q)
eaves(L2 + 0.2, 7.95, -0.05)

# --- the arch -----------------------------------------------------------------------------------

L3 = stand(ARCH, EAST)
A, AR, AS = 2.75, 1.7, 2.15  # its middle, its radius, where it starts to curve
AT = 0.42


def arch_hole(z):
    r = AR + AT - 0.1
    half = r if z < AS else math.sqrt(max(r * r - (z - AS) ** 2, 0.0))
    return A - half, A + half


OVER = (2.3, 3.2, 5.0, 6.6)
masonry(dressed(BROWN), 0, L3, 0, 7.9, [(0, AS, arch_hole), (AS, AS + AR + AT - 0.1, arch_hole), gap(OVER)], high=0.42, wide=0.8)
core(L3, 7.9, [(A - AR - 0.3, A + AR + 0.3, AS + AR + 0.3)])
window(OVER)
z = 0.0
for k, h in enumerate((0.55, 0.5, 0.58, 0.52)):
    for s in (-1, 1):
        w = AT * (1.35 if (k + (s > 0)) % 2 else 1.0)
        box((A + s * (AR + w / 2), 0.17, z + h / 2), (w, 0.6, h - 0.03), "stone", "arch jamb", "stone", None, 0.035, 0.012,
            group="arch")  # fmt: skip
    z += h
N = 13
for i in range(N):
    a0, a1 = math.pi * i / N + 0.012, math.pi * (i + 1) / N - 0.012
    r = AR + AT * (1.3 if i == N // 2 else 1.0)
    outline([(A + q * math.cos(a), AS + q * math.sin(a)) for q, a in ((AR, a0), (r, a0), (r, a1), (AR, a1))],
            -0.14, 0.46, "stone_warm" if i % 2 else "stone", "voussoir", "stone", 0.025, group="arch")  # fmt: skip
for s in (-1, 1):  # behind the shoulders of the arch
    curve = [(A + s * (AR + 0.06) * math.sin(math.pi * i / 16), AS + (AR + 0.06) * math.cos(math.pi * i / 16)) for i in range(9)]
    outline([*curve, (A + s * (AR + 0.45), AS), (A + s * (AR + 0.45), AS + AR + 0.45), (A, AS + AR + 0.45)], 0.25, 0.5, "mortar",
            "core", "joint")  # fmt: skip
eaves(L3 + 0.1, 7.95)

# the passage: it turns to the right, so that only half of its way out shows
arch_frame = FRAME[0].copy()
TURN = math.atan2((ARCH[1] - EAST[1]), EAST[0] - ARCH[0]) - math.atan(math.tan(math.radians(36.8)) / K)
LONG = 5.0 * K
FRAME[0] = arch_frame @ Matrix.Translation((A, 0.5, 0)) @ Matrix.Rotation(TURN, 4, "Z")
tunnel = FRAME[0].copy()
for s in (-1, 1):
    side = tunnel @ Matrix.Translation((s * (AR + 0.1), 0 if s < 0 else LONG, 0)) @ Matrix.Rotation(-s * math.pi / 2, 4, "Z")
    FRAME[0] = side if s < 0 else side
    start, end = (0.0, LONG) if s < 0 else (0.0, LONG - 1.5 * K)  # the right one starts behind the front
    masonry(dressed(["brown_dark", "brown"]), start, end, 0, 3.75, high=0.42, wide=0.8)
    box(((start + end) / 2, 0.36, 2.0), (end - start, 0.2, 4.2), "mortar", "core", "joint", bevel=0)
FRAME[0] = tunnel
box((0, LONG / 2 + 0.9, 4.05), (2 * AR + 0.6, LONG - 0.6, 0.12), "mortar", "ceiling", "joint", bevel=0)
for i in range(6):
    y = 0.5 + i * 0.84 * K
    beam((-AR - 0.1, y, 3.85), (min(AR + 0.1, 0.3 + 2.0 * y / K), y, 3.85), 0.2, 0.24, "door_oak", "passage beam", "plain", 0.01)
for i in range(9):  # the arch at the far end
    a0, a1 = math.pi * i / 9 + 0.015, math.pi * (i + 1) / 9 - 0.015
    outline([(q * math.cos(a), 2.0 + q * math.sin(a)) for q, a in ((1.4, a0), (2.4, a0), (2.4, a1), (1.4, a1))], LONG - 0.1,
            LONG + 0.35, "brown_light", "voussoir", "stone", 0.02, group="far arch")  # fmt: skip
for s in (-1, 1):
    for k in range(4):
        box((s * 1.72, LONG + 0.12, 0.25 + k * 0.5), (0.62, 0.45, 0.47), "brown_light", "arch jamb", "stone", None, 0.03, 0.01,
            group="far arch")  # fmt: skip
for s in (-1, 1):
    box((s * 2.4, LONG + 0.16, 2.2), (1.86, 0.3, 4.4), "brown_dark", "passage end", "wall", None, 0, 0)
box((0, LONG + 0.2, 4.75), (4.9, 0.3, 1.0), "brown_dark", "passage end", "wall", None, 0, 0)
FRAME[0] = tunnel @ Matrix.Translation((-3.2, LONG + 4.2 * K, 0))  # the sunny house of the next street
masonry(dressed(["stone", "stone_warm", "plaster"]), 0, 7.5, 0, 5.5, high=0.45, wide=0.95)
core(7.5, 5.5)

# --- the right side: a bar, a balcony -----------------------------------------------------------------

L4 = stand(EAST, NEAR)


def along(u, w):
    """From u, measured with the 230 px lens, to both sides of a thing w wide."""
    return u * EK - w / 2, u * EK + w / 2


EK = L4 / 17.52
SMALL = (*along(1.4, 1.0), 0, 2.3)
GRILLE = (*along(2.95, 0.95), 1.25, 2.55)
BAR = (*along(5.65, 1.5), 0, 2.75)
SHOW = (BAR[1] + 0.35, BAR[1] + 3.85, 0.85, 2.75)
UP = [(*along(1.75, 1.05), 5.0, 6.8), (*along(5.5, 1.4), 4.55, 7.0), (*along(8.4, 1.4), 4.55, 7.0)]
masonry(dressed(BROWN, flat=(3.4, 7.0, 1.2)), 0, 12.0 * EK, 0, 10.6, [gap(q) for q in (SMALL, GRILLE, BAR, SHOW, *UP)], high=0.35, wide=0.66)
core(L4, 10.6)
door(SMALL, "small door", panels=(0.08, 0.92))
frame(SMALL, "brown_light", 0.2, False)
window(GRILLE, 2)
door(BAR, "bar door", 2, "door_oak", (0.05, 0.3, 0.36, 0.94))
frame(BAR, "door_oak", 0.13, False, "bar front")
frame(SHOW, "door_oak", 0.13, True, "bar front")
box(((SHOW[0] + SHOW[1]) / 2, 0.25, 1.75), (SHOW[1] - SHOW[0], 0.04, 1.8), "window", "shop window", "wall", bevel=0)
for i in range(1, 3):
    box((SHOW[0] + i * (SHOW[1] - SHOW[0]) / 3, 0.19, 1.75), (0.08, 0.06, 1.8), "door_oak", "window bar", "plain", None, 0.01, 0)
n = 11
A0, A1 = BAR[0] - 0.25, SHOW[1] + 0.3
for i in range(n):  # the awning, in stripes
    a, b = A0 + (A1 - A0) * i / n, A0 + (A1 - A0) * (i + 1) / n
    mat = "awning" if i % 2 == 0 else "awning_light"
    box(((a + b) / 2, -0.62, 3.24), (b - a, 1.42, 0.05), mat, "awning", "plain", turned(0.33), 0, 0, group="awning")
    box(((a + b) / 2, -1.29, 2.9), (b - a, 0.05, 0.24), mat, "awning edge", "plain", None, 0, 0, group="awning")
for q in UP[1:]:
    window(q, 1, sill=False)
window(UP[0])
B0, B1 = UP[1][0] - 0.75, UP[2][1] + 0.75
box(((B0 + B1) / 2, -0.45, 4.42), (B1 - B0 + 0.1, 1.1, 0.2), C, "balcony floor", "slab", None, 0.03, 0, group="balcony")
for u in (B0 + 0.4, (B0 + B1) / 2, B1 - 0.4):
    box((u, -0.25, 4.18), (0.2, 0.7, 0.3), C, "balcony bracket", "plain", None, 0.05, 0, group="balcony")
g = {"group": "balcony rail"}
beam((B0, -0.94, 5.5), (B1, -0.94, 5.5), 0.14, 0.14, "iron", "hand rail", "rail", 0, **g)
beam((B0, -0.94, 4.62), (B1, -0.94, 4.62), 0.14, 0.14, "iron", "low rail", "rail", 0, **g)
for i in range(17):
    u = B0 + 0.04 + i * (B1 - B0 - 0.08) / 16
    rod((u, -0.94, 4.55), (u, -0.94, 5.5), 0.055, "iron", "baluster", **g)
for i, u in enumerate((B0 + 0.35, (UP[1][1] + UP[2][0]) / 2, B1 - 0.35), 1):
    lathe([(0.14, 0), (0.2, 0.3), (0.22, 0.32)], (u, -0.6, 4.54), "pot", "flower pot", group=f"flower pot.{i}")
    leaves((u, -0.66, 5.02), (0.36, 0.3, 0.3), f"flower pot.{i}", 0, 0.13, 420)
    for k in range(4):
        blob((u - 0.24 + 0.16 * k, -0.98, 4.98 + 0.14 * (k % 2)), (0.05, 0.05, 0.05), "red", "flower", "prop", 0, group=f"flower pot.{i}")
lantern(A0 - 0.55, 3.6, 4)
lantern(max(A1, B1) + 0.45, 3.65, 5)


def wheel(at, r, group):
    bm = bmesh.new()
    n, m = 22, 6
    rings = [[bm.verts.new((math.cos(2 * math.pi * i / n) * (r + 0.06 * math.cos(2 * math.pi * j / m)), 0.06 * math.sin(2 * math.pi * j / m),
                            math.sin(2 * math.pi * i / n) * (r + 0.06 * math.cos(2 * math.pi * j / m)))) for j in range(m)] for i in range(n)]  # fmt: skip
    for i in range(n):
        for j in range(m):
            bm.faces.new((rings[i][j], rings[(i + 1) % n][j], rings[(i + 1) % n][(j + 1) % m], rings[i][(j + 1) % m]))
    add(bm, "iron", "tyre", "plain", at, turned(-0.12), group=group, smooth=True)


g = {"group": "bicycle"}  # it leans on the wall, along it
Y = -0.32
FRAME[0] = FRAME[0] @ Matrix.Translation((3.16 * EK - 3.16, 0, 0))
for u in (2.62, 3.70):
    wheel((u, Y, 0.35), 0.31, "bicycle")
crank, seat, neck = (3.12, Y + 0.02, 0.36), (2.99, Y + 0.1, 0.88), (3.52, Y + 0.1, 0.86)
for a, b in ((crank, seat), (crank, neck), (seat, neck), ((2.62, Y, 0.35), crank), ((2.62, Y, 0.35), seat), ((3.70, Y, 0.35), neck)):
    rod(a, b, 0.034, "red", "bicycle frame", "plain", **g)
box((2.95, Y + 0.12, 0.97), (0.28, 0.13, 0.08), "iron", "saddle", "plain", None, 0.02, 0, **g)
rod(neck, (3.50, Y + 0.12, 1.05), 0.03, "iron", "handlebar", "plain", **g)
rod((3.43, Y - 0.2, 1.05), (3.43, Y + 0.3, 1.05), 0.035, "iron", "handlebar", "plain", **g)


parts = [o for o in S.collection.objects if o["group"] == "bicycle"]  # one thing: no outline inside it
bpy.ops.object.select_all(action="DESELECT")
for o in parts:
    o.select_set(True)
bpy.context.view_layer.objects.active = next(o for o in parts if o.name.startswith("bicycle frame"))
bpy.ops.object.join()
for key in ("axis", "width", "round"):
    if key in bpy.context.object:
        del bpy.context.object[key]


def seat_at(x, y, turn, n):
    stand((x, y))
    FRAME[0] = FRAME[0] @ Matrix.Rotation(turn, 4, "Z")
    g = {"group": f"chair.{n}", "importance": 0.7}
    box((0, 0, 0.45), (0.46, 0.44, 0.07), "wood", "chair seat", "plain", None, 0.015, 0, **g)
    for sx in (-1, 1):
        beam((sx * 0.2, 0.2, 0), (sx * 0.2, 0.24, 0.92), 0.085, 0.085, "wood", "chair leg", "plain", 0, **g)
        beam((sx * 0.2, -0.19, 0), (sx * 0.2, -0.19, 0.44), 0.085, 0.085, "wood", "chair leg", "plain", 0, **g)
    for z in (0.66, 0.85):
        box((0, 0.24, z), (0.46, 0.06, 0.12), "wood", "chair back", "plain", None, 0.015, 0, **g)


for i, (x, y) in enumerate(((10.1, 11.9 * K), (10.3, 9.6 * K)), 1):
    stand((x, y))
    g = {"group": f"cafe table.{i}"}
    lathe([(0.42, 0), (0.42, 0.06)], (0, 0, 0.72), "statue", "table top", "slab", None, 18, **g)
    rod((0, 0, 0.04), (0, 0, 0.72), 0.05, "iron", "table leg", "plain", **g)
    lathe([(0.26, 0), (0.22, 0.05), (0.07, 0.09)], (0, 0, 0), "iron", "table foot", "prop", **g)
    seat_at(x - 0.78, y + 0.05, math.pi / 2 + 0.1, 2 * i - 1)
    seat_at(x + 0.78, y - 0.05, -math.pi / 2 + 0.15, 2 * i)

# --- the ground ---------------------------------------------------------------------------------------

FX, FY = -7.1, 13.7 * K  # the fountain
TREES = [(0.1, 9.1 * K, 0.34), (2.35, 13.7 * K, 0.27), (-8.45, 6.2 * K, 0.135)]  # and how thick each trunk is
stand((0, 0))
box((-3.5, 17 * K, -0.075), (52, 40 * K, 0.1), "mortar", "ground", "joint", bevel=0, floor=True)


def octagon(x, y):
    """How far a point is from the middle of the fountain, measured to the flat sides."""
    x, y = abs(x - FX), abs(y - FY)
    return max(x, y, (x + y) * math.sqrt(0.5))


def inside(x, y, rim=0.25):
    if y > (21.0 - 0.07 * max(0, x + 3)) * K + rim:
        return False
    west = WEST[0] + (CORNER[0] - WEST[0]) * (y - WEST[1]) / (CORNER[1] - WEST[1])
    east = EAST[0] + (NEAR[0] - EAST[0]) * (EAST[1] - y) / (EAST[1] - NEAR[1])
    return west - rim < x < east + rim


def paver(x, y, w, d, mat, name="cobble", turn=0.0, h=0.0):
    box((x, y, -0.05 + h + R.uniform(-0.006, 0.006)), (w - 0.035, d - 0.035, 0.1), mat, name, "paving", turned(z=turn), 0.016, 0.008,
        group="floor")  # fmt: skip


RING = 3.55  # flat slabs go round the step as far as this
y = 3.4 * K
while y < 21.2 * K:
    d = max(0.36, 1.7 * y * y / (1.6 * PX)) * R.uniform(0.92, 1.08)  # rows that can still be told apart far away
    x = -1.42 / K * (y + d) - R.random() * 0.6
    while x < 1.42 / K * (y + d):
        w = max(0.5, 0.055 / K * y) * R.uniform(0.8, 1.35)
        cx, cy = x + w / 2, y + d / 2
        near = min(math.hypot(cx - a, cy - b) - 1.9 * r for a, b, r in TREES)
        if inside(cx, cy) and octagon(cx, cy) > RING + 0.1 and near > 0.5:
            paver(cx, cy, w, d, R.choice(["cobble", "cobble", "cobble_dark", "slab"]))
        x += w
    y += d
for x in range(5):  # through the passage, to the street behind
    for k in range(7):
        if x > 2 and k < 4:
            continue
        FRAME[0] = tunnel
        paver(-1.2 + x * 1.2, k * 1.75 * K, 1.2, 1.75 * K, R.choice(["slab", "cobble"]), "passage slab")
stand((0, 0))


def ring(r0, r1, z0, z1, mat, name, role, parts=1, gapw=0.02, rough=0.01, **says):
    """Eight sides of stone, one of them straight towards us."""
    k = math.tan(math.pi / 8)
    for i in range(8):
        a = i * math.pi / 4
        turn = turned(z=a)
        for j in range(parts):
            t0, t1 = -1 + 2 * j / parts, -1 + 2 * (j + 1) / parts
            bm = bmesh.new()
            pts = [(t0 * k * r0 + gapw, -r0), (t0 * k * r1 + gapw, -r1), (t1 * k * r1 - gapw, -r1), (t1 * k * r0 - gapw, -r0)]
            face = bm.faces.new([bm.verts.new((x, y, z0)) for x, y in pts])
            for v in bmesh.ops.extrude_face_region(bm, geom=[face])["geom"]:
                if isinstance(v, bmesh.types.BMVert):
                    v.co.z = z1
            bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.022, segments=1, affect="EDGES")
            add(bm, R.choice(mat) if isinstance(mat, list) else mat, name, role, (FX, FY, 0), turn, **says)


g = {"group": "fountain", "importance": 0.6}
F = ["fountain", "fountain", "fountain_dark"]
ring(2.75, RING, -0.1, 0.02, ["slab", "slab", "cobble"], "flat slab", "paving", 3, group="floor", floor=True)
ring(1.8, 2.75, -0.05, 0.2, F, "fountain step", "step", 2, floor=True, **g)
for k in range(2):
    ring(1.52, 1.9, 0.2 + k * 0.3, 0.5 + k * 0.3, F, "fountain stone", "stone", 2 + k % 2, 0.012, **g)
ring(1.42, 2.0, 0.8, 0.98, "fountain", "fountain rim", "slab", 1, 0.006, **g)
at = (FX, FY, 0)
lathe([(1.62, 0.2), (1.62, 0.76)], at, "water", "fountain water", "plain", turned(z=math.pi / 8), 8, False, group="fountain water")
lathe([(0.34, 0.5), (0.34, 0.9), (0.24, 0.98), (0.2, 1.2), (0.24, 1.48), (0.3, 1.52)], at, "fountain", "fountain foot", "plain", **g)
lathe([(0.22, 1.5), (0.46, 1.6), (0.72, 1.76), (0.78, 1.84), (0.78, 1.95), (0.7, 1.95), (0.62, 1.88)], at, "fountain", "fountain cup", "plain",
      sides=20, **g)  # fmt: skip
for i in range(14):  # the ribs of the cup
    a = 2 * math.pi * (i + 0.5) / 14
    p = Vector((math.cos(a), math.sin(a), 0))
    beam(Vector(at) + p * 0.38 + Vector((0, 0, 1.57)), Vector(at) + p * 0.73 + Vector((0, 0, 1.78)), 0.08, 0.06, "fountain_dark",
         "cup rib", "plain", 0, **g)  # fmt: skip
lathe([(0.27, 1.88), (0.27, 1.98), (0.2, 2.04), (0.19, 2.62), (0.24, 2.65), (0.24, 2.72), (0.185, 2.75), (0.175, 3.12), (0.21, 3.16),
       (0.21, 3.2), (0.29, 3.34), (0.29, 3.42), (0.1, 3.5)], at, "fountain", "fountain pillar", "plain", sides=16, **g)  # fmt: skip
for i in range(4):  # four spouts
    a = i * math.pi / 2 + math.pi / 4
    p = Vector((math.cos(a), math.sin(a), 0))
    rod(Vector(at) + p * 0.18 + Vector((0, 0, 2.68)), Vector(at) + p * 0.42 + Vector((0, 0, 2.66)), 0.04, "iron", "spout", "plain", **g)

# --- the trees ------------------------------------------------------------------------------------------


def tube(points, radii, name, group, sides=18, rough=0.34):
    bm, rings, off = bmesh.new(), [], Vector((R.random() * 50, 0, 0))
    points = [Vector(p) for p in points]
    fine, wide = [], []
    for i in range(len(points) - 1):
        p0, p1, p2, p3 = (points[min(max(i + k, 0), len(points) - 1)] for k in (-1, 0, 1, 2))
        for j in range(6):
            t = j / 6
            fine.append(0.5 * ((2 * p1) + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (3 * p1 - p0 - 3 * p2 + p3) * t**3))
            wide.append(radii[i] + (radii[i + 1] - radii[i]) * t)
    fine.append(points[-1])
    wide.append(radii[-1])
    for i, (p, r) in enumerate(zip(fine, wide)):
        way = (fine[min(i + 1, len(fine) - 1)] - fine[max(i - 1, 0)]).normalized()
        x = way.cross(Vector((0, 1, 0.01))).normalized()
        y = way.cross(x)
        ring_ = []
        for k in range(sides):
            a = 2 * math.pi * k / sides
            q = r * (1 + rough * noise.noise(Vector((math.cos(a) * 2.6, math.sin(a) * 2.6, i * 0.1)) + off))
            ring_.append(bm.verts.new(p + (x * math.cos(a) + y * math.sin(a)) * q))
        rings.append(ring_)
    for low, high in zip(rings, rings[1:]):
        for k in range(sides):
            bm.faces.new((low[k], low[(k + 1) % sides], high[(k + 1) % sides], high[k]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    return add(bm, "bark", name, "plain", group=group, smooth=True, round=True)


def tree(n, limbs, crown):
    x, y, r = TREES[n]
    g = f"tree.{n + 1}"
    stand((x, y))
    lathe([(1.95 * r + 0.42, -0.1), (1.95 * r + 0.42, 0.03), (1.95 * r + 0.25, 0.04)], (0, 0, 0), "slab", "tree ring", "paving",
          sides=18, group="floor", floor=True)  # fmt: skip
    lathe([(1.95 * r + 0.24, -0.1), (1.95 * r + 0.24, 0.055)], (0, 0, 0), "earth", "tree earth", "paving", sides=18, group="floor")
    for points, radii in limbs:
        tube(points, [q * r for q in radii], "tree trunk" if points[0][2] < 0.1 else "branch", g)
    stand((0, 0))
    for cx, cy, cz, sx, sz, hang in crown:  # their depths are written for the 230 px lens
        leaves((cx, cy + y - y / K, cz), (sx, sx * 0.9, sz), "leaves", hang)


tree(0, [([(0.05, 0, -0.05), (0, 0, 0.35), (-0.12, 0, 1.6), (-0.3, 0, 3.0), (-0.42, 0, 3.7)], [1.5, 1.08, 0.92, 0.88, 0.7]),
         ([(-0.42, 0, 3.55), (-0.95, -0.1, 4.6), (-2.2, 0.1, 5.7), (-3.8, 0.4, 6.9)], [0.8, 0.62, 0.46, 0.24]),
         ([(-0.36, 0, 3.55), (-0.1, 0.1, 4.7), (-0.35, 0.2, 6.2), (0.1, 0.3, 8.0)], [0.78, 0.58, 0.45, 0.22]),
         ([(-0.3, 0, 3.5), (0.5, 0.1, 4.5), (1.5, 0.3, 5.5), (3.0, 0.6, 6.8)], [0.7, 0.55, 0.42, 0.22])],
     [(-2.6, 9.6, 6.15, 1.15, 0.7, 5), (-1.2, 9.9, 6.35, 1.2, 0.75, 6), (0.5, 9.6, 6.2, 1.2, 0.7, 6), (2.2, 9.8, 6.1, 1.25, 0.75, 7),
      (3.7, 10.2, 6.4, 1.1, 0.7, 6), (-3.9, 10.2, 6.9, 1.2, 0.7, 3), (-1.8, 8.4, 7.2, 1.5, 0.8, 0), (0.6, 8.3, 7.4, 1.6, 0.9, 0),
      (2.8, 8.6, 7.3, 1.5, 0.8, 0), (-0.5, 10.6, 8.0, 1.7, 0.9, 0), (2.0, 10.8, 8.0, 1.7, 0.9, 0), (-3.4, 9.2, 7.9, 1.5, 0.8, 0)])  # fmt: skip
tree(1, [([(0, 0, -0.05), (0, 0, 0.35), (0.12, 0, 1.8), (0.02, 0, 3.4), (0.1, 0, 4.4)], [1.55, 1.08, 0.92, 0.86, 0.66]),
         ([(0.1, 0, 4.25), (-0.5, 0, 5.6), (-1.4, 0.2, 7.0), (-2.2, 0.3, 8.6)], [0.6, 0.48, 0.38, 0.2]),
         ([(0.12, 0, 4.25), (0.9, 0, 5.5), (1.5, 0.1, 6.9), (2.8, 0.2, 8.4)], [0.62, 0.48, 0.38, 0.2])],
     [(-0.4, 14.2, 8.0, 1.3, 0.8, 6), (1.4, 14.4, 8.2, 1.4, 0.8, 6), (3.6, 14.3, 7.9, 1.4, 0.85, 8), (5.4, 14.0, 8.1, 1.3, 0.8, 6),
      (0.4, 13.0, 9.2, 1.7, 0.9, 0), (3.0, 13.0, 9.4, 1.8, 0.9, 0), (5.0, 13.4, 9.3, 1.6, 0.9, 0)])  # fmt: skip
tree(2, [([(-0.15, 0, -0.05), (-0.08, 0, 0.4), (0.04, 0, 1.6), (0.22, 0, 3.0), (0.3, 0, 4.4)], [1.5, 1.1, 0.95, 0.85, 0.8]),
         ([(0.16, 0, 2.6), (-0.15, 0, 3.4), (-0.7, 0, 4.5)], [0.55, 0.42, 0.3]),
         ([(0.3, 0, 4.3), (0.1, -0.5, 5.6), (-0.9, -0.7, 7.2)], [0.7, 0.5, 0.25]),
         ([(0.3, 0, 4.3), (0.6, -0.4, 5.6), (1.0, -0.9, 7.3)], [0.7, 0.45, 0.22])],
     [(-8.5, 6.8, 5.0, 0.95, 0.5, 5), (-7.4, 6.9, 5.25, 0.85, 0.5, 6), (-9.3, 6.0, 5.6, 1.2, 0.7, 0), (-7.6, 5.9, 5.9, 1.3, 0.7, 0),
      (-8.3, 7.2, 6.5, 1.4, 0.8, 0)])  # fmt: skip

# What of its crown the picture does not show throws its shadow on the ground: small bunches with sun between them.
# The masses at the top edge of the picture throw none, or the shadow is one plain stain.
stand((0, 0))
for o in S.collection.objects:
    if o["group"] == "leaves" and o.matrix_world.translation.x < -7 and o.matrix_world.translation.z < 7:
        o.visible_shadow = False
bunches, tries = [], 0
while len(bunches) < 26 and tries < 4000:
    tries += 1
    a, q = R.uniform(0, 2 * math.pi), math.sqrt(R.random())
    x, y, r = -8.6 + 2.3 * q * math.cos(a), 8.5 + 2.3 * q * math.sin(a), R.uniform(0.3, 0.6)
    if all(math.hypot(x - u, (y - v) * 0.7) > (r + s) * 0.86 for u, v, s in bunches):
        bunches.append((x, y, r))
for x, y, r in bunches:
    leaves((x, y, 7.4), (r, r * 1.25, 0.2), "leaves", 0, 0.24, 60)

# --- pigeons ----------------------------------------------------------------------------------------------


def pigeon(x, y, z, turn, n, frame_=None):
    if frame_ is None:
        stand((x, y))
    g = {"group": f"pigeon.{n}", "importance": 0.6}
    t = turned(z=turn)
    p = Vector((0, 0, z)) if frame_ is None else Vector((x, y, z))
    blob(p + Vector((0, 0, 0.14)), (0.17, 0.09, 0.09), "pigeon", "pigeon body", "prop", 0.05, t, **g)
    blob(p + t @ Vector((0.15, 0, 0.27)), (0.065, 0.06, 0.065), "window", "pigeon head", "prop", 0, t, **g)
    beam(p + t @ Vector((0.1, 0, 0.17)), p + t @ Vector((0.14, 0, 0.26)), 0.08, 0.08, "window", "pigeon neck", "plain", 0, **g)
    beam(p + t @ Vector((-0.12, 0, 0.14)), p + t @ Vector((-0.3, 0, 0.1)), 0.09, 0.05, "window", "pigeon tail", "plain", 0, **g)
    for s in (-1, 1):
        rod(p + t @ Vector((0.02, s * 0.035, 0)), p + t @ Vector((0.0, s * 0.035, 0.09)), 0.02, "red", "pigeon leg", "plain", **g)


for i, (x, y, a) in enumerate(((-4.0, 10.2, 0.4), (-2.7, 9.7, 2.8), (-9.4, 9.7, 0.2)), 1):
    pigeon(x, y * K, 0, a, i)

# --- sun, sky and camera --------------------------------------------------------------------------------------

def lamp(kind, at, colour, power, size, group, name):
    data = bpy.data.lights.new(name, kind)
    data.color, data.energy = linear(colour)[:3], power
    if kind == "SUN":
        data.angle = size
    elif kind == "AREA":
        data.size = size
    else:
        data.shadow_soft_size = size
    o = bpy.data.objects.new(name, data)
    o.location, o["group"] = at, group
    S.collection.objects.link(o)
    return o




stand((0, 0))
# from the south, over our left shoulder, 44 degrees high: late morning in spring
sun = lamp("SUN", (0, 0, 20), "fff0d2", 4.2, 0.009, "sun", "sun")
sun.rotation_euler = Vector((0.55, 0.62 * 1.3, -0.95)).to_track_quat("-Z", "Y").to_euler()

# the blue sky, which fills the shadows from above
sky = lamp("AREA", (-4, 8 * K, 26), "a9c8f5", 9000, 52, "sky", "sky")
sky.rotation_euler = (0, 0, 0)

view = bpy.data.cameras.new("camera")
eye = bpy.data.objects.new("camera", view)
S.collection.objects.link(eye)
S.camera = eye
eye.location, eye.rotation_euler = (0, 0, 1.6), (math.pi / 2, 0, 0)
view.lens, view.shift_y, view.clip_end = 36 * PX / 640, 18 / 640, 90 * K
S.view_settings.view_transform = "Standard"

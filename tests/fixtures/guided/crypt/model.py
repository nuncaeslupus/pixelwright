"""A burial crypt under a chapel, built by code with Blender (bpy). Units: metres.

Camera: eyes at 1.6 m, level, horizon on row 80 of 180, 230 px focal at 320 px wide.
Run it with `pw scene maps crypt`. Each thing says its role, group and importance where it is made.
"""

import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector, noise

R = random.Random(11)
noise.seed_set(11)
S = bpy.context.scene
PX = 230.0  # game pixels per metre, one metre from the camera

HALF, BACK, SLABS = 3.2, 9.4, 3.76  # half the width, the back wall, the underside of the ceiling
STEP, STEPS = 0.17, 4
SILL = STEP * STEPS  # the door is that high over the floor

COLOURS = {
    "stone": "716f7c", "stone_warm": "857a76", "stone_dark": "5b5b6b", "flagstone": "7d7a82",
    "mortar": "25232b", "tomb": "9a94a0", "marble": "aaa5a8", "oak": "6b4a34", "oak_dark": "4d3428",
    "door_oak": "7a3a22", "iron": "34353f", "bronze": "8a6a3a", "gold": "d9a63a", "bone": "d8cba6",
    "moss": "4c6b34", "wax": "e8d9ab", "night": "3f6fb8",
    "fire_red": "e8480a", "fire_orange": "ff9414", "fire_yellow": "ffe066",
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
    o.matrix_world = Matrix.Translation(at) @ (turn.to_4x4() if turn else Matrix.Identity(4))
    o["role"], o["group"] = role, group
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
    return add(bm, mat, name, role, at, turn, smooth=smooth, round=True, **says)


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


def tone():
    return R.choice(["stone", "stone", "stone", "stone_warm", "stone_dark"])


def on_back(u, z, w, h):
    tilt = turned(R.uniform(-0.015, 0.015), R.uniform(-0.015, 0.015))
    box((u, BACK + 0.1 + R.uniform(-0.03, 0.03), z), (w, 0.24, h), tone(), "wall stone", "stone", tilt,
        0.04, 0.03, group="wall")  # fmt: skip


def on_side(side):
    def place(u, z, w, h):
        tilt = turned(0, R.uniform(-0.015, 0.015), R.uniform(-0.015, 0.015))
        box((side * (HALF + 0.1 + R.uniform(-0.03, 0.03)), u, z), (0.24, w, h), tone(), "wall stone",
            "stone", tilt, 0.04, 0.03, group="wall")  # fmt: skip

    return place


def side_core(side, holes):
    """What is behind the stones of a side wall, with the holes left open: y0, y1, z0, z1."""
    x, t = side * (HALF + 0.36), 0.36
    y = -1.0
    for y0, y1, z0, z1 in sorted(holes):
        box((x, (y + y0) / 2, 1.9), (t, y0 - y, 4.4), "mortar", "core", "joint", bevel=0)
        for a, b in ((-0.3, z0), (z1, 4.1)):
            if b - a > 0.02:
                box((x, (y0 + y1) / 2, (a + b) / 2), (t, y1 - y0, b - a), "mortar", "core", "joint", bevel=0)
        y = y1
    box((x, (y + BACK + 0.5) / 2, 1.9), (t, BACK + 0.5 - y, 4.4), "mortar", "core", "joint", bevel=0)


# the door, in an arch of its own at the top of the steps
RD, SPRING = 0.74, SILL + 1.42
T = 0.3


def door_hole(z):
    r = RD + T - 0.08
    if z < SPRING:
        return -r, r
    half = math.sqrt(max(r * r - (z - SPRING) ** 2, 0.0))
    return -half, half


masonry(on_back, -HALF, HALF, 0, SLABS + 0.1, [(0, SPRING, door_hole), (SPRING, SPRING + RD + T - 0.08, door_hole)])
for s in (-1, 1):  # the wall behind the stones, open where the door is
    box((s * (RD + 1.6), BACK + 0.4, 1.9), (3.2, 0.36, 4.4), "mortar", "core", "joint", bevel=0)
box((0, BACK + 0.4, 3.5), (2 * RD, 0.36, 1.2), "mortar", "core", "joint", bevel=0)
box((0, BACK + 2.3, 1.8), (2.4, 0.06, 4.2), "mortar", "core", "joint", bevel=0)

box((0, BACK + 1.15, SILL - 0.05), (2.2, 2.2, 0.1), "flagstone", "stair landing", "paving")  # behind the door
for s in (-1, 1):
    box((s * 1.15, BACK + 1.4, 1.8), (0.1, 1.7, 4.4), "mortar", "core", "joint", bevel=0)
z = SILL
for k, h in enumerate((0.5, 0.42, 0.5)):  # jambs
    for s in (-1, 1):
        w = T * (1.25 if (k + (s > 0)) % 2 else 0.95)
        box((s * (RD + w / 2), BACK + 0.1, z + h / 2), (w, 0.36, h - 0.025), "stone_warm", "jamb", "stone",
            None, 0.035, 0.015, group="door arch")  # fmt: skip
    z += h
N = 9
for i in range(N):
    a0, a1 = math.pi * i / N + 0.02, math.pi * (i + 1) / N - 0.02
    r = RD + T * (1.25 if i == N // 2 else R.uniform(0.94, 1.06))
    points = [(q * math.cos(a), SPRING + q * math.sin(a)) for q, a in ((RD, a0), (r, a0), (r, a1), (RD, a1))]
    front = BACK - (0.12 if i == N // 2 else 0.08)
    outline(points, front, BACK + 0.28, "stone_warm", "voussoir", "stone", 0.022, group="door arch")

for s in (-1, 1):  # two leaves of three boards, which open outwards
    for k in range(3):
        x0, x1 = (0.012 + k * RD / 3, (k + 1) * RD / 3 - 0.012)
        arc = [(s * x, SPRING + math.sqrt(max(RD * RD - x * x, 0)) - 0.01)
               for x in (x0 + (x1 - x0) * j / 4 for j in range(5))]  # fmt: skip
        points = [(s * x0, SILL + 0.02), *arc, (s * x1, SILL + 0.02)]
        outline(points, BACK + 0.14, BACK + 0.2, "door_oak", "door board", "board", 0.006, group="door", use="door")
    for h in (0.38, 1.36):  # strap hinges, from the jamb to the last board
        beam((s * 0.72, BACK + 0.12, SILL + h), (s * 0.14, BACK + 0.12, SILL + h), 0.03, 0.09, "iron", "strap",
             "plain", 0, group="door", use="door")  # fmt: skip
lathe([(0.075, 0), (0.075, 0.03)], (0.13, BACK + 0.13, SILL + 0.92), "iron", "door ring", "prop",
      turned(math.pi / 2), group="door", use="door")  # fmt: skip

# the steps: each one goes round the one above
for k in range(STEPS):
    half, front = 1.2 + 0.3 * (STEPS - 1 - k), BACK - 0.5 - 0.3 * (STEPS - 1 - k)
    z = STEP * (k + 0.5)
    x, n = -half, 4 if k > 1 else 5
    cuts = [-half + 2 * half * (i + (R.uniform(-0.12, 0.12) if 0 < i < n else 0)) / n for i in range(n + 1)]
    for a, b in zip(cuts, cuts[1:]):
        box(((a + b) / 2, (front + BACK) / 2, z), (b - a - 0.02, BACK - front, STEP), "stone_warm", "step", "step",
            None, 0.03, 0.012, 2, group="steps", floor=True)  # fmt: skip

# --- side walls ---------------------------------------------------------------------------

SHAFT = (4.75, 5.95, 2.3, 3.45)  # the barred light shaft, on the left
NICHE = (4.85, 6.05, 0.95, 1.85)  # the niche with candles, on the right
GRAVES = [(7.05, 8.1, 0.45, 1.05), (7.05, 8.1, 1.3, 1.9)]  # on both sides, closed with a slab
OPEN = GRAVES[0]  # but this one, on the right, is broken


def hole(h):
    return h[2], h[3], lambda z: (h[0], h[1])


masonry(on_side(-1), 2.0, BACK, 0, SLABS + 0.1, [hole(SHAFT), *map(hole, GRAVES)])
masonry(on_side(1), 2.0, BACK, 0, SLABS + 0.1, [hole(NICHE), *map(hole, GRAVES)])
side_core(-1, [(SHAFT[0], SHAFT[1], SHAFT[2] - 0.04, 4.1)])
side_core(1, [(NICHE[0], NICHE[1], NICHE[2], NICHE[3])])

y0, y1, z0, z1 = SHAFT
for y in (y0 - 0.02, y1 + 0.02):  # the cheeks of the shaft
    box((-HALF - 0.2, y, (z0 + z1) / 2), (0.44, 0.1, z1 - z0), "stone_warm", "shaft stone", "stone", None, 0.02,
        0.01, group="light shaft")  # fmt: skip
box((-HALF - 0.14, (y0 + y1) / 2, z0 - 0.05), (0.5, y1 - y0 + 0.24, 0.14), "stone_warm", "shaft sill", "slab",
    None, 0.025, 0.012, group="light shaft")  # fmt: skip
box((-HALF + 0.02, (y0 + y1) / 2, z1 + 0.09), (0.3, y1 - y0 + 0.3, 0.2), "stone_warm", "shaft lintel", "stone",
    None, 0.03, 0.012, group="light shaft")  # fmt: skip
for i in range(3):
    y = y0 + (y1 - y0) * (i + 1) / 4
    rod((-HALF - 0.12, y, z0), (-HALF - 0.12, y, z1 + 0.02), 0.027, "iron", "bar", group="bars")
rod((-HALF - 0.12, y0, (z0 + z1) / 2), (-HALF - 0.12, y1, (z0 + z1) / 2), 0.025, "iron", "bar", group="bars")
sky = box((-HALF - 1.0, (y0 + y1) / 2, 3.4), (0.02, 4, 3.4), "night", "night sky", "glass", bevel=0)

y0, y1, z0, z1 = NICHE
box((HALF + 0.56, (y0 + y1) / 2, (z0 + z1) / 2), (0.06, y1 - y0 + 0.2, z1 - z0 + 0.2), "stone_dark", "niche back",
    "wall", bevel=0)  # fmt: skip
box((HALF + 0.24, (y0 + y1) / 2, z0 - 0.04), (0.62, y1 - y0 + 0.24, 0.12), "stone_warm", "niche sill", "slab",
    None, 0.025, 0.012, group="niche")  # fmt: skip
box((HALF + 0.02, (y0 + y1) / 2, z1 + 0.1), (0.3, y1 - y0 + 0.3, 0.22), "stone_warm", "niche lintel", "stone",
    None, 0.03, 0.012, group="niche")  # fmt: skip

for s in (-1, 1):
    for g in GRAVES:
        if s > 0 and g is OPEN:
            continue
        middle = (g[0] + g[1]) / 2, (g[2] + g[3]) / 2
        box((s * (HALF + 0.05), *middle), (0.2, g[1] - g[0] - 0.03, g[3] - g[2] - 0.03), "marble", "grave slab",
            "plain", None, 0.03, 0.008)  # fmt: skip
y0, y1, z0, z1 = OPEN  # what is left of its slab, and the pieces on the floor below
box((HALF + 0.05, y1 - 0.2, (z0 + z1) / 2), (0.2, 0.38, z1 - z0 - 0.03), "marble", "broken slab", "plain",
    turned(0.12), 0.03, 0.02)  # fmt: skip
box((HALF - 0.28, 7.25, 0.1), (0.5, 0.42, 0.1), "marble", "slab piece", "plain", turned(0.05, 0.28, 0.4), 0.025, 0.02)
box((HALF - 0.62, 7.55, 0.05), (0.26, 0.2, 0.1), "marble", "slab piece", "plain", turned(0, 0.05, 1.1), 0.025, 0.02)

# --- the timber ceiling, on piers -----------------------------------------------------------

BEAMS = (3.85, 6.6, 8.25)  # the first is behind the picture, over the camera
for y in BEAMS:
    beam((-HALF - 0.1, y, 3.44), (HALF + 0.1, y, 3.44), 0.3, 0.32, "oak", "ceiling beam", "plain", 0.02)
    for s in (-1, 1):
        z = 0.0
        for k, h in enumerate((0.3, 0.62, 0.55, 0.6, 0.56, 0.35)):
            wide = 0.56 if k in (0, 5) else 0.44
            box((s * (HALF - wide / 4), y, z + h / 2), (wide / 2 + 0.1, wide, h - 0.02), "stone_warm", "pier", "stone",
                None, 0.035, 0.015, group=f"pier.{1 + 2 * BEAMS.index(y) + (s > 0)}")  # fmt: skip
            z += h
        box((s * (HALF - 0.24), y, 3.13), (0.62, 0.34, 0.28), "stone_warm", "corbel", "stone", None, 0.05, 0.012,
            group=f"pier.{1 + 2 * BEAMS.index(y) + (s > 0)}")  # fmt: skip
x = -2.85
while x < 2.9:  # joists on the beams, slabs of the chapel floor on the joists
    beam((x, 2.0, 3.68), (x, BACK + 0.1, 3.68), 0.17, 0.17, "oak_dark", "joist", "plain", 0.012)
    x += 0.71 + R.uniform(-0.04, 0.04)
y = 2.0
while y < BACK:
    d = R.uniform(0.8, 1.0)
    x = -HALF - 0.1 - R.random() * 0.4
    while x < HALF:
        w = R.uniform(0.9, 1.3)
        box((x + w / 2, y + d / 2, SLABS + 0.06), (w - 0.03, d - 0.03, 0.1), "stone_dark", "ceiling slab", "stone",
            None, 0.02, 0.01, group="ceiling")  # fmt: skip
        x += w
    y += d
box((0, 5.3, 4.0), (8.4, 13.4, 0.1), "mortar", "chapel floor", "joint", bevel=0)  # no moon through the joints
box((0, -1.2, 1.9), (8.4, 0.2, 4.4), "mortar", "wall behind", "joint", bevel=0)

# --- the floor ------------------------------------------------------------------------------

box((0, 4.4, -0.12), (6.9, 10.8, 0.1), "mortar", "ground", "joint", bevel=0, floor=True)
y = 1.8
while y < BACK:
    d = R.uniform(0.68, 0.84)
    x = -HALF - 0.05 - R.random() * 0.5
    while x < HALF:
        w = R.uniform(0.75, 1.3)
        if HALF - x - w < 0.3:
            w = HALF + 0.05 - x
        box((x + w / 2, y + d / 2, -0.05 + R.uniform(-0.005, 0.005)), (w - 0.035, d - 0.035, 0.1), "flagstone",
            "flagstone", "paving", turned(z=R.uniform(-0.012, 0.012)), 0.03, 0.03, 2, group="floor")  # fmt: skip
        x += w
    y += d

# --- the tomb -------------------------------------------------------------------------------

L, Y0, Y1 = 1.1, 6.3, 7.2
YM, G = (Y0 + Y1) / 2, "stone tomb"
box((0, YM, 0.06), (2 * L, Y1 - Y0, 0.13), "tomb", "tomb plinth", "slab", None, 0.03, 0.006, group=G)
box((0, YM, 0.38), (2 * L - 0.26, Y1 - Y0 - 0.2, 0.52), "tomb", "tomb chest", "plain", None, 0.015, 0, group=G)
for x in (-0.9, -0.33, 0.33, 0.9):  # little pilasters: three panels between them
    box((x, Y0 + 0.08, 0.38), (0.13, 0.08, 0.5), "tomb", "tomb pilaster", "plain", None, 0.015, 0, group=G)
box((0, YM, 0.66), (2 * L - 0.08, Y1 - Y0 - 0.04, 0.05), "gold", "tomb gilt band", "plain", None, 0.01, 0, group=G)
box((0, YM, 0.75), (2 * L + 0.06, Y1 - Y0 + 0.06, 0.13), "marble", "tomb lid", "slab", None, 0.035, 0.006, group=G,
    importance=0.8)  # fmt: skip
box((0, Y0 + 0.08, 0.39), (0.07, 0.062, 0.38), "gold", "tomb cross", "prop", None, 0.01, 0, group="gilt cross",
    importance=0.8)  # fmt: skip
box((0, Y0 + 0.08, 0.45), (0.25, 0.05, 0.07), "gold", "tomb cross", "prop", None, 0.01, 0, group="gilt cross",
    importance=0.8)  # fmt: skip

# --- what stands on the floor ---------------------------------------------------------------

lathe([(0.15, 0), (0.17, 0.05), (0.11, 0.1), (0.25, 0.32), (0.29, 0.5), (0.24, 0.66), (0.14, 0.73), (0.19, 0.78),
       (0.19, 0.81), (0.1, 0.88), (0.045, 0.91), (0.045, 0.96)], (-1.95, 7.35, 0), "bronze", "urn", sides=20,
      group="bronze urn", importance=0.7)  # fmt: skip


def skull(at, turn, group, big=1.0):
    q = Vector(at)
    t = turned(z=turn)
    s = 1.25 * big
    says = {"group": group, "importance": 0.7, "icon": "skull.bone"}
    blob(q + Vector((0, 0, 0.125 * s)), (0.085 * s, 0.1 * s, 0.085 * s), "bone", "skull", "prop", 0.03, t, **says)
    box(q + t @ Vector((0, -0.055 * s, 0.045 * s)), (0.095 * s, 0.09 * s, 0.075 * s), "bone", "skull jaw", "prop", t,
        0.015, 0, **says)  # fmt: skip
    for x in (-0.036, 0.036):
        blob(q + t @ Vector((x * s, -0.088 * s, 0.115 * s)), (0.024 * s, 0.02 * s, 0.026 * s), "mortar", "skull eye",
             "prop", 0, t, **{**says, "icon": "skull.eye"})  # fmt: skip


def bone(a, b, group):
    rod(a, b, 0.032, "bone", "bone", "thin", group=group)
    for p in (a, b):
        blob(p, (0.05, 0.05, 0.045), "bone", "bone end", "prop", 0.1, group=group)


skull((2.2, 6.75, 0), 0.5, "skull.1", 1.15)
bone((2.35, 6.55, 0.04), (2.75, 6.72, 0.04), "bones.1")
bone((2.4, 7.0, 0.04), (2.62, 6.72, 0.1), "bones.2")

for x, y, r in ((-2.72, 5.2, 0.2), (-2.95, 5.55, 0.17), (-2.45, 5.5, 0.1)):  # stones the rain has loosened
    blob((x, y, r * 0.45), (r, r * 0.85, r * 0.7), "stone", "rubble", "plain", 0.35, smooth=False, group="rubble")
for x, y, r in ((-2.85, 5.85, 0.3), (-3.0, 4.95, 0.28), (-2.55, 5.3, 0.17), (3.0, 7.85, 0.22), (-3.0, 7.75, 0.24)):
    blob((x, y, 0.0), (r, r * 0.8, 0.05), "moss", "moss", "plain", 0.5, group="moss")
for y, z, a, b in ((5.35, 2.02, 0.5, 0.13), (5.2, 1.75, 0.2, 0.34), (5.6, 1.62, 0.26, 0.2)):  # where the rain runs
    blob((-HALF - 0.01, y, z), (0.055, a, b), "moss", "moss", "plain", 0.45, group="moss")

for i, x in enumerate((-2.15, 2.15), 1):  # the hoist that lowers the coffins hangs from the beam
    g = f"chain.{i}"
    lathe([(0.06, 0), (0.06, 0.08)], (x, 6.6, 3.2), "iron", "chain ring", group=g, icon="chain.link")
    z, k = 3.2, 0
    while z > 2.2 + 0.2 * i:
        wide = 0.1 if k % 2 else 0.055
        box((x, 6.6, z - 0.06), (wide, 0.05, 0.11), "iron", "chain", "plain", None, 0.015, 0, group=g, icon="chain.link")
        z, k = z - 0.11, k + 1
    beam((x, 6.6, z), (x, 6.6, z - 0.14), 0.06, 0.06, "iron", "hook", "plain", 0, group=g, icon="chain.link")
    beam((x - 0.02, 6.6, z - 0.14), (x + 0.12, 6.6, z - 0.14), 0.06, 0.06, "iron", "hook", "plain", 0, group=g, icon="chain.link")

# --- fire -----------------------------------------------------------------------------------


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


def flame(at, h, r, layers, group):
    for i, mat in enumerate(("fire_red", "fire_orange", "fire_yellow")[3 - layers :]):
        s, off, bm, rings = 1 - 0.3 * i, R.random() * 50, bmesh.new(), []
        for j in range(9):
            t = j / 8
            wide = r * s * math.sin(math.pi * min(1, t * 0.85 + 0.15)) ** 0.8 * (1 - t * 0.5) + 0.002
            lean = noise.noise(Vector((off, t * 2.2, 0))) * r * 1.3 * t
            rings.append([bm.verts.new((lean + wide * math.cos(a * math.pi / 4),
                                        wide * 0.5 * math.sin(a * math.pi / 4) - 0.03 * i, t * h * s))
                          for a in range(8)])  # fmt: skip
        for low, high in zip(rings, rings[1:]):
            for q in range(8):
                bm.faces.new((low[q], low[(q + 1) % 8], high[(q + 1) % 8], high[q]))
        add(bm, mat, "flame", "flame", at, group=group, smooth=True, importance=0.8)


for i, s in enumerate((-1, 1), 1):
    g, x = f"torch.{i}", s * 1.62
    box((x, BACK - 0.04, 2.09), (0.13, 0.05, 0.3), "iron", "torch plate", "prop", None, 0.01, 0, group=g, importance=0.8)
    rod((x, BACK - 0.05, 2.12), (x, BACK - 0.27, 2.22), 0.03, "iron", "torch arm", "plain", group=g)
    foot, head = Vector((x, BACK - 0.17, 2.03)), Vector((x, BACK - 0.33, 2.42))
    rod(foot, head, 0.045, "oak", "torch shaft", "plain", group=g)
    lean = (head - foot).to_track_quat("Z", "Y").to_matrix()
    lathe([(0.05, -0.1), (0.1, 0), (0.115, 0.1)], head, "iron", "torch basket", "prop", lean, group=g, importance=0.8)
    flame(head + Vector((0, -0.03, 0.06)), 0.46, 0.13, 3, g)
    lamp("POINT", head + Vector((0, -0.14, 0.32)), "ff9a48", 90, 0.12, "fire", "torch light")

for i, (y, h) in enumerate(((5.32, 0.2), (5.6, 0.3), (5.86, 0.16)), 1):
    g = f"candle.{i}"
    x, z = HALF + 0.1, NICHE[2] + 0.02
    lathe([(0.075, 0), (0.09, 0.03)], (x, y, z), "bronze", "candle dish", group=g)
    lathe([(0.032, 0), (0.03, h)], (x, y, z + 0.02), "wax", "candle", "candle", sides=8, group=g, importance=0.8)
    flame((x, y, z + 0.02 + h), 0.16, 0.045, 2, g)
    lamp("POINT", (x - 0.05, y, z + h + 0.14), "ffae5c", 7, 0.05, "candles", "candle light")
skull((HALF + 0.12, 5.06, NICHE[2] + 0.02), -1.2, "skull.2", 0.95)

# --- moon and camera --------------------------------------------------------------------------

moon = lamp("SUN", (0, 0, 6), "8fb4ff", 16, 0.012, "moon", "moon")
moon.rotation_euler = Vector((3.4, 0.3, -3.0)).to_track_quat("-Z", "Y").to_euler()

# the pale sky that the shaft lets in: it gives the near half of the room its cold side
sky_light = lamp("AREA", (-HALF + 0.12, (SHAFT[0] + SHAFT[1]) / 2, 2.95), "7d9fe6", 110, 1.0, "moon", "sky light")
sky_light["kind"] = "sun"
sky_light.rotation_euler = Vector((3.4, 0.0, -2.2)).to_track_quat("-Z", "Y").to_euler()

view = bpy.data.cameras.new("camera")
eye = bpy.data.objects.new("camera", view)
S.collection.objects.link(eye)
S.camera = eye
eye.location, eye.rotation_euler = (0, 0, 1.6), (math.pi / 2, 0, 0)
view.lens, view.shift_y, view.clip_end = 36 * PX / 320, -10 / 320, 60
S.view_settings.view_transform = "Standard"

"""Tavern interior built by code with Blender (bpy). Units: metres.
Camera: eye height 1.6 m, level, horizon on row 80 of 180, 230 px focal at 320 px wide.
Usage: python tavern.py OUTDIR [WIDTH] [SAMPLES] [--clay | --glb | --depth | --ids | --normal]"""
import bpy, bmesh, math, random, sys
from mathutils import Vector, Matrix, noise

OUT = sys.argv[1]
W = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 640
SPP = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 32
CLAY, GLB, DEPTH, IDS, NORMAL, LIGHT = (f"--{k}" in sys.argv for k in ("clay", "glb", "depth", "ids", "normal", "light"))
R = random.Random(7); noise.seed_set(7)      # without it the stone edges move a little on every run
bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene
COL = S.collection
PARTS = {}         # object name -> its true axis and thickness, for the pixel plan
FLAT = {}          # material name -> plain colour, used for clay view and GLB
GROUP = {}         # object name -> the thing it belongs to (all parts of one mug are one thing)
LAMPS = []         # small light sources: place, colour, power
THING = [None, 0]

# ------------------------------------------------------------------ materials
def srgb(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x < .04045 else ((x + .055) / 1.055) ** 2.4 for x in c) + (1,)

def ramp(nt, stops, hard=True):
    n = nt.nodes.new("ShaderNodeValToRGB")
    n.color_ramp.interpolation = "CONSTANT" if hard else "LINEAR"
    el = n.color_ramp.elements
    while len(el) < len(stops): el.new(.5)
    for e, (p, c) in zip(el, stops): e.position, e.color = p, srgb(c)
    return n

def material(name, tones, scale=(6, 6, 6), rough=.8, metal=0, var=.35, hue=.03, edge=.55, bump=.25, spread=.13):
    """Hard-edged painted tones + a random tint per object + light worn edges."""
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; N, L = nt.nodes, nt.links
    bsdf = N["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    FLAT[name] = srgb(tones[len(tones) // 2])
    m.diffuse_color = FLAT[name]
    tc, info = N.new("ShaderNodeTexCoord"), N.new("ShaderNodeObjectInfo")
    mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = scale
    L.new(tc.outputs["Object"], mp.inputs["Vector"])
    off = N.new("ShaderNodeVectorMath"); off.operation = "SCALE"
    off.inputs[0].default_value = (91, 37, 53); L.new(info.outputs["Random"], off.inputs["Scale"])
    L.new(off.outputs[0], mp.inputs["Location"])
    nz = N.new("ShaderNodeTexNoise"); nz.inputs["Detail"].default_value = 2.5
    nz.inputs["Scale"].default_value = 1; nz.inputs["Distortion"].default_value = .4
    L.new(mp.outputs[0], nz.inputs["Vector"])
    k = len(tones)
    rp = ramp(nt, [(0 if i == 0 else .5 + spread * (i - k / 2) * 2 / max(k - 1, 1) , t) for i, t in enumerate(tones)])
    L.new(nz.outputs[0], rp.inputs[0])
    hs = N.new("ShaderNodeHueSaturation"); L.new(rp.outputs[0], hs.inputs["Color"])
    def rnd(lo, hi, mul):
        a = N.new("ShaderNodeMath"); a.operation = "MULTIPLY"; a.inputs[1].default_value = mul
        L.new(info.outputs["Random"], a.inputs[0])
        f = N.new("ShaderNodeMath"); f.operation = "FRACT"; L.new(a.outputs[0], f.inputs[0])
        r = N.new("ShaderNodeMapRange"); r.inputs["To Min"].default_value = lo; r.inputs["To Max"].default_value = hi
        L.new(f.outputs[0], r.inputs[0]); return r.outputs[0]
    L.new(rnd(.5 - hue, .5 + hue, 7.3), hs.inputs["Hue"])
    L.new(rnd(1 - var, 1 + var, 1), hs.inputs["Value"])
    L.new(rnd(.75, 1.25, 13.7), hs.inputs["Saturation"])
    col = hs.outputs[0]
    if edge:
        bv = N.new("ShaderNodeBevel"); bv.samples = 4; bv.inputs["Radius"].default_value = .03
        ge = N.new("ShaderNodeNewGeometry")
        d = N.new("ShaderNodeVectorMath"); d.operation = "DOT_PRODUCT"
        L.new(bv.outputs[0], d.inputs[0]); L.new(ge.outputs["Normal"], d.inputs[1])
        r = N.new("ShaderNodeMapRange")
        r.inputs["From Min"].default_value = .985; r.inputs["From Max"].default_value = .93
        r.inputs["To Max"].default_value = edge
        L.new(d.outputs["Value"], r.inputs[0])
        mx = N.new("ShaderNodeMixRGB"); mx.blend_type = "SCREEN"
        L.new(r.outputs[0], mx.inputs[0]); L.new(col, mx.inputs[1]); L.new(col, mx.inputs[2])
        col = mx.outputs[0]
    L.new(col, bsdf.inputs["Base Color"])
    if bump:
        b = N.new("ShaderNodeBump"); b.inputs["Strength"].default_value = bump; b.inputs["Distance"].default_value = .03
        L.new(nz.outputs[0], b.inputs["Height"]); L.new(b.outputs[0], bsdf.inputs["Normal"])
    return m

def glow(name, col, power):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0, 0, 0, 1); b.inputs["Specular IOR Level"].default_value = 0
    b.inputs["Emission Color"].default_value = srgb(col); b.inputs["Emission Strength"].default_value = power
    FLAT[name] = srgb(col); m.diffuse_color = FLAT[name]; return m

GR = (1.1, 8, 8)   # wood grain runs along local x
M = dict(
    beam=material("beam", ["45302a", "664636", "876046", "a67d59"], GR, var=.2),
    plank=material("plank", ["523a2c", "755239", "937049", "ae8a5c"], GR, var=.32),
    floorw=material("floor_wood", ["5c4233", "806044", "a07c55", "bb976a"], GR, rough=.55, var=.3),
    dark=material("dark_wood", ["39231d", "543224", "6f4630"], GR, var=.2),
    red=material("polished_wood", ["4d2015", "70301c", "934526", "b05e33"], GR, rough=.35, var=.15),
    stone=material("stone", ["514c58", "6f6a72", "908988", "b0a698"], (5, 5, 5), var=.33, hue=.05, edge=.45),
    flag=material("flagstone", ["5a5156", "7b7070", "9c8f84", "b8a994"], (3.5, 3.5, 3.5), rough=.6, var=.28, hue=.05, edge=.4),
    mortar=material("mortar", ["1f1b22", "2b2529"], var=0, edge=0),
    plaster=material("plaster", ["a5825c", "c09a6c", "d2b17e", "e4ca98"], (1.5, 1.5, 1.5), var=.04, hue=.005, edge=0, bump=.3, spread=.12),
    iron=material("iron", ["1c1c26", "2c2d3a", "444656"], rough=.4, metal=.6, var=.1),
    brass=material("brass", ["7a4a16", "b07a24", "dba63c"], rough=.3, metal=.8, var=.1),
    copper=material("copper", ["6e2c14", "a84d22", "d9773c"], rough=.3, metal=.8, var=.15),
    clay=material("clay", ["6b3420", "934c2c", "b8683d"], var=.3, hue=.03),
    green=material("green_glass", ["12382c", "1d5a41", "35835a"], rough=.15, var=.4, hue=.12, edge=.8),
    cream=material("ceramic", ["9a917f", "c8bda2", "e6dcc0"], rough=.4, var=.15),
    cloth=material("red_cloth", ["571420", "7f1f28", "a63330"], (4, 4, 4), var=.1, edge=0),
    gold=material("gold_cloth", ["8a5a18", "bd8428", "dfae45"], (4, 4, 4), var=.1, edge=0),
    blue=material("blue_cloth", ["1c2b52", "2b4377", "44659c"], (4, 4, 4), var=.1, edge=0),
    leaf=material("leaves", ["1f3a20", "35592a", "5b7f36"], (14, 14, 14), var=.3, hue=.05, edge=0),
    ham=material("ham", ["5c2219", "853726", "ad5a3a"], (6, 6, 6), var=.2),
    wax=material("wax", ["cbb78a", "e8d9ab"], var=.05, edge=0),
    paper=material("paper", ["b59f72", "d6c496"], var=.12, edge=0),
    fire1=glow("fire_red", "e8480a", .62), fire2=glow("fire_orange", "ff9414", .74), fire3=glow("fire_yellow", "ffe066", .85),
    ember=glow("ember", "e03808", 3), night=glow("night_glass", "3f6fb8", .8), lamp=glow("lamp_glass", "ffc860", .85),
)

# ------------------------------------------------------------------ geometry
CNT = 0
def add(bm, mat, loc=(0, 0, 0), rot=None, name="o", smooth=False):
    global CNT; CNT += 1
    me = bpy.data.meshes.new(name); bm.normal_update(); bm.to_mesh(me); bm.free()
    if smooth:
        for p in me.polygons: p.use_smooth = True
    ob = bpy.data.objects.new(f"{name}.{CNT:04d}", me); me.materials.append(M[mat])
    ob.matrix_world = Matrix.Translation(loc) @ (rot.to_4x4() if rot else Matrix.Identity(4))
    if THING[0]: GROUP[ob.name] = THING[0]
    COL.objects.link(ob); return ob

def E(x=0, y=0, z=0): return Matrix.Rotation(z, 3, "Z") @ Matrix.Rotation(y, 3, "Y") @ Matrix.Rotation(x, 3, "X")

def box(c, s, mat, rot=None, bev=.015, jit=0, name="box", cuts=0):
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts: v.co = Vector(v.co[i] * s[i] for i in range(3))
    if cuts:
        ed = [e for e in bm.edges if abs((e.verts[0].co - e.verts[1].co).x) > .9 * s[0]]
        bmesh.ops.subdivide_edges(bm, edges=ed, cuts=cuts)
    if bev:
        b = min(bev, min(s) * .3)
        bmesh.ops.bevel(bm, geom=[e for e in bm.edges if e.calc_face_angle(0) > .5], offset=b, segments=1, affect="EDGES")
    if jit:
        o = Vector((R.random() * 99, R.random() * 99, R.random() * 99))
        for v in bm.verts: v.co += noise.noise_vector(v.co * 3 + o) * jit
    return add(bm, mat, c, rot, name)

PX = 230                                                              # game pixels per metre at 1 m from the camera
def fat(size, p, px=2.0):
    """At least `px` game pixels thick at that distance: thinner parts break up at 320x180."""
    return max(size, px * max(p[1], 1) / PX)

def beam(a, b, w, h, mat="beam", jit=.012, name="beam", bev=.025):
    """Timber from a to b; local x runs along it, h is its vertical size."""
    a, b = Vector(a), Vector(b); d = b - a; x = d.normalized()
    if name == "beam": w, h = fat(w, (a + b) / 2), fat(h, (a + b) / 2)
    up = Vector((0, 0, 1)) if abs(x.z) < .95 else Vector((0, 1, 0))
    y = up.cross(x).normalized(); z = x.cross(y)
    ob = box((a + b) / 2, (d.length, w, h), mat, Matrix((x, y, z)).transposed(), bev, jit, name, max(1, int(d.length / .5)))
    PARTS[ob.name] = dict(a=a[:], b=b[:], y=(y * w / 2)[:], z=(z * h / 2)[:]); return ob

def lathe(prof, pos, mat, seg=14, rot=None, name="turned", squash=1):
    bm = bmesh.new(); rings = []
    for r, z in prof:
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / seg), squash * r * math.sin(2 * math.pi * i / seg), z)) for i in range(seg)])
    for a, b in zip(rings, rings[1:]):
        for i in range(seg): bm.faces.new((a[i], a[(i + 1) % seg], b[(i + 1) % seg], b[i]))
    bm.faces.new(rings[0][::-1]); bm.faces.new(rings[-1])
    return add(bm, mat, pos, rot, name, True)

def rod(a, b, r, mat, seg=8, name="rod"):
    r = fat(2 * r, a, 1.2) / 2
    a, b = Vector(a), Vector(b); d = b - a
    ob = lathe([(r, 0), (r, d.length)], a, mat, seg, d.to_track_quat("Z", "Y").to_matrix(), name)
    PARTS[ob.name] = dict(a=a[:], b=b[:], r=r); return ob

def poly(pts, y0, y1, mat, name="wall"):
    """Extrude an x,z outline from y0 to y1."""
    bm = bmesh.new()
    f = bm.faces.new([bm.verts.new((x, y0, z)) for x, z in pts])
    g = bmesh.ops.extrude_face_region(bm, geom=[f])
    for v in g["geom"]:
        if isinstance(v, bmesh.types.BMVert): v.co.y = y1
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces); bmesh.ops.triangulate(bm, faces=[q for q in bm.faces if len(q.verts) > 4])
    return add(bm, mat, name=name)

def stones(x0, x1, z0, z1, y, depth, h=.26, w=.42, mat="stone", taper=None):
    z = z0; k = 0
    while z < z1 - .05:
        hh = min(h * R.uniform(.8, 1.2), z1 - z)
        if z1 - z - hh < .1: hh = z1 - z
        a, b = taper(z + hh / 2) if taper else (x0, x1)
        x = a; first = True
        while x < b - .03:
            ww = w * R.uniform(.65, 1.4) * (.6 if first and k % 2 else 1); first = False
            if b - x - ww < .16: ww = b - x
            o = R.uniform(-.03, .03)
            box((x + ww / 2, y + depth / 2 + o, z + hh / 2), (ww - .025, depth, hh - .025), mat, E(R.uniform(-.02, .02), R.uniform(-.03, .03)), .035, .03, "stone")
            x += ww
        z += hh; k += 1

def arch(cx, cz, r, y, depth, t=.26, n=11, mat="stone", rough=0):
    cut = [0]
    for i in range(n): cut.append(cut[-1] + 1 + rough * (.3 if i == n // 2 else R.uniform(-1, 1)))
    for i in range(n):
        a0, a1 = math.pi * cut[i] / cut[-1] + .02, math.pi * cut[i + 1] / cut[-1] - .02
        rr = r + t * (1.25 if i == n // 2 else R.uniform(.92 - rough * .4, 1.08 + rough * .4))
        ob = poly([(cx + q * math.cos(a), cz + q * math.sin(a)) for q, a in ((r, a0), (rr, a0), (rr, a1), (r, a1))], y, y + depth, mat, "voussoir")
        bm = bmesh.new(); bm.from_mesh(ob.data)
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=.02, segments=1, affect="EDGES"); bm.to_mesh(ob.data); bm.free()

def ring(c, r, h): PARTS.setdefault("_rings", []).append([c[:], r, h])

def light(kind, loc, col, power, size=.1, rot=None):
    if kind == "POINT": LAMPS.append([list(loc), col, power])
    l = bpy.data.lights.new("light", kind); l.color = srgb(col)[:3]; l.energy = power
    if kind == "AREA": l.size = size
    else: l.shadow_soft_size = size
    o = bpy.data.objects.new("light", l); o.location = loc
    if rot: o.rotation_euler = rot
    COL.objects.link(o)

def flame(p, h, r, layers=3):
    for i, m in enumerate(("fire1", "fire2", "fire3")[3 - layers:]):
        s = 1 - .3 * i; o = R.random() * 50; bm = bmesh.new(); rings = []
        for j in range(9):
            t = j / 8; rad = r * s * (math.sin(math.pi * min(1, t * .85 + .15)) ** .8) * (1 - t * .5) + .002
            dx = noise.noise(Vector((o, t * 2.2, 0))) * r * 1.3 * t
            rings.append([bm.verts.new((dx + rad * math.cos(a * math.pi / 4), rad * .5 * math.sin(a * math.pi / 4) - .03 * i, t * h * s)) for a in range(8)])
        for a, b in zip(rings, rings[1:]):
            for q in range(8): bm.faces.new((a[q], a[(q + 1) % 8], b[(q + 1) % 8], b[q]))
        add(bm, m, p, None, "flame", True)

# ------------------------------------------------------------------ props
def barrel(p, r=.34, h=.85, lying=None):
    rot = E(math.pi / 2, 0, lying) if lying is not None else E(0, 0, R.random() * 6)
    p = Vector(p)
    for i in range(12):                                             # staves
        a = 2 * math.pi * i / 12; bm = bmesh.new(); vs = []
        for j in range(7):
            t = j / 6; q = r * (.8 + .2 * math.sin(math.pi * t))
            for da in (-.245, .245): vs.append(bm.verts.new((q * math.cos(a + da), q * math.sin(a + da), t * h)))
        for j in range(6): bm.faces.new((vs[2 * j], vs[2 * j + 1], vs[2 * j + 3], vs[2 * j + 2]))
        add(bm, "plank", p, rot, "stave")
    for z in (.03, h - .05): lathe([(r * .78, 0), (r * .78, .03)], p + rot @ Vector((0, 0, z)), "plank", 16, rot, "lid")
    for t in (.1, .3, .7, .9):
        q = r * (.8 + .2 * math.sin(math.pi * t)) + .012
        lathe([(q, -.03), (q, .03)], p + rot @ Vector((0, 0, t * h)), "iron", 18, rot, "hoop")

def bottle(p, s=1, mat="green"):
    lathe([(.05 * s, 0), (.055 * s, .02), (.055 * s, .17 * s), (.02 * s, .24 * s), (.02 * s, .33 * s)], p, mat, 10, name="bottle")
def jug(p, s=1, mat="clay"):
    lathe([(.06 * s, 0), (.11 * s, .08 * s), (.1 * s, .17 * s), (.055 * s, .23 * s), (.075 * s, .29 * s)], p, mat, 12, name="jug")
    rod(Vector(p) + Vector((.09 * s, 0, .1 * s)), Vector(p) + Vector((.13 * s, 0, .22 * s)), .015 * s, mat)
def mug(p, s=1):
    s *= 1.25; p = Vector(p); lathe([(.062 * s, 0), (.055 * s, .15 * s)], p, "plank", 10, name="mug")
    for z in (.02, .1): lathe([(.066 * s, 0), (.066 * s, .025 * s)], p + Vector((0, 0, z * s)), "brass", 10)
    lathe([(.066 * s, -.01 * s), (.07 * s, .02 * s), (.04 * s, .05 * s), (0, .055 * s)], p + Vector((0, 0, .15 * s)), "cream", 10, name="foam")
    h = [p + Vector((x * s, 0, z * s)) for x, z in ((.055, .125), (.115, .115), (.115, .045), (.055, .03))]
    for a, b in zip(h, h[1:]): beam(a, b, .025, .025, "iron", 0, "handle")
def plate(p, r=.12, up=False, mat="cream"):
    lathe([(r * .6, 0), (r, .03)], p, mat, 14, E(math.pi / 2 - .2) if up else None, "plate")
def candle(p, h=.14, lit=True, power=9):
    h *= 1.35; lathe([(.05, 0), (.06, .02)], p, "brass", 10); lathe([(.021, 0), (.02, h)], p, "wax", 8)
    if lit:
        q = Vector(p) + Vector((0, 0, h)); flame(q, .12, .032, 2); light("POINT", q + Vector((0, -.06, .12)), "ffae5c", power, .05)
def sconce(p, n, power=42):
    """Iron and brass wall candle at arm's reach. n: direction away from the wall."""
    p, n = Vector(p), Vector(n); w = n.cross(Vector((0, 0, 1))).normalized()
    beam(p + n * .02 - Vector((0, 0, .2)), p + n * .02 + Vector((0, 0, .2)), .2, .03, "brass", 0, "backplate"); q = p + n * .2 - Vector((0, 0, .12))
    rod(p + n * .03 - Vector((0, 0, .12)), q, .02, "iron", 6); lathe([(.03, -.05), (.085, 0), (.09, .025)], q, "iron", 10)
    lathe([(.03, 0), (.028, .24)], q + Vector((0, 0, .02)), "wax", 8); flame(q + Vector((0, 0, .26)), .17, .045, 2); light("POINT", q + n * .3 + Vector((0, 0, .4)), "ffa85c", power, .12)
def settle(c, ang, l=1.05):
    """High-backed bench by the fire: keeps the draught off, chest under the seat."""
    c = Vector(c); rt = E(0, 0, ang); Q = lambda x, y, z: c + rt @ Vector((x, y, z)); h = l / 2
    for i in range(4): x = -h + .1 + (i + .5) * (l - .2) / 4; box(Q(x, .23, .78), ((l - .2) / 4 - .015, .045, .58), "dark", rt, .008)       # back boards
    for x in (-h + .05, h - .05):
        beam(Q(x, .24, 0), Q(x, .27, 1.16), .1, .09, "plank", .003); beam(Q(x, -.24, 0), Q(x, -.24, .74), .09, .09, "plank", .003); beam(Q(x, -.31, .75), Q(x, .26, .78), .11, .065, "plank", .003)
        box(Q(x, 0, .26), (.05, .42, .34), "beam", rt, .008)
    beam(Q(-h - .04, .26, 1.17), Q(h + .04, .26, 1.17), .13, .11, "plank", .003); beam(Q(-h + .1, .22, .52), Q(h - .1, .22, .52), .06, .07, "plank", .003)
    beam(Q(-h + .1, -.25, .1), Q(h - .1, -.25, .1), .06, .08, "plank", .003); box(Q(0, -.23, .26), (l - .2, .04, .26), "dark", rt, .008); box(Q(0, -.02, .43), (l - .1, .54, .07), "plank", rt, .015)
    box(Q(0, -.02, .5), (l - .24, .42, .08), "cloth", rt, .03)
def books(p, n=5):
    x = 0
    for _ in range(n):
        w, h = R.uniform(.04, .07), R.uniform(.2, .28)
        box(Vector(p) + Vector((x + w / 2, 0, h / 2)), (w - .006, .16, h), R.choice(["cloth", "blue", "gold", "leaf", "dark"]), bev=.006, name="book"); x += w
def lantern(p, power=35, chain=.4):
    p = Vector(p); rod(p + Vector((0, 0, .3)), p + Vector((0, 0, .3 + chain)), .012, "iron", 6)
    lathe([(.11, 0), (.11, .03)], p, "iron", 6); lathe([(.075, .03), (.075, .21)], p, "lamp", 6)
    lathe([(.13, .21), (.03, .31)], p, "iron", 6)
    for i in range(6): a = i * math.pi / 3; rod(p + Vector((.1 * math.cos(a), .1 * math.sin(a), .02)), p + Vector((.1 * math.cos(a), .1 * math.sin(a), .22)), .01, "iron", 4)
    light("POINT", p + Vector((0, -.22, .1)), "ffb060", power, .08)
def stool(p, h=.7, r=.2):
    p = Vector(p); t = math.atan2(p.y, p.x); lathe([(r * .88, h - .08), (r, h - .06), (r, h)], p, "red", 16, name="seat")
    f = [Vector((math.cos(t + a), math.sin(t + a), 0)) for a in (math.pi * 2 / 3, -math.pi * 2 / 3, 0)]                                   # three legs stand firm on an uneven floor
    for q in f: beam(p + q * r * .98, p + q * r * .52 + Vector((0, 0, h - .06)), .055, .055, "plank", 0)
    beam(p + f[0] * r * .82 + Vector((0, 0, h * .33)), p + f[1] * r * .82 + Vector((0, 0, h * .33)), .04, .045, "plank", 0)
def table(c, l=1.9, w=.8, ang=0):
    c = Vector(c); rt = E(0, 0, ang); P = lambda x, y, z: c + rt @ Vector((x, y, z))
    for i in range(4): beam(P(-l / 2, (i - 1.5) * w / 4, .76), P(l / 2, (i - 1.5) * w / 4, .76), w / 4 - .012, .07, "floorw", .015, "tabletop")
    for s in (-1, 1):                                                # loose boards on two trestles, benches with board ends
        beam(P(s * l * .36, -w * .42, .69), P(s * l * .36, w * .42, .69), .12, .09, "plank", .006, "trestle")
        for q in (-1, 1): beam(P(s * l * .36, q * w * .44, 0), P(s * l * .36, q * w * .2, .66), .12, .1, "plank", .006, "trestle")
        beam(P(s * l * .36, -w * .36, .22), P(s * l * .36, w * .36, .22), .07, .09, "plank", .006, "trestle")
        for q in (-1, 1): beam(P(s * l * .36, q * w * .95, 0), P(s * l * .36, q * w * .95, .42), .22, .07, "plank", .01)
    beam(P(-l * .36, 0, .27), P(l * .36, 0, .27), .07, .09, "plank")
    for q in (-1, 1): beam(P(-l / 2, q * w * .95, .45), P(l / 2, q * w * .95, .45), .27, .06, "floorw", .015, "bench")
    return P
def shelf(x0, x1, y, z, depth=.3, load=""):
    beam((x0, y, z - .02), (x1, y, z - .02), depth, .095, "plank", .008, "shelf")
    for x in (x0 + .15, x1 - .15): beam((x, y + depth / 2, z - .22), (x, y - depth / 3, z - .03), .05, .05, "beam", 0)
    q = Vector((0, y, z + .025)); step = (x1 - x0 - .2) / max(1, len(load))
    for i, k in enumerate(load):
        q.x = x0 + .1 + (i + .5) * step; f = {"g": lambda: bottle(q, 1.3), "y": lambda: bottle(q, 1.2, "gold"), "w": lambda: jug(q, 1.25, "cream"), "c": lambda: jug(q, 1.2, "clay"), "o": lambda: jug(q, 1.1, "copper"), "m": lambda: mug(q, 1.1)}
        if k == "k": books(q - Vector((.12, 0, 0)), 4)
        elif k in f: f[k]()

def thing(kind, f):
    def g(*a, **k):
        if THING[0]: return f(*a, **k)
        THING[1] += 1; THING[0] = f"{kind}.{THING[1]}"
        try: return f(*a, **k)
        finally: THING[0] = None
    return g
for k in ("barrel", "bottle", "jug", "mug", "plate", "candle", "lantern", "stool", "settle", "sconce"): globals()[k] = thing(k, globals()[k])

# ------------------------------------------------------------------ room shell
XL, XR, YB, ZC = -5.0, 5.0, 11.0, 4.75
box((0, 6, -.12), (10.4, 11, .1), "mortar", bev=0, name="subfloor")
y = 2.6                                                              # flagstones
while y < YB:
    d = R.uniform(.56, .7); x = XL - R.random() * .5
    while x < 1.1:
        w = R.uniform(.65, 1.1); x2 = min(x + w, 1.1)
        if 1.1 - x2 < .3: x2 = 1.1
        box(((x + x2) / 2, y + d / 2, -.04 + R.uniform(-.004, .004)), (x2 - x - .035, d - .035, .1), "flag", E(R.uniform(-.003, .003), R.uniform(-.003, .003), R.uniform(-.012, .012)), .03, .03, "flagstone", 2)
        x = x2
    y += d
beam((1.18, 2.6, -.02), (1.18, YB, -.02), .16, .1, "beam")
x = 1.28
while x < XR:                                                        # planks
    w = R.uniform(.15, .36); y = 2.6 - R.random() * 2                 # worn boards: odd widths, not quite straight, one a little proud of the next
    while y < YB:
        l = R.uniform(.9, 2.8); z = -.03 + R.uniform(-.012, .012); k = R.uniform(-.014, .014); beam((x + w / 2 - k, y, z), (x + w / 2 + k, min(y + l, YB) - .03, z + R.uniform(-.008, .008)), w - .03, .08, "floorw", .012, "floorboard", .012); y += l
    x += w

# back wall with a doorway, left wall with a window, right wall
DX, DR, DZ = 2.75, .52, 1.55
door = [(DX + DR * math.cos(math.pi * i / 14), DZ + DR * math.sin(math.pi * i / 14)) for i in range(15)]
poly([(XL, 0), (XL, ZC), (XR, ZC), (XR, 0), (DX + DR, 0)] + door + [(DX - DR, 0)], YB, YB + .3, "plaster", "back_wall")
WY, WZ, WW, WH = 8.33, 1.95, 1.15, 1.35
for (a, b, z0, z1) in ((2, WY - WW / 2, 0, ZC), (WY + WW / 2, YB + .3, 0, ZC), (WY - WW / 2, WY + WW / 2, 0, WZ - WH / 2), (WY - WW / 2, WY + WW / 2, WZ + WH / 2, ZC)):
    box((XL - .15, (a + b) / 2, (z0 + z1) / 2), (.3, b - a, z1 - z0), "plaster", bev=0, name="left_wall")
box((XR + .15, 6.6, ZC / 2), (.3, 9.2, ZC), "plaster", bev=0, name="right_wall")
# stone skirting
stones(-2.0, DX - DR - .3, 0, .75, YB - .1, .2); stones(DX + DR + .3, XR, 0, .75, YB - .1, .2)
def side_stones(x, y0, y1):
    z = 0
    while z < .7:
        yy = y0
        while yy < y1: w = R.uniform(.3, .6); box((x, yy + w / 2, z + .12), (.2, w - .025, .225), "stone", None, .035, .03, "stone"); yy += w
        z += .25
side_stones(XL + .02, 5, YB); side_stones(XR - .02, 5, YB)
# exposed stones where plaster has fallen
for cx, cz, n in ((-.35, 1.75, 7), (-.9, 3.6, 6), (4.3, 3.6, 6)):
    for i in range(n): box((cx + (i % 3) * .3 - .3 + (i // 3 % 2) * .13, YB + .01, cz + (i // 3) * .19 - .15), (.27, .1, .165), "stone", None, .03, .03, "stone")
# timber frame
for x in (XL + .12, -1.75, -.07, 1.62, 3.55, XR - .12): beam((x, YB - .08, 0), (x, YB - .08, ZC), .2, .2, "beam", name="post")
beam((XL, YB - .1, 2.5), (XR, YB - .1, 2.5), .22, .22); beam((XL, YB - .1, ZC - .12), (XR, YB - .1, ZC - .12), .24, .26)
for x, d in ((-1.75, 1), (1.62, -1)): beam((x, YB - .08, 3.45), (x + d * 1.05, YB - .08, ZC - .16), .15, .17, "beam", .006, "knee")      # from the post to the plate, both ends buried in the joint
for s, X in ((1, XL), (-1, XR)):
    for y in (5.6, 7.35, 9.3): beam((X + s * .08, y, 0), (X + s * .08, y, ZC), .22, .22, "beam", name="post")
    beam((X + s * .1, 4.5, ZC - .1), (X + s * .1, YB, ZC - .1), .22, .24); beam((X + s * .08, 4.5, 2.95 if s > 0 else 2.42), (X + s * .08, YB, 2.95 if s > 0 else 2.42), .2, .2)
beam((XL + .08, 9.3, 3.5), (XL + .08, 8.3, ZC - .14), .14, .16, "beam", .006, "knee")
# ceiling: boards, joists, two big tie beams with braces
x = XL
while x < XR: w = R.uniform(.28, .4); beam((x + w / 2, 4, ZC + .06), (x + w / 2, YB, ZC + .06), w - .015, .05, "dark", .01, "ceiling"); x += w
y = 7
while y < YB: beam((XL, y, ZC - .06), (XR, y, ZC - .06), .13, .17, "beam", .02, "joist"); y += .62
for y in (7.35, 9.3):
    beam((XL, y, ZC - .3), (XR, y, ZC - .3), .3, .34, "beam", .02, "tie")
    beam((XL + .12, y, 2.95), (XL + 1.3, y, ZC - .32), .16, .2, "beam", .012, "brace")                            # right side: the hanging post of the gallery does this job
for s in (-1, 1): beam((s * 4.86, 7.35, 0), (s * 4.86, 7.35, ZC), .28, .28, "beam", .04, "post")

# window: mullions, sill, shutters, curtain, moonlight
box((XL - .24, WY, WZ), (.02, WW, WH), "night", bev=0, name="night")
for k in range(4): beam((XL - .1, WY - WW / 2 + k * WW / 3, WZ - WH / 2), (XL - .1, WY - WW / 2 + k * WW / 3, WZ + WH / 2), .05, .05, "dark", 0)
for k in range(4): beam((XL - .1, WY - WW / 2, WZ - WH / 2 + k * WH / 3), (XL - .1, WY + WW / 2, WZ - WH / 2 + k * WH / 3), .05, .05, "dark", 0)
for a, b in (((-1, -1), (-1, 1)), ((1, -1), (1, 1)), ((-1, 1), (1, 1)), ((-1, -1), (1, -1))):
    beam((XL + .03, WY + a[0] * (WW / 2 + .06), WZ + a[1] * (WH / 2 + .06)), (XL + .03, WY + b[0] * (WW / 2 + .06), WZ + b[1] * (WH / 2 + .06)), .16, .13)
beam((XL + .12, WY - .75, WZ - WH / 2 - .02), (XL + .12, WY + .75, WZ - WH / 2 - .02), .32, .07, "plank")
for q in (-.35, .3):
    lathe([(.07, 0), (.1, .14)], (XL + .14, WY + q, WZ - WH / 2 + .02), "clay", 10)
    for k in range(7): a = k * .9 + R.random() * .3; box((XL + .14 + .09 * math.cos(a), WY + q + .11 * math.sin(a), WZ - WH / 2 + .22 + .05 * (k % 4)), (.22, .11, .03), "leaf", E(R.random(), R.random() - 1, a), .005, name="leaf")

# ------------------------------------------------------------------ fireplace
FX, FY = -3.42, 9.95
stones(FX - 1.2, FX - .66, .12, 1.62, FY, 1.0, .25, .36); stones(FX + .66, FX + 1.2, .12, 1.62, FY, 1.0, .25, .36)
ap = [(FX + .68 * math.cos(math.pi * i / 14), .8 + .68 * math.sin(math.pi * i / 14)) for i in range(15)]
poly([(FX - 1.15, .1), (FX - 1.15, 1.62), (FX + 1.15, 1.62), (FX + 1.15, .1), (FX + .68, .1)] + ap + [(FX - .68, .1)], FY + .06, YB, "mortar", "hearth_core")
arch(FX, .8, .66, FY - .06, .5, .27, 11)
for s in (-1, 1): stones(*sorted((FX + s * .64, FX + s * .9)), .12, .8, FY - .05, .4, .23, .3)
for s in (-1, 1): box((FX + s * .85, FY + .1, 1.5), (.4, .3, .24), "stone", None, .035, .03, "stone")
for k in range(5): beam((FX - .64, YB - .25, .2 + k * .27), (FX + .64, YB - .25, .2 + k * .27), .1, .25, "mortar")
beam((FX - 1.42, FY - .12, 1.74), (FX + 1.42, FY - .12, 1.74), .46, .2, "plank", .03, "mantel")
for s in (-1, 1): beam((FX + s * 1.05, FY + .02, 1.36), (FX + s * 1.05, FY - .26, 1.64), .16, .16, "beam", .01)
tp = lambda z: (FX - 1.02 + max(0, min(1, (z - 1.84) / 1.3)) * .42, FX + 1.02 - max(0, min(1, (z - 1.84) / 1.3)) * .42)
stones(0, 0, 1.84, ZC, FY + .16, .85, .25, .38, taper=tp)
poly([(FX - .96, 1.8), (FX - .54, 3.1), (FX - .54, ZC), (FX + .54, ZC), (FX + .54, 3.1), (FX + .96, 1.8)], FY + .24, YB, "mortar", "chimney_core")
stones(FX - 1.5, FX + 1.5, 0, .13, FY - .55, .6, .13, .6, "flag")
for i in range(5): rod((FX - .42 + .05 * i, FY + .3 + .07 * (i % 3), .24 + .07 * (i // 2)), (FX + .4 - .07 * i, FY + .4 + .05 * (i % 2), .24 + .08 * (i % 3)), .065, "dark", 8, "log")
box((FX, FY + .4, .17), (1.0, .4, .07), "ember", None, .02, .05, "embers")
for dx, h, r in ((-.28, .48, .14), (-.08, .78, .19), (.14, .66, .17), (.32, .42, .12), (0, .42, .16)): flame((FX + dx, FY + .3 + R.uniform(0, .12), .24), h, r)
for s in (-1, 1): rod((FX + s * .48, FY + .08, .13), (FX + s * .48, FY + .08, .5), .025, "iron"); lathe([(.045, 0), (.045, .06)], (FX + s * .48, FY + .08, .5), "brass", 8)
light("POINT", (FX, FY + .1, .6), "ff8636", 45, .22); light("AREA", (FX, FY - .15, .7), "ff9048", 200, 1.0, (math.radians(80), 0, 0))
q = Vector((0, FY - .16, 1.84))                                      # mantel objects
for x, f in ((-1.2, lambda p: candle(p, .2, power=6)), (-.85, lambda p: jug(p, 1.4, "copper")), (.62, lambda p: bottle(p, 1.35)), (.98, lambda p: mug(p, 1.35)), (1.27, lambda p: candle(p, .17, power=6))): q.x = FX + x; f(q)
SH = Vector((FX, FY + .05, 2.72))                                    # shield and swords
for s in (-1, 1):
    a, b = SH + Vector((s * .6, -.01, -.46)), SH + Vector((-s * .66, -.01, .6)); d = (b - a).normalized(); o = Vector((-d.z, 0, d.x)) * .048; c = b - d * .17
    poly([((a + d * .1 - o).x, (a + d * .1 - o).z), ((c - o).x, (c - o).z), (b.x, b.z), ((c + o).x, (c + o).z), ((a + d * .1 + o).x, (a + d * .1 + o).z)], SH.y - .03, SH.y, "cream", "blade"); beam(a, a + (b - a) * .14, .05, .06, "dark", 0, "hilt")
    beam(a + (b - a) * .15 + Vector((-.12, -.01, -s * .11)), a + (b - a) * .15 + Vector((.12, -.01, s * .11)), .04, .05, "brass", 0, "guard")
sp = [(-.3, .3), (.3, .3), (.3, -.02), (.18, -.26), (0, -.42), (-.18, -.26), (-.3, -.02)]
for k, m, d in ((1.15, "brass", 0), (1, "cloth", .03)): poly([(SH.x + x * k, SH.z + z * k) for x, z in sp], SH.y - .06 - d, SH.y, m, "shield")
beam((SH.x, SH.y - .11, SH.z - .38), (SH.x, SH.y - .11, SH.z + .28), .02, .09, "gold", 0); beam((SH.x - .27, SH.y - .11, SH.z + .08), (SH.x + .27, SH.y - .11, SH.z + .08), .02, .09, "gold", 0)
# firewood and tools
for i in range(3):
    for j in range(3 - i): rod((-2.1 + j * .17 + i * .085, 9.95, .09 + i * .15), (-2.1 + j * .17 + i * .085, 10.5, .09 + i * .15), .083, "plank" if (i + j) % 3 else "beam", 9, "log")
for i, x in enumerate((-4.72, -4.62)): rod((x, 9.9, .05), (x + .03, 10.3, 1.15), .017, "iron"); lathe([(.04, 0), (.03, .08)], (x + .03, 10.3, 1.15), "brass", 8)

# ------------------------------------------------------------------ gallery, stairs
GZ, GY = 2.5, 9.45
x = 1.6
while x < XR: w = R.uniform(.22, .32); beam((x + w / 2, GY, GZ + .05), (x + w / 2, YB, GZ + .05), w - .012, .07, "plank", .006, "gallery"); x += w
SG = 3.8
x = SG
while x < XR: w = R.uniform(.22, .32); beam((x + w / 2, 4.6, GZ + .05), (x + w / 2, GY, GZ + .05), w - .012, .07, "plank", .006, "gallery"); x += w
for k in range(8): beam((SG, 4.9 + k * .6, GZ - .07), (XR, 4.9 + k * .6, GZ - .07), .12, .15, "beam", .01, "joist")
beam((SG, 4.6, GZ - .02), (SG, GY, GZ - .02), .22, .28, "beam", .02, "girder")
beam((SG, 7.35, GZ - .16), (SG, 7.35, ZC - .2), .17, .17, "beam", .01, "post")                                      # hangs from the tie beam and holds the free edge
beam((XR - .1, 7.35, 1.55), (SG + .1, 7.35, GZ - .1), .15, .17, "beam", .008, "brace")                             # and a bracket from the wall post below
for y in (8.32, 10.1):                                              # room doors
    box((XR - .02, y, GZ + .085 + .97), (.06, .84, 1.94), "dark", None, .004, name="door_up")
    for q in (-.47, .47): beam((XR - .04, y + q, GZ + .08), (XR - .04, y + q, GZ + 2.1), .12, .1, "beam", .004, "frame")
    beam((XR - .04, y - .52, GZ + 2.1), (XR - .04, y + .52, GZ + 2.1), .12, .12, "beam", .004, "frame"); lathe([(.04, -.02), (.04, .03)], (XR - .06, y + .3, GZ + 1.05), "brass", 8, E(0, -math.pi / 2))
for k in range(6): beam((1.78 + k * .6, GY + .05, GZ - .07), (1.78 + k * .6, YB, GZ - .07), .12, .15, "beam", .01, "joist")
beam((1.52, GY, GZ - .02), (XR, GY, GZ - .02), .24, .28, "beam", .03, "girder")
for x in (1.65, SG):
    beam((x, GY, 0), (x, GY, ZC), .2, .2, "beam", .02, "post"); box((x, GY, .12), (.3, .3, .24), "stone", None, .03, .02, "stone")
    for s in (-1, 1):
        if x + s * .6 > 3: beam((x + s * .06, GY, GZ - .75), (x + s * .62, GY, GZ - .14), .12, .13, "beam", .01, "brace")
def rail(a, b, n, h=.88):
    a, b = Vector(a), Vector(b); up = Vector((0, 0, h))
    beam(a + up, b + up, .13, .11, "red", .01, "handrail"); beam(a + up * .3, b + up * .3, .08, .08, "red", .01, "rail")
    for i in range(n):
        p = a.lerp(b, (i + .5) / n)
        ob = lathe([(.044, 0), (.05, .09), (.044, .18), (.058, .32), (.044, .47), (.05, .56)], p + up * .3, "red", 8, name="baluster")
        PARTS[ob.name] = dict(a=(p + up * .3)[:], b=(p + up * .95)[:], r=.048)
rail((1.72, GY, GZ + .1), (3.7, GY, GZ + .1), 7); rail((SG, 5.0, GZ + .1), (SG, 7.25, GZ + .1), 6); rail((SG, 7.45, GZ + .1), (SG, 9.33, GZ + .1), 5)
ns, SX0, SX1 = 13, -.78, 1.6                                          # stairs rise to the right
for i in range(ns):
    x = SX0 + (SX1 - SX0) * i / ns; z = (GZ + .08) * (i + 1) / ns; w = (SX1 - SX0) / ns
    box((x + w / 2 - .02, 10.3, z - .03), (w + .07, 1.15, .065), "floorw", None, .012, .006, "tread")
    box((x + .02, 10.3, z - .12), (.03, 1.1, .15), "dark", name="riser")
for yy in (9.72, 10.88): beam((SX0 - .05, yy, .0), (SX1, yy, GZ - .08), .08, .3, "beam", .01, "stringer")
box((SX0 - .08, 9.72, .62), (.17, .17, 1.24), "red", None, .02, .01, "newel"); lathe([(.05, 0), (.1, .08), (.09, .16), (.02, .22)], (SX0 - .08, 9.72, 1.24), "red", 10)
rail((SX0, 9.72, .24), (SX1 - .02, 9.72, GZ + .1), 10, .86)
# under the stairs
barrel((1.25, 10.2, 0), .32, .9); barrel((.6, 10.3, 0), .28, .75)
CH = E(0, 0, .12); box((1.0, 9.45, .19), (.7, .44, .34), "red", CH, .02, .01, "chest"); lathe([(.225, -.35), (.225, .35)], (1.0, 9.45, .35), "red", 16, CH @ E(0, math.pi / 2, 0), "lid")
for d in (-.21, .21):
    o = CH @ Vector((d, 0, 0)); box(Vector((1.0, 9.45, .19)) + o, (.1, .47, .36), "iron", CH, .01); lathe([(.24, -.05), (.24, .05)], Vector((1.0, 9.45, .35)) + o, "iron", 16, CH @ E(0, math.pi / 2, 0), "band")
box(Vector((1.0, 9.45, .33)) + CH @ Vector((0, -.235, 0)), (.15, .05, .19), "brass", CH, .01, name="lock")

# door
box((DX, YB + .3, 1.05), (1.3, .05, 2.3), "mortar", bev=0, name="door_back")
arch(DX, DZ, DR, YB - .1, .3, .3, 7, rough=.3)
for s in (-1, 1): stones(*sorted((DX + s * DR, DX + s * (DR + .32))), 0, DZ, YB - .1, .3, .42, .8)
for i in range(5):
    x = DX - .42 + i * .21; top = DZ + math.sqrt(max(0, DR ** 2 - (abs(x - DX) + .06) ** 2)); beam((x, YB + .14, 0), (x, YB + .14, top), .2, .07, "red", .004, "door")
for z in (.4, 1.5): beam((DX - .5, YB + .08, z), (DX + .5, YB + .08, z), .03, .09, "iron", 0)
lathe([(.05, -.02), (.05, .02)], (DX + .33, YB + .07, 1.0), "brass", 10, E(math.pi / 2))

# ------------------------------------------------------------------ bar
BX0, BX1, BY = 3.15, 4.95, 8.55
for i in range(7): beam((BX0 + .12 + i * .265, BY, .08), (BX0 + .12 + i * .265, BY, .98), .26, .08, "plank", .004, "panel")
for x in (BX0, 4.1): beam((x, BY - .03, 0), (x, BY - .03, 1.02), .16, .16, "beam", .008)
for z in (.1, .93): beam((BX0 - .05, BY - .05, z), (BX1, BY - .05, z), .1, .13, "beam", .008)
for i in range(4): beam((BX0, BY + .15 + i * .26, .1), (BX0, BY + .15 + i * .26, .98), .06, .25, "red", .004)
for i in range(3): beam((BX0 - .2, BY - .12 + i * .23, 1.07), (XR, BY - .12 + i * .23, 1.07), .222, .09, "floorw", .012, "counter")
rod((BX0, BY - .22, .22), (BX1, BY - .22, .22), .03, "brass")
q = Vector((0, BY + .08, 1.12))
for x, f in ((3.12, lambda p: mug(p, 1.2)), (3.4, lambda p: mug(p, 1.2)), (3.68, lambda p: candle(p, .16, power=10)), (3.95, lambda p: jug(p, 1.25)), (4.72, lambda p: bottle(p, 1.2, "gold"))): q.x = x; f(q)
plate((4.32, BY, 1.12), .2, mat="copper"); lathe([(.13, 0), (.15, .05), (.08, .13)], (4.32, BY, 1.14), "gold", 10, name="bread")
for x, dy in ((3.32, -.62), (3.82, -.7), (4.32, -.62)): stool((x, BY + dy, 0), .72)
for z, load in ((1.05, "mc"), (1.5, "gcg"), (1.95, "wko")): shelf(3.65, 4.9, YB - .2, z, .32, load)
barrel((4.1, 10.2, .3), .33, .75, 0); barrel((4.72, 10.2, .3), .33, .75, 0)
for i, x in ((2, 4.08), (1, 4.4), (3, 4.74)):                    # hanging from the girder
    if i in (2, 4): rod((x, GY - .08, GZ - .15), (x, GY - .08, GZ - .3), .01, "iron"); lathe([(.05, -.36), (.12, -.28), (.1, -.12), (.03, 0)], (x, GY - .08, GZ - .28), "ham", 10, name="ham")
    elif i == 3: rod((x, GY - .08, GZ - .15), (x, GY - .08, GZ - .3), .01, "iron"); lathe([(.12, 0), (.15, .14), (.14, .16)], (x, GY - .1, GZ - .46), "copper", 14, name="pot")
    else:
        for k in range(9): a = R.random() * 6.3; t = k / 8; box((x + .08 * math.cos(a) * (1 + t), GY - .1 + .06 * math.sin(a), GZ - .2 - .34 * t), (.09, .04, .2), "leaf", E(R.uniform(-.4, .4), R.uniform(-.5, .5)), .005, name="herb")
# banners on the gallery rail
for x, m, m2 in ((2.2, "cloth", "gold"), (3.25, "blue", "gold")):
    z = GZ + .98; poly([(x - .27, z), (x + .27, z), (x + .27, z - 1.02), (x, z - 1.3), (x - .27, z - 1.02)], GY - .19, GY - .165, m, "banner")
    poly([(x, z - .3), (x + .15, z - .54), (x, z - .78), (x - .15, z - .54)], GY - .21, GY - .19, m2, "emblem"); beam((x - .32, GY - .18, z), (x + .32, GY - .18, z), .05, .05, "brass", 0)
# upstairs: door, shelf with books, candle


# ------------------------------------------------------------------ floor furniture
P = table((-1.3, 7.05, 0), 1.56, .8, .04)
candle(P(.06, .05, .8), .16, power=14); mug(P(-.48, -.12, .8), 1.25); mug(P(-.22, .12, .8), 1.25); jug(P(.28, .15, .8), 1.3); plate(P(.58, -.12, .8), .17); lathe([(.1, 0), (.13, .05), (.06, .12)], P(.58, -.12, .82), "gold", 10)
# round rug and a settle by the fire
for r, m, h in ((1.0, "cloth", .012), (.84, "gold", .016), (.76, "cloth", .02), (.42, "blue", .024), (.34, "gold", .028)): lathe([(r, .01), (r, h)], (-3.15, 8.35, .06), m, 40, name="rug")
settle((-4.3, 8.3, .02), 1.8, 1.2)
# foreground barrels on the right frame the view
barrel((4.05, 6.35, 0), .36, .92); barrel((4.62, 6.9, 0), .36, .92); q = Vector((4.05, 6.3, .92)); mug(q, 1.3); 
# broom
# chandelier
H = Vector((-1.3, 7.05, 2.9)); ring(H, .62, .1)
for i in range(16):
    a, b = 2 * math.pi * i / 16, 2 * math.pi * (i + 1) / 16; beam(H + Vector((.62 * math.cos(a), .62 * math.sin(a), 0)), H + Vector((.62 * math.cos(b), .62 * math.sin(b), 0)), .07, .1, "beam", 0, "wheel")
for a in (0, math.pi / 2): beam(H + Vector((-.6 * math.cos(a), -.6 * math.sin(a), 0)), H + Vector((.6 * math.cos(a), .6 * math.sin(a), 0)), .06, .06, "beam", 0, "wheel")
for a in map(math.radians, (0, 180, 238, 302)):
    p = H + Vector((.62 * math.cos(a), .62 * math.sin(a), 0)); candle(p + Vector((0, 0, .05)), .12, power=9)
top = H + Vector((0, 0, .67))
for v in ((-.62, 0), (.62, 0), (0, -.62)): rod(H + Vector((*v, .05)), top, .012, "iron", 5)
rod(top, (H.x, H.y, ZC - .45), .02, "paper", 6, "rope")
rod((-1.3, 7.02, ZC - .47), (-4.6, 7.02, ZC - .47), .02, "paper", 6, "rope"); rod((-4.6, 7.02, 1.3), (-4.6, 7.02, ZC - .4), .02, "paper", 6, "rope"); beam((-4.72, 7.1, 1.3), (-4.5, 7.04, 1.3), .07, .06, "iron", 0, "cleat")
for k in range(3): rod((-4.65 + .05 * k, 6.99, .92 + .03 * (k % 2)), (-4.65 + .05 * k, 6.99, 1.3), .02, "paper", 6, "rope")
rod((1.6, GY - .06, 2.2), (1.3, GY - .1, 2.2), .02, "iron", 6); lantern((1.32, GY - .1, 1.75), 32, .13)   # iron arm on the side of the post, away from the door
lantern((3.5, 9.9, 1.95), 22, .15)

# ------------------------------------------------------------------ light, camera
light("AREA", (XL - .05, WY, WZ + .1), "6ea2ff", 75, 1.1, (0, math.radians(-65), 0))
light("AREA", (0, 2.5, 3.6), "a9a0d8", 170, 5, (math.radians(62), 0, 0))
light("AREA", (3.2, 10.0, 4.1), "ffa050", 40, .8)
sconce((-1.25, YB - .01, 1.9), (0, -1, 0)); sconce((4.99, 8.45, 1.85), (-1, 0, 0))   # wall candles: torches smoke and drip fire, nobody burnt them in a timber room
box((0, 7.5, ZC + .2), (10.4, 7.6, .1), "dark", bev=0, name="roof")                # no daylight through the boards
light("AREA", (-.5, 6.6, .9), "ffb07a", 40, 3, (math.radians(180), 0, 0))    # floor bounce onto beams and ceiling
S.world = bpy.data.worlds.new("w"); S.world.use_nodes = True
S.world.node_tree.nodes["Background"].inputs[0].default_value = srgb("7d6a8c"); S.world.node_tree.nodes["Background"].inputs[1].default_value = .2
cam = bpy.data.cameras.new("game_camera"); co = bpy.data.objects.new("game_camera", cam); COL.objects.link(co); S.camera = co
co.location = (0, 0, 1.6); co.rotation_euler = (math.pi / 2, 0, 0)
cam.lens = 36 * 230 / 320; cam.shift_y = -10 / 320; cam.clip_end = 60
if GLB:
    for n, c in FLAT.items():
        m = bpy.data.materials[n]; nt = m.node_tree; b = nt.nodes["Principled BSDF"]
        for l in list(b.inputs["Base Color"].links) + list(b.inputs["Normal"].links): nt.links.remove(l)
        if not b.inputs["Emission Strength"].default_value: b.inputs["Base Color"].default_value = c
    # one mesh per material and kind keeps the file small and easy to browse
    groups = {}
    for o in [o for o in COL.objects if o.type == "MESH"]: groups.setdefault((o.name.split(".")[0], o.data.materials[0].name), []).append(o)
    for (k, m), obs in groups.items():
        bm = bmesh.new()
        for o in obs: me = o.data; me.transform(o.matrix_world); bm.from_mesh(me)
        me = bpy.data.meshes.new(f"{k}_{m}"); bm.to_mesh(me); bm.free(); me.materials.append(bpy.data.materials[m])
        COL.objects.link(bpy.data.objects.new(f"{k}_{m}", me))
        for o in obs: bpy.data.objects.remove(o)
    bpy.ops.export_scene.gltf(filepath=f"{OUT}/taberna.glb", export_cameras=True, export_lights=True)
    sys.exit()
S.render.engine = "CYCLES"; S.cycles.device = "CPU"; S.cycles.samples = SPP; S.cycles.use_denoising = True
S.cycles.max_bounces = 5; S.cycles.sample_clamp_indirect = 4; S.render.use_persistent_data = True
S.render.resolution_x, S.render.resolution_y = W, W * 9 // 16
S.view_settings.view_transform = "Standard" if CLAY else "Khronos PBR Neutral"
if not CLAY: S.view_settings.exposure = .7
if CLAY:                                                             # neutral daylight, plain colours
    for n, c in FLAT.items():
        m = bpy.data.materials[n]; b = m.node_tree.nodes["Principled BSDF"]
        for i in ("Base Color", "Normal"):
            for l in list(b.inputs[i].links): m.node_tree.links.remove(l)
        if b.inputs["Emission Strength"].default_value: b.inputs["Emission Strength"].default_value = 1
        else: b.inputs["Base Color"].default_value = c; b.inputs["Metallic"].default_value = 0
    for o in COL.objects:
        if o.type == "LIGHT": o.data.energy *= .04
    light("AREA", (-2, 1.5, 4), "ffffff", 900, 5, (math.radians(65), 0, math.radians(-12)))
    S.world.node_tree.nodes["Background"].inputs[0].default_value = (1, 1, 1, 1); S.world.node_tree.nodes["Background"].inputs[1].default_value = .9
if LIGHT:                                                            # how much lamp, fire and moon light reaches each surface, with true shadows
    wh = bpy.data.materials.new("white"); wh.use_nodes = True; wh.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (.55, .5, .45, 1); wh.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 1
    S.view_layers[0].material_override = wh; S.world.node_tree.nodes["Background"].inputs[1].default_value = 0
    for o in COL.objects:
        if o.type == "LIGHT" and o.data.type == "AREA" and o.data.color[2] <= o.data.color[0] * 1.8 and o.data.energy != 200: o.hide_render = True      # no studio fill, only what is in the room
        if o.type == "LIGHT":                                        # --fire, --candles, --moon: one kind of light alone
            k = "moon" if o.data.color[2] > o.data.color[0] * 1.8 else "fire" if (o.location - Vector((FX, FY, .65))).length < .4 else "candles"
            if any(f"--{q}" in sys.argv for q in ("moon", "fire", "candles")) and f"--{k}" not in sys.argv: o.hide_render = True
        if o.type == "MESH" and (o.name.split(".")[0] == "flame" or o.data.materials[0].name in ("lamp", "wax")): o.visible_shadow = False
img = S.render.image_settings; name = "light" if LIGHT else "clay" if CLAY else "beauty"
if DEPTH or IDS or NORMAL:                                                            # 1/depth as a flat emission, for finish.py
    name = "depth"; S.cycles.samples = 1; S.cycles.use_denoising = False; S.cycles.filter_width = .01; S.cycles.max_bounces = 0
    m = bpy.data.materials.new("depth"); m.use_nodes = True; nt = m.node_tree; nt.nodes.clear()
    c = nt.nodes.new("ShaderNodeCameraData"); d = nt.nodes.new("ShaderNodeMath"); d.operation = "DIVIDE"; d.inputs[0].default_value = 1
    e = nt.nodes.new("ShaderNodeEmission"); o = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(c.outputs["View Z Depth"], d.inputs[1]); nt.links.new(d.outputs[0], e.inputs[0]); nt.links.new(e.outputs[0], o.inputs[0])
    if IDS:                                                          # object number per pixel, for thin.py
        import json
        name = "ids"; info = nt.nodes.new("ShaderNodeObjectInfo"); nt.links.new(info.outputs["Object Index"], e.inputs[0]); names = {}
        for i, ob in enumerate([o for o in COL.objects if o.type == "MESH"], 1): ob.pass_index = i; names[i] = ob.name
        json.dump(names, open(f"{OUT}/ids.json", "w")); json.dump(PARTS, open(f"{OUT}/parts.json", "w"))
        json.dump({"material": {o.name: o.data.materials[0].name for o in COL.objects if o.type == "MESH"}, "thing": GROUP, "lamps": LAMPS}, open(f"{OUT}/what.json", "w"))
    if NORMAL:                                                       # surface direction, 0..1 per axis
        name = "normal"; g = nt.nodes.new("ShaderNodeNewGeometry"); a = nt.nodes.new("ShaderNodeVectorMath"); a.operation = "MULTIPLY_ADD"
        a.inputs[1].default_value = a.inputs[2].default_value = (.5, .5, .5); nt.links.new(g.outputs["Normal"], a.inputs[0]); nt.links.new(a.outputs[0], e.inputs[0])
    S.view_layers[0].material_override = m; img.file_format = "OPEN_EXR"; img.color_depth = "32"
elif LIGHT: img.file_format = "OPEN_EXR"; img.color_depth = "32"
else: img.file_format = "PNG"; img.color_mode = "RGB"; img.color_depth = "8"
S.render.filepath = f"{OUT}/{name}"
bpy.ops.render.render(write_still=True)
print("objects", len(COL.objects))
